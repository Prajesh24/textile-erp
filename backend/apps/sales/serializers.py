from rest_framework import serializers

from apps.accounting.models import Account
from apps.inventory.models import FabricRoll
from apps.masters.models import FabricVariant

from . import services
from .models import (
    CustomerReceipt,
    DeliveryNote,
    InvoiceRoll,
    Quotation,
    QuotationLine,
    ReceiptAllocation,
    SalesInvoice,
    SalesInvoiceLine,
    SalesOrder,
    SalesOrderLine,
    SalesReturn,
    SalesReturnLine,
)


def _pop_lines(v, key="lines"):
    return [dict(x) for x in v.pop(key)]


def _fabric_name(variant) -> str:
    """Readable fabric name (quality + color) instead of the SKU code."""
    return f"{variant.quality.name} {variant.color.name}".strip()


# ------------------------------------------------------------------ quotation / order


class PricedLineSerializer(serializers.ModelSerializer):
    variant_sku = serializers.CharField(source="variant.sku", read_only=True)
    variant_name = serializers.SerializerMethodField()

    class Meta:
        fields = ["id", "variant", "variant_sku", "variant_name", "qty_m", "rate", "discount_pct", "vat_rate",
                  "discount_amount", "taxable", "vat", "amount"]  # fmt: skip
        read_only_fields = ["discount_amount", "taxable", "vat", "amount"]
        extra_kwargs = {"discount_pct": {"required": False}, "vat_rate": {"required": False}}

    def get_variant_name(self, obj) -> str:
        return _fabric_name(obj.variant)


class QuotationLineSerializer(PricedLineSerializer):
    class Meta(PricedLineSerializer.Meta):
        model = QuotationLine


class OrderLineSerializer(PricedLineSerializer):
    class Meta(PricedLineSerializer.Meta):
        model = SalesOrderLine
        fields = [*PricedLineSerializer.Meta.fields, "invoiced_m"]
        read_only_fields = [*PricedLineSerializer.Meta.read_only_fields, "invoiced_m"]


class QuotationSerializer(serializers.ModelSerializer):
    lines = QuotationLineSerializer(many=True)
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    order_number = serializers.CharField(source="order.number", read_only=True, default=None)

    class Meta:
        model = Quotation
        fields = ["id", "number", "customer", "customer_name", "date", "valid_until", "status",
                  "notes", "taxable_amount", "vat_amount", "total", "order_number", "lines",
                  "created_at"]  # fmt: skip
        read_only_fields = ["number", "status", "taxable_amount", "vat_amount", "total"]

    def create(self, v):
        lines = _pop_lines(v)
        return services.create_quotation(header=v, lines=lines, user=self.context["request"].user)

    def update(self, inst, v):
        lines = _pop_lines(v)
        return services.update_quotation(inst, header=v, lines=lines)


class SalesOrderSerializer(serializers.ModelSerializer):
    lines = OrderLineSerializer(many=True)
    customer_name = serializers.CharField(source="customer.name", read_only=True)

    class Meta:
        model = SalesOrder
        fields = ["id", "number", "customer", "customer_name", "quotation", "date", "delivery_date",
                  "status", "notes", "taxable_amount", "vat_amount", "total", "lines",
                  "created_at"]  # fmt: skip
        read_only_fields = [
            "number",
            "status",
            "taxable_amount",
            "vat_amount",
            "total",
            "quotation",
        ]

    def create(self, v):
        lines = _pop_lines(v)
        return services.create_order(header=v, lines=lines, user=self.context["request"].user)

    def update(self, inst, v):
        lines = _pop_lines(v)
        return services.update_order(inst, header=v, lines=lines)


# ------------------------------------------------------------------ rolls


class RollBriefSerializer(serializers.ModelSerializer):
    variant_sku = serializers.CharField(source="variant.sku", read_only=True)
    variant_name = serializers.SerializerMethodField()
    quality_name = serializers.CharField(source="variant.quality.name", read_only=True)
    color_name = serializers.CharField(source="variant.color.name", read_only=True)
    warehouse_code = serializers.CharField(source="warehouse.code", read_only=True)

    class Meta:
        model = FabricRoll
        fields = ["id", "roll_no", "variant", "variant_sku", "variant_name", "quality_name", "color_name",
                  "length_m", "weight_kg", "grade", "warehouse_code", "produced_date", "status"]  # fmt: skip

    def get_variant_name(self, obj) -> str:
        return _fabric_name(obj.variant)


