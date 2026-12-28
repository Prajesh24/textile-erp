from rest_framework import serializers

from apps.accounting.models import Account

from . import services
from .models import (
    GoodsReceipt,
    GoodsReceiptLine,
    PaymentAllocation,
    PurchaseInvoice,
    PurchaseInvoiceLine,
    PurchaseOrder,
    PurchaseOrderLine,
    SupplierPayment,
)

_MONEY = {"max_digits": 16, "decimal_places": 2}


def _lines(data, key="lines"):
    return [dict(x) for x in data.pop(key)]


# ------------------------------------------------------------------ purchase order


class OrderLineSerializer(serializers.ModelSerializer):
    raw_material_name = serializers.CharField(source="raw_material.name", read_only=True)

    class Meta:
        model = PurchaseOrderLine
        fields = ["id", "raw_material", "raw_material_name", "qty", "rate", "vat_rate", "taxable",
                  "vat", "amount", "received_qty"]  # fmt: skip
        read_only_fields = ["taxable", "vat", "amount", "received_qty"]
        extra_kwargs = {"vat_rate": {"required": False}}


class PurchaseOrderSerializer(serializers.ModelSerializer):
    lines = OrderLineSerializer(many=True)
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    shipment_stage = serializers.CharField(read_only=True)
    billed_amount = serializers.SerializerMethodField()
    paid_amount = serializers.SerializerMethodField()

    def _payment(self, obj) -> dict:
        if hasattr(obj, "billed_sum"):  # annotated by the list/detail queryset
            return {"billed": obj.billed_sum or 0, "paid": obj.paid_sum or 0}
        return services.order_payment(obj)

    def get_billed_amount(self, obj) -> str:
        return str(self._payment(obj)["billed"])

    def get_paid_amount(self, obj) -> str:
        return str(self._payment(obj)["paid"])

    class Meta:
        model = PurchaseOrder
        fields = ["id", "number", "supplier", "supplier_name", "date", "expected_date", "status",
                  "origin", "transport_cost", "border_tax_rate", "border_tax_amount", "notes",
                  "taxable_amount", "vat_amount", "total", "lines", "created_at",
                  "bbni_no", "bbni_date", "border_arrival_date", "border_tax_paid_date", "border_tax_method", "border_tax_posted",
                  "delivered_date", "payment_due_date", "shipment_stage", "billed_amount",
                  "paid_amount"]  # fmt: skip
        read_only_fields = ["number", "status", "border_tax_amount", "taxable_amount",
                            "vat_amount", "total", "bbni_no", "bbni_date", "border_arrival_date",
                            "border_tax_paid_date", "border_tax_method", "border_tax_posted", "delivered_date",
                            "payment_due_date"]  # fmt: skip

    def create(self, v):
        lines = _lines(v)
        return services.create_order(header=v, lines=lines, user=self.context["request"].user)

    def update(self, inst, v):
        lines = _lines(v)
        return services.update_order(inst, header=v, lines=lines)


# ------------------------------------------------------------------ goods receipt


class ReceiptLineSerializer(serializers.ModelSerializer):
    raw_material_name = serializers.CharField(source="raw_material.name", read_only=True)
    amount = serializers.SerializerMethodField()

    class Meta:
        model = GoodsReceiptLine
        fields = ["id", "raw_material", "raw_material_name", "qty", "rate", "po_line", "amount"]
        extra_kwargs = {"rate": {"required": False}, "po_line": {"required": False}}

    def get_amount(self, obj) -> str:
        return str((obj.qty * obj.rate).quantize(obj.rate.__class__("0.01")))


class GoodsReceiptSerializer(serializers.ModelSerializer):
    lines = ReceiptLineSerializer(many=True)
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    order_number = serializers.CharField(source="order.number", read_only=True, default=None)
    warehouse_code = serializers.CharField(source="warehouse.code", read_only=True)
    invoice_number = serializers.SerializerMethodField()

    class Meta:
        model = GoodsReceipt
        fields = ["id", "number", "supplier", "supplier_name", "order", "order_number", "warehouse",
                  "warehouse_code", "date", "supplier_ref", "notes", "status", "total_value",
                  "invoice_number", "lines", "created_at"]  # fmt: skip
        read_only_fields = ["number", "status", "total_value"]
        extra_kwargs = {"warehouse": {"required": False}}  # default warehouse when left out

    def get_invoice_number(self, obj) -> str | None:
        inv = next((i for i in obj.invoices.all() if i.status != "cancelled"), None)
        return inv.number if inv else None

    def create(self, v):
        lines = _lines(v)
        return services.create_receipt(header=v, lines=lines, user=self.context["request"].user)

    def update(self, inst, v):
        lines = _lines(v)
        return services.update_receipt(inst, header=v, lines=lines)


