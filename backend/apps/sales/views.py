import django_filters as df
from django.db.models import F
from django.http import HttpResponse
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts_users.permissions import HasModuleAccess
from apps.accounts_users.roles import Module, Role
from apps.core.documents import DocumentViewSet, doc_filterset
from apps.inventory.models import FabricRoll
from apps.masters.models import Customer

from . import documents as docs
from . import serializers as s
from . import services
from .models import (
    CustomerReceipt,
    DeliveryNote,
    Quotation,
    SalesInvoice,
    SalesOrder,
    SalesReturn,
)

SELLERS = (Role.SALES, Role.ACCOUNTANT)  # may quote, order, deliver, invoice, receive money
FINANCE = (Role.ACCOUNTANT,)


def require_roles(request, roles=(Role.ADMIN, Role.ACCOUNTANT)):
    u = request.user
    if not (u.is_superuser or u.role in roles):
        raise PermissionDenied("Only an Admin or Accountant can do this.")


class SalesBase(DocumentViewSet):
    module = Module.SALES
    write_roles = SELLERS


class QuotationViewSet(SalesBase):
    serializer_class = s.QuotationSerializer
    queryset = Quotation.objects.select_related("customer", "order").prefetch_related(
        "lines__variant"
    )
    filterset_class = doc_filterset(Quotation, ["status", "customer"])
    search_fields = ["number", "notes", "customer__name"]
    export_name = "quotations"
    export_fields = [("Number", "number"), ("Date", "date"), ("Customer", "customer.name"),
                     ("Valid until", "valid_until"), ("Total", "total"), ("Status", "status")]  # fmt: skip

    @action(detail=True, methods=["post"])
    def send(self, request, pk=None):
        return self.transition(services.send_quotation)

    @action(detail=True, methods=["post"])
    def accept(self, request, pk=None):
        return self.transition(services.accept_quotation)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return self.transition(services.reject_quotation)

    @action(detail=True, methods=["post"])
    def convert(self, request, pk=None):
        order = services.convert_quotation(self.get_object(), user=request.user)
        self.audit(order, "create")
        return Response(s.SalesOrderSerializer(order).data, status=201)


class SalesOrderViewSet(SalesBase):
    serializer_class = s.SalesOrderSerializer
    queryset = SalesOrder.objects.select_related("customer").prefetch_related("lines__variant")
    filterset_class = doc_filterset(SalesOrder, ["status", "customer"])
    search_fields = ["number", "notes", "customer__name"]
    export_name = "sales-orders"
    export_fields = [("Number", "number"), ("Date", "date"), ("Customer", "customer.name"),
                     ("Total", "total"), ("Status", "status")]  # fmt: skip

    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        return self.transition(services.confirm_order)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        return self.transition(services.cancel_order, act="cancel")


def _pdf_or_html(request, html: str, filename: str) -> HttpResponse:
    def printable() -> HttpResponse:
        # the browser's print dialog opens straight away: print, or choose "Save as PDF"
        page = html.replace("</body>", "<script>window.onload=()=>window.print()</script></body>")
        return HttpResponse(page, content_type="text/html")

    if request.query_params.get("html"):
        if request.query_params.get("print"):
            return printable()
        return HttpResponse(html, content_type="text/html")
    try:
        from weasyprint import HTML
    except (ImportError, OSError):  # PDF libraries missing on this machine: print from browser
        return printable()
    resp = HttpResponse(HTML(string=html).write_pdf(), content_type="application/pdf")
    resp["Content-Disposition"] = f'inline; filename="{filename}.pdf"'
    return resp


class DeliveryViewSet(SalesBase):
    serializer_class = s.DeliverySerializer
    queryset = DeliveryNote.objects.select_related("customer", "order").prefetch_related(
        "rolls__roll__variant__quality", "rolls__roll__variant__color", "rolls__roll__warehouse"
    )
    filterset_class = doc_filterset(DeliveryNote, ["status", "customer", "order"])
    search_fields = ["number", "notes", "customer__name", "vehicle_no"]
    export_name = "deliveries"
    export_fields = [("Number", "number"), ("Date", "date"), ("Customer", "customer.name"),
                     ("Vehicle", "vehicle_no"), ("Status", "status")]  # fmt: skip

    @action(detail=True, methods=["post"])
    def post(self, request, pk=None):
        return self.transition(services.post_delivery)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        return self.transition(services.cancel_delivery, act="cancel")

    @action(detail=True, methods=["get"], permission_classes=[IsAuthenticated, HasModuleAccess])
    def pdf(self, request, pk=None):
        d = self.get_object()
        if d.status not in ("posted", "invoiced"):
            raise ValidationError("Only a dispatched delivery can be printed.")
        DeliveryNote.objects.filter(pk=d.pk).update(print_count=F("print_count") + 1)
        d.refresh_from_db()
        return _pdf_or_html(request, docs.challan_html(d, d.print_count), d.number)