def _rolls(ids):
    found = {r.pk: r for r in FabricRoll.objects.select_related("variant").filter(pk__in=ids)}
    missing = [i for i in ids if i not in found]
    if missing:
        raise serializers.ValidationError({"roll_ids": f"Unknown roll id(s): {missing}"})
    return [found[i] for i in ids]


# ------------------------------------------------------------------ delivery


class DeliverySerializer(serializers.ModelSerializer):
    roll_ids = serializers.ListField(child=serializers.IntegerField(), write_only=True)
    rolls = serializers.SerializerMethodField()
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    order_number = serializers.CharField(source="order.number", read_only=True, default=None)
    total_meters = serializers.SerializerMethodField()

    class Meta:
        model = DeliveryNote
        fields = ["id", "number", "customer", "customer_name", "order", "order_number", "date",
                  "vehicle_no", "transporter", "notes", "status", "roll_ids", "rolls",
                  "total_meters", "created_at"]  # fmt: skip
        read_only_fields = ["number", "status"]

    def get_rolls(self, obj):
        rolls = [dr.roll for dr in obj.rolls.all()]
        return RollBriefSerializer(rolls, many=True).data

    def get_total_meters(self, obj) -> str:
        return str(sum((dr.roll.length_m for dr in obj.rolls.all()), 0))

    def create(self, v):
        rolls = _rolls(v.pop("roll_ids"))
        return services.create_delivery(header=v, rolls=rolls, user=self.context["request"].user)

    def update(self, inst, v):
        rolls = _rolls(v.pop("roll_ids"))
        return services.update_delivery(inst, header=v, rolls=rolls)


# ------------------------------------------------------------------ invoice


class PricingSerializer(serializers.Serializer):
    variant = serializers.PrimaryKeyRelatedField(queryset=FabricVariant.objects.all())
    rate = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0, required=False)
    discount_pct = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=0, max_value=100,
                                            required=False, default=0)  # fmt: skip
    vat_rate = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=0, required=False)


class InvoiceLineSerializer(serializers.ModelSerializer):
    variant_sku = serializers.CharField(source="variant.sku", read_only=True)
    variant_name = serializers.SerializerMethodField()
    quality_name = serializers.CharField(source="variant.quality.name", read_only=True)
    color_name = serializers.CharField(source="variant.color.name", read_only=True)

    class Meta:
        model = SalesInvoiceLine
        fields = ["id", "variant", "variant_sku", "variant_name", "quality_name", "color_name", "meters",
                  "rolls_count", "rate", "discount_pct", "vat_rate", "discount_amount", "taxable",
                  "vat", "amount", "returned_m"]  # fmt: skip

    def get_variant_name(self, obj) -> str:
        return _fabric_name(obj.variant)


class InvoiceRollSerializer(serializers.ModelSerializer):
    roll_no = serializers.CharField(source="roll.roll_no", read_only=True)
    variant_sku = serializers.CharField(source="roll.variant.sku", read_only=True)
    variant_name = serializers.SerializerMethodField()
    variant = serializers.IntegerField(source="roll.variant_id", read_only=True)
    grade = serializers.CharField(source="roll.grade", read_only=True)

    class Meta:
        model = InvoiceRoll
        fields = [
            "id",
            "roll",
            "roll_no",
            "variant",
            "variant_sku",
            "variant_name",
            "grade",
            "length_m",
            "returned",
        ]

    def get_variant_name(self, obj) -> str:
        return _fabric_name(obj.roll.variant)


