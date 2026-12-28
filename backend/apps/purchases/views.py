from django.db.models import Q, Sum
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts_users.permissions import HasModuleAccess
from apps.accounts_users.roles import Module, Role
from apps.core.documents import DocumentViewSet, doc_filterset
from apps.masters.models import Supplier

from . import serializers as s
from . import services
from .models import GoodsReceipt, PurchaseInvoice, PurchaseOrder, SupplierPayment

BUYERS = (Role.STORE, Role.ACCOUNTANT)  # may raise orders and receive goods
BOOKKEEPERS = (Role.ACCOUNTANT,)  # may invoice and pay


class PurchaseOrderViewSet(DocumentViewSet):
    module = Module.PURCHASES
    write_roles = BUYERS
    serializer_class = s.PurchaseOrderSerializer
    queryset = (
        PurchaseOrder.objects.select_related("supplier")
        .prefetch_related("lines__raw_material")
        .annotate(
            billed_sum=Sum(
                "receipts__invoices__total",
                filter=~Q(receipts__invoices__status="cancelled"),
            ),
            paid_sum=Sum(
                "receipts__invoices__paid_amount",
                filter=~Q(receipts__invoices__status="cancelled"),
            ),
        )
        .order_by("-date", "-id")
    )
    filterset_class = doc_filterset(PurchaseOrder, ["status", "supplier"])
    export_name = "purchase-orders"
    export_fields = [("Number", "number"), ("Date", "date"), ("Supplier", "supplier.name"),
                     ("Status", "status"), ("Taxable", "taxable_amount"), ("VAT", "vat_amount"),
                     ("Total", "total")]  # fmt: skip

    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        return self.transition(services.confirm_order)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        return self.transition(services.cancel_order, act="cancel")

    @action(detail=True, methods=["post"])
    def shipment(self, request, pk=None):
        """Record the shipment stages of an import from India."""
        ser = s.ShipmentSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        order = self.get_object()
        before = s.PurchaseOrderSerializer(order).data
        order = services.update_shipment(order, data=ser.validated_data, user=request.user)
        after = s.PurchaseOrderSerializer(order).data
        after["stock_added"] = [
            {**x, "qty": str(x["qty"])} for x in getattr(order, "stock_added", [])
        ]
        changes = {
            k: [before[k], after[k]] for k in services.SHIPMENT_FIELDS if before[k] != after[k]
        }
        self.audit(order, "update", changes)
        return Response(after)


class GoodsReceiptViewSet(DocumentViewSet):
    module = Module.PURCHASES
    write_roles = BUYERS
    serializer_class = s.GoodsReceiptSerializer
    queryset = GoodsReceipt.objects.select_related(
        "supplier", "order", "warehouse"
    ).prefetch_related("lines__raw_material", "invoices")
    filterset_class = doc_filterset(GoodsReceipt, ["status", "supplier", "order", "warehouse"])
    search_fields = ["number", "notes", "supplier_ref"]
    export_name = "goods-receipts"
    export_fields = [("Number", "number"), ("Date", "date"), ("Supplier", "supplier.name"),
                     ("Order", "order.number"), ("Warehouse", "warehouse.code"), ("Status", "status"),
                     ("Value", "total_value")]  # fmt: skip

    @action(detail=True, methods=["post"])
    def post(self, request, pk=None):
        return self.transition(services.post_receipt)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        return self.transition(services.cancel_receipt, act="cancel")


class PurchaseInvoiceViewSet(DocumentViewSet):
    module = Module.PURCHASES
    write_roles = BOOKKEEPERS
    serializer_class = s.PurchaseInvoiceSerializer
    queryset = PurchaseInvoice.objects.select_related("supplier", "receipt").prefetch_related(
        "lines__raw_material", "lines__account"
    )
    filterset_class = doc_filterset(PurchaseInvoice, ["status", "supplier"])
    search_fields = ["number", "notes", "supplier_bill_no", "supplier__name"]
    export_name = "purchase-invoices"
    export_fields = [("Number", "number"), ("Date", "date"), ("Supplier", "supplier.name"),
                     ("Bill no", "supplier_bill_no"), ("Taxable", "taxable_amount"), ("VAT", "vat_amount"),
                     ("Total", "total"), ("Paid", "paid_amount"), ("Due date", "due_date"),
                     ("Status", "status")]  # fmt: skip

    @action(detail=True, methods=["post"])
    def post(self, request, pk=None):
        return self.transition(services.post_invoice)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        return self.transition(services.cancel_invoice, act="cancel")


class SupplierPaymentViewSet(DocumentViewSet):
    """Payments are immutable once posted: no edit endpoint, cancel reverses."""

    module = Module.PURCHASES
    write_roles = BOOKKEEPERS
    http_method_names = ["get", "post", "head", "options"]
    serializer_class = s.SupplierPaymentSerializer
    queryset = SupplierPayment.objects.select_related("supplier", "account").prefetch_related(
        "allocations__invoice"
    )
    filterset_class = doc_filterset(SupplierPayment, ["status", "supplier", "method"])
    search_fields = ["number", "notes", "reference", "supplier__name"]
    export_name = "supplier-payments"
    export_fields = [("Number", "number"), ("Date", "date"), ("Supplier", "supplier.name"),
                     ("Amount", "amount"), ("Method", "method"), ("Reference", "reference"),
                     ("Status", "status")]  # fmt: skip

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        return self.transition(services.cancel_payment, act="cancel")


class SupplierSummaryView(APIView):
    """Amount owed to a supplier and its open invoices (for the payment form)."""

    permission_classes = [IsAuthenticated, HasModuleAccess]
    module = Module.PURCHASES

    def get(self, request, pk):
        try:
            sup = Supplier.objects.get(pk=pk)
        except Supplier.DoesNotExist as exc:
            raise NotFound("Unknown supplier.") from exc
        open_invoices = [
            {"id": i.pk, "number": i.number, "date": i.date, "due_date": i.due_date,
             "total": i.total, "outstanding": i.outstanding, "supplier_bill_no": i.supplier_bill_no}
            for i in PurchaseInvoice.objects.filter(supplier=sup, status="posted").order_by("date", "id")
            if i.outstanding > 0
        ]  # fmt: skip
        return Response(
            {
                "supplier": sup.pk,
                "name": sup.name,
                "outstanding": services.supplier_outstanding(sup),
                "credit_days": sup.credit_days,
                "open_invoices": open_invoices,
            }
        )