class SalesInvoiceViewSet(SalesBase):
    serializer_class = s.SalesInvoiceSerializer
    queryset = SalesInvoice.objects.select_related(
        "customer", "order", "delivery"
    ).prefetch_related("lines__variant__quality", "lines__variant__color", "rolls__roll__variant")
    filterset_class = doc_filterset(SalesInvoice, ["status", "customer", "payment_mode", "order"])
    search_fields = ["number", "notes", "customer__name", "buyer_name", "rolls__roll__roll_no"]
    export_name = "sales-invoices"
    export_fields = [("Number", "number"), ("Date", "date"), ("Customer", "customer.name"),
                     ("PAN", "buyer_pan"), ("Taxable", "taxable_amount"), ("VAT", "vat_amount"),
                     ("Total", "total"), ("Paid", "paid_amount"), ("Returned", "returned_amount"),
                     ("Due date", "due_date"), ("Status", "status")]  # fmt: skip

    @action(detail=True, methods=["post"])
    def post(self, request, pk=None):
        inv = services.post_invoice(self.get_object(), user=request.user)
        warnings = inv.warnings
        fresh = self.get_queryset().get(pk=inv.pk)
        fresh.warnings = warnings
        self.audit(fresh, "update", {"status": ["draft", "posted"]})
        return Response(self.get_serializer(fresh).data)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        require_roles(request)  # Sales staff cannot cancel invoices
        return self.transition(services.cancel_invoice, act="cancel")

    @action(detail=True, methods=["get"], permission_classes=[IsAuthenticated, HasModuleAccess])
    def pdf(self, request, pk=None):
        inv = self.get_object()
        if inv.status != SalesInvoice.Status.POSTED:
            raise ValidationError("Only a posted invoice can be printed.")
        SalesInvoice.objects.filter(pk=inv.pk).update(print_count=F("print_count") + 1)
        inv.refresh_from_db()
        return _pdf_or_html(
            request, docs.invoice_html(inv, inv.print_count), inv.number.replace("/", "-")
        )


class CustomerReceiptViewSet(SalesBase):
    """Receipts are immutable once posted; cancelling reverses the books."""

    http_method_names = ["get", "post", "head", "options"]
    serializer_class = s.CustomerReceiptSerializer
    queryset = CustomerReceipt.objects.select_related("customer", "account").prefetch_related(
        "allocations__invoice"
    )
    filterset_class = doc_filterset(CustomerReceipt, ["status", "customer", "method"])
    search_fields = ["number", "notes", "reference", "customer__name"]
    export_name = "customer-receipts"
    export_fields = [("Number", "number"), ("Date", "date"), ("Customer", "customer.name"),
                     ("Amount", "amount"), ("Method", "method"), ("Reference", "reference"),
                     ("Status", "status")]  # fmt: skip

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        require_roles(request)
        return self.transition(services.cancel_receipt, act="cancel")


class SalesReturnViewSet(SalesBase):
    http_method_names = ["get", "post", "head", "options"]
    serializer_class = s.SalesReturnSerializer
    queryset = SalesReturn.objects.select_related("invoice", "customer").prefetch_related(
        "lines__invoice_roll__roll", "lines__invoice_line__variant"
    )
    filterset_class = doc_filterset(SalesReturn, ["status", "customer", "invoice"])
    search_fields = ["number", "notes", "reason", "customer__name", "invoice__number"]
    export_name = "sales-returns"
    export_fields = [("Number", "number"), ("Date", "date"), ("Customer", "customer.name"),
                     ("Invoice", "invoice.number"), ("Total", "total"), ("Reason", "reason"),
                     ("Status", "status")]  # fmt: skip

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        require_roles(request)
        return self.transition(services.cancel_return, act="cancel")

    @action(detail=True, methods=["get"], permission_classes=[IsAuthenticated, HasModuleAccess])
    def pdf(self, request, pk=None):
        r = self.get_object()
        SalesReturn.objects.filter(pk=r.pk).update(print_count=F("print_count") + 1)
        r.refresh_from_db()
        return _pdf_or_html(
            request, docs.credit_note_html(r, r.print_count), r.number.replace("/", "-")
        )


# ------------------------------------------------------------------ helper endpoints


class RollFilter(df.FilterSet):
    class Meta:
        model = FabricRoll
        fields = ["variant", "variant__quality", "variant__color", "grade", "warehouse"]


class AvailableRollsView(ListAPIView):
    """Sellable rolls (in stock) for the roll picker. No cost data."""

    permission_classes = [IsAuthenticated, HasModuleAccess]
    module = Module.SALES
    serializer_class = s.RollBriefSerializer
    filterset_class = RollFilter
    search_fields = ["roll_no", "variant__sku", "variant__quality__name", "variant__color__name"]
    ordering_fields = ["roll_no", "produced_date", "length_m"]
    ordering = ["variant__sku", "produced_date", "roll_no"]

    def get_queryset(self):
        qs = FabricRoll.objects.filter(status=FabricRoll.Status.IN_STOCK)
        return qs.select_related("variant__quality", "variant__color", "warehouse")


class CustomerSummaryView(APIView):
    """Outstanding balance and credit position of a customer (for invoice and receipt forms)."""

    permission_classes = [IsAuthenticated, HasModuleAccess]
    module = Module.SALES

    def get(self, request, pk):
        try:
            c = Customer.objects.get(pk=pk)
        except Customer.DoesNotExist as exc:
            raise NotFound("Unknown customer.") from exc
        out = services.customer_outstanding(c)
        open_invoices = [
            {"id": i.pk, "number": i.number, "date": i.date, "due_date": i.due_date,
             "total": i.total, "outstanding": i.outstanding}
            for i in SalesInvoice.objects.filter(customer=c, status="posted").order_by("date", "id")
            if i.outstanding > 0
        ]  # fmt: skip
        return Response(
            {
                "customer": c.pk,
                "name": c.name,
                "outstanding": out,
                "credit_limit": c.credit_limit,
                "available_credit": (c.credit_limit - out) if c.credit_limit > 0 else None,
                "credit_days": c.credit_days,
                "open_invoices": open_invoices,
            }
        )