class SalesInvoiceSerializer(serializers.ModelSerializer):
    roll_ids = serializers.ListField(
        child=serializers.IntegerField(), write_only=True, required=False
    )
    pricing = PricingSerializer(many=True, write_only=True, required=False)
    lines = InvoiceLineSerializer(many=True, read_only=True)
    rolls = InvoiceRollSerializer(many=True, read_only=True)
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    order_number = serializers.CharField(source="order.number", read_only=True, default=None)
    delivery_number = serializers.CharField(source="delivery.number", read_only=True, default=None)
    outstanding = serializers.DecimalField(max_digits=16, decimal_places=2, read_only=True)
    warnings = serializers.SerializerMethodField()

    class Meta:
        model = SalesInvoice
        fields = ["id", "number", "customer", "customer_name", "order", "order_number", "delivery",
                  "delivery_number", "date", "due_date", "payment_mode", "cash_method", "notes",
                  "buyer_name", "buyer_pan", "buyer_address", "discount_total", "taxable_amount",
                  "vat_amount", "total", "paid_amount", "returned_amount", "outstanding", "status",
                  "print_count", "roll_ids", "pricing", "lines", "rolls", "warnings",
                  "created_at"]  # fmt: skip
        read_only_fields = ["number", "status", "buyer_name", "buyer_pan", "buyer_address",
                            "discount_total", "taxable_amount", "vat_amount", "total", "paid_amount",
                            "returned_amount", "print_count"]  # fmt: skip

    def get_warnings(self, obj) -> list[str]:
        return getattr(obj, "warnings", [])

    def _extract(self, v):
        rolls = _rolls(v.pop("roll_ids")) if "roll_ids" in v else None
        pricing = None
        if "pricing" in v:
            pricing = {}
            for p in v.pop("pricing"):
                pricing[p["variant"].pk] = {k: x for k, x in p.items() if k != "variant"}
        return rolls, pricing

    def create(self, v):
        rolls, pricing = self._extract(v)
        return services.create_invoice(header=v, rolls=rolls, pricing=pricing,
                                       user=self.context["request"].user)  # fmt: skip

    def update(self, inst, v):
        rolls, pricing = self._extract(v)
        return services.update_invoice(inst, header=v, rolls=rolls, pricing=pricing)


# ------------------------------------------------------------------ receipt


class ReceiptAllocationSerializer(serializers.ModelSerializer):
    invoice_number = serializers.CharField(source="invoice.number", read_only=True)

    class Meta:
        model = ReceiptAllocation
        fields = ["id", "invoice", "invoice_number", "amount"]


class CustomerReceiptSerializer(serializers.ModelSerializer):
    allocations = ReceiptAllocationSerializer(many=True, required=False)
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    account_name = serializers.CharField(source="account.name", read_only=True)
    unallocated = serializers.DecimalField(max_digits=16, decimal_places=2, read_only=True)

    class Meta:
        model = CustomerReceipt
        fields = ["id", "number", "customer", "customer_name", "date", "amount", "method", "account",
                  "account_name", "reference", "notes", "status", "is_auto", "unallocated",
                  "allocations", "created_at"]  # fmt: skip
        read_only_fields = ["number", "status", "is_auto"]
        extra_kwargs = {
            "account": {"required": False, "queryset": Account.objects.filter(is_cash_bank=True)}
        }

    def create(self, v):
        allocs = [dict(x) for x in v.pop("allocations", [])]
        return services.create_receipt(
            header=v, allocations=allocs, user=self.context["request"].user
        )


# ------------------------------------------------------------------ return


class ReturnLineSerializer(serializers.ModelSerializer):
    roll_no = serializers.CharField(source="invoice_roll.roll.roll_no", read_only=True)
    variant_sku = serializers.CharField(source="invoice_line.variant.sku", read_only=True)
    variant_name = serializers.SerializerMethodField()

    class Meta:
        model = SalesReturnLine
        fields = ["id", "roll_no", "variant_sku", "variant_name", "meters", "taxable", "vat"]

    def get_variant_name(self, obj) -> str:
        return _fabric_name(obj.invoice_line.variant)


class SalesReturnSerializer(serializers.ModelSerializer):
    invoice_roll_ids = serializers.ListField(child=serializers.IntegerField(), write_only=True)
    lines = ReturnLineSerializer(many=True, read_only=True)
    invoice_number = serializers.CharField(source="invoice.number", read_only=True)
    customer_name = serializers.CharField(source="customer.name", read_only=True)

    class Meta:
        model = SalesReturn
        fields = ["id", "number", "invoice", "invoice_number", "customer", "customer_name", "date",
                  "reason", "notes", "status", "taxable_amount", "vat_amount", "total",
                  "invoice_roll_ids", "lines", "created_at"]  # fmt: skip
        read_only_fields = ["number", "status", "customer", "taxable_amount", "vat_amount", "total"]

    def create(self, v):
        ids = v.pop("invoice_roll_ids")
        found = {i.pk: i for i in InvoiceRoll.objects.select_related("roll").filter(pk__in=ids)}
        if len(found) != len(set(ids)):
            raise serializers.ValidationError({"invoice_roll_ids": "Unknown invoice roll id."})
        return services.create_return(header=v, invoice_rolls=[found[i] for i in ids],
                                      user=self.context["request"].user)  # fmt: skip