# ------------------------------------------------------------------ purchase invoice


class InvoiceLineSerializer(serializers.ModelSerializer):
    raw_material_name = serializers.CharField(
        source="raw_material.name", read_only=True, default=None
    )
    account_name = serializers.CharField(source="account.name", read_only=True, default=None)

    class Meta:
        model = PurchaseInvoiceLine
        fields = ["id", "raw_material", "raw_material_name", "account", "account_name", "description",
                  "qty", "rate", "vat_rate", "taxable", "vat", "amount"]  # fmt: skip
        read_only_fields = ["taxable", "vat", "amount"]
        extra_kwargs = {
            "raw_material": {"required": False, "allow_null": True},
            "account": {"required": False, "allow_null": True,
                        "queryset": Account.objects.filter(type="expense")},
            "qty": {"required": False},
            "vat_rate": {"required": False},
        }  # fmt: skip


class PurchaseInvoiceSerializer(serializers.ModelSerializer):
    lines = InvoiceLineSerializer(many=True, required=False)
    vat_rate = serializers.DecimalField(
        max_digits=5, decimal_places=2, write_only=True, required=False
    )
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    receipt_number = serializers.CharField(source="receipt.number", read_only=True, default=None)
    outstanding = serializers.DecimalField(max_digits=16, decimal_places=2, read_only=True)

    class Meta:
        model = PurchaseInvoice
        fields = ["id", "number", "supplier", "supplier_name", "receipt", "receipt_number",
                  "supplier_bill_no", "date", "due_date", "notes", "status", "taxable_amount",
                  "vat_amount", "total", "paid_amount", "outstanding", "vat_rate", "lines",
                  "created_at"]  # fmt: skip
        read_only_fields = [
            "number",
            "status",
            "taxable_amount",
            "vat_amount",
            "total",
            "paid_amount",
        ]

    def create(self, v):
        lines = [dict(x) for x in v.pop("lines", [])]
        vat = v.pop("vat_rate", None)
        return services.create_invoice(header=v, lines=lines, vat_rate=vat,
                                       user=self.context["request"].user)  # fmt: skip

    def update(self, inst, v):
        lines = [dict(x) for x in v.pop("lines")] if "lines" in v else None
        v.pop("vat_rate", None)
        return services.update_invoice(inst, header=v, lines=lines)


# ------------------------------------------------------------------ payment


class AllocationSerializer(serializers.ModelSerializer):
    invoice_number = serializers.CharField(source="invoice.number", read_only=True)

    class Meta:
        model = PaymentAllocation
        fields = ["id", "invoice", "invoice_number", "amount"]


class SupplierPaymentSerializer(serializers.ModelSerializer):
    allocations = AllocationSerializer(many=True, required=False)
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    account_name = serializers.CharField(source="account.name", read_only=True)
    unallocated = serializers.DecimalField(max_digits=16, decimal_places=2, read_only=True)

    class Meta:
        model = SupplierPayment
        fields = ["id", "number", "supplier", "supplier_name", "date", "amount", "method", "account",
                  "account_name", "reference", "notes", "status", "unallocated", "allocations",
                  "created_at"]  # fmt: skip
        read_only_fields = ["number", "status"]
        extra_kwargs = {
            "account": {"required": False, "queryset": Account.objects.filter(is_cash_bank=True)}
        }

    def create(self, v):
        allocs = [dict(x) for x in v.pop("allocations", [])]
        return services.create_payment(
            header=v, allocations=allocs, user=self.context["request"].user
        )


class ShipmentSerializer(serializers.Serializer):
    bbni_no = serializers.CharField(max_length=60, required=False, allow_blank=True)
    bbni_date = serializers.DateField(required=False, allow_null=True)
    border_arrival_date = serializers.DateField(required=False, allow_null=True)
    border_tax_paid_date = serializers.DateField(required=False, allow_null=True)
    border_tax_method = serializers.ChoiceField(
        choices=["cash", "bank"], required=False, allow_blank=True
    )
    delivered_date = serializers.DateField(required=False, allow_null=True)
    payment_due_date = serializers.DateField(required=False, allow_null=True)
