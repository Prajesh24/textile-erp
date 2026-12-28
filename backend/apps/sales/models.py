from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.accounting.models import Account
from apps.core.models import TimeStampedModel
from apps.inventory.models import FabricRoll
from apps.masters.models import Customer, FabricVariant

ZERO = Decimal("0")
VAT_DEFAULT = Decimal("13.00")


class _Document(TimeStampedModel):
    number = models.CharField(max_length=40, unique=True)
    date = models.DateField(db_index=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        abstract = True
        ordering = ["-date", "-id"]

    def __str__(self) -> str:
        return self.number


class _Totals(models.Model):
    taxable_amount = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    vat_amount = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    total = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)

    class Meta:
        abstract = True


class _PricedLine(models.Model):
    """qty (meters) x rate, less discount %, plus VAT."""

    rate = models.DecimalField("rate per meter", max_digits=14, decimal_places=2)
    discount_pct = models.DecimalField(max_digits=5, decimal_places=2, default=ZERO)
    vat_rate = models.DecimalField(max_digits=5, decimal_places=2, default=VAT_DEFAULT)
    discount_amount = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    taxable = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    vat = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    amount = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)

    class Meta:
        abstract = True


# ------------------------------------------------------------------ quotation / order


class Quotation(_Document, _Totals):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SENT = "sent", "Sent"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        CONVERTED = "converted", "Converted to order"

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="+")
    valid_until = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)


class QuotationLine(_PricedLine):
    quotation = models.ForeignKey(Quotation, on_delete=models.CASCADE, related_name="lines")
    variant = models.ForeignKey(FabricVariant, on_delete=models.PROTECT, related_name="+")
    qty_m = models.DecimalField("quantity (m)", max_digits=14, decimal_places=2)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.quotation_id}: {self.variant} {self.qty_m} m"


class SalesOrder(_Document, _Totals):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        CONFIRMED = "confirmed", "Confirmed"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="+")
    quotation = models.OneToOneField(
        Quotation, null=True, blank=True, on_delete=models.PROTECT, related_name="order"
    )
    delivery_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)

    class Meta(_Document.Meta):
        indexes = [models.Index(fields=["customer", "status"])]


class SalesOrderLine(_PricedLine):
    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name="lines")
    variant = models.ForeignKey(FabricVariant, on_delete=models.PROTECT, related_name="+")
    qty_m = models.DecimalField("quantity (m)", max_digits=14, decimal_places=2)
    invoiced_m = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.order_id}: {self.variant} {self.qty_m} m"


# ------------------------------------------------------------------ delivery


class DeliveryNote(_Document):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        POSTED = "posted", "Dispatched (rolls reserved)"
        INVOICED = "invoiced", "Invoiced"
        CANCELLED = "cancelled", "Cancelled"

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="+")
    order = models.ForeignKey(
        SalesOrder, null=True, blank=True, on_delete=models.PROTECT, related_name="deliveries"
    )
    vehicle_no = models.CharField(max_length=30, blank=True)
    transporter = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    print_count = models.PositiveIntegerField(default=0)

    class Meta(_Document.Meta):
        indexes = [models.Index(fields=["customer", "status"])]


class DeliveryRoll(models.Model):
    delivery = models.ForeignKey(DeliveryNote, on_delete=models.CASCADE, related_name="rolls")
    roll = models.ForeignKey(FabricRoll, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.delivery_id}: {self.roll_id}"


# ------------------------------------------------------------------ invoice


class SalesInvoice(_Document, _Totals):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        POSTED = "posted", "Posted"
        CANCELLED = "cancelled", "Cancelled"

    class Mode(models.TextChoices):
        CREDIT = "credit", "Credit"
        CASH = "cash", "Cash (paid on the spot)"

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="+")
    order = models.ForeignKey(
        SalesOrder, null=True, blank=True, on_delete=models.PROTECT, related_name="invoices"
    )
    delivery = models.ForeignKey(
        DeliveryNote, null=True, blank=True, on_delete=models.PROTECT, related_name="invoices"
    )
    due_date = models.DateField(null=True, blank=True)
    payment_mode = models.CharField(max_length=8, choices=Mode.choices, default=Mode.CREDIT)
    cash_method = models.CharField(
        max_length=8, default="cash", help_text="cash or bank, for cash sales"
    )
    # Buyer details are copied so the printed invoice never changes after the master is edited.
    buyer_name = models.CharField(max_length=200, blank=True)
    buyer_pan = models.CharField(max_length=20, blank=True)
    buyer_address = models.TextField(blank=True)
    discount_total = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    paid_amount = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    returned_amount = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    print_count = models.PositiveIntegerField(default=0)

    class Meta(_Document.Meta):
        indexes = [
            models.Index(fields=["customer", "status"]),
            models.Index(fields=["status", "date"]),
        ]

    @property
    def outstanding(self) -> Decimal:
        return self.total - self.paid_amount - self.returned_amount


class SalesInvoiceLine(_PricedLine):
    invoice = models.ForeignKey(SalesInvoice, on_delete=models.CASCADE, related_name="lines")
    variant = models.ForeignKey(FabricVariant, on_delete=models.PROTECT, related_name="+")
    meters = models.DecimalField(max_digits=14, decimal_places=2)
    rolls_count = models.PositiveIntegerField(default=0)
    # running totals of what has been credited back through sales returns
    returned_m = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    returned_taxable = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    returned_vat = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.invoice_id}: {self.variant} {self.meters} m"


class InvoiceRoll(models.Model):
    invoice = models.ForeignKey(SalesInvoice, on_delete=models.CASCADE, related_name="rolls")
    line = models.ForeignKey(SalesInvoiceLine, on_delete=models.CASCADE, related_name="rolls")
    roll = models.ForeignKey(FabricRoll, on_delete=models.PROTECT, related_name="+")
    length_m = models.DecimalField(max_digits=12, decimal_places=2)
    cost_value = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    returned = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.invoice_id}: {self.roll_id}"


# ------------------------------------------------------------------ receipt


class CustomerReceipt(_Document):
    class Status(models.TextChoices):
        POSTED = "posted", "Posted"
        CANCELLED = "cancelled", "Cancelled"

    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        BANK = "bank", "Bank"
        CHEQUE = "cheque", "Cheque"

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="+")
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    method = models.CharField(max_length=8, choices=Method.choices, default=Method.CASH)
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    reference = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.POSTED)
    is_auto = models.BooleanField(default=False, help_text="Created by a cash invoice.")

    class Meta(_Document.Meta):
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="crec_amount_pos")]
        indexes = [models.Index(fields=["customer", "status"])]

    @property
    def unallocated(self) -> Decimal:
        return self.amount - sum((a.amount for a in self.allocations.all()), ZERO)


class ReceiptAllocation(models.Model):
    receipt = models.ForeignKey(
        CustomerReceipt, on_delete=models.CASCADE, related_name="allocations"
    )
    invoice = models.ForeignKey(SalesInvoice, on_delete=models.PROTECT, related_name="allocations")
    amount = models.DecimalField(max_digits=16, decimal_places=2)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="ralloc_amount_pos")]

    def __str__(self) -> str:
        return f"{self.receipt_id} -> {self.invoice_id}: {self.amount}"


# ------------------------------------------------------------------ return (credit note)


class SalesReturn(_Document, _Totals):
    class Status(models.TextChoices):
        POSTED = "posted", "Posted"
        CANCELLED = "cancelled", "Cancelled"

    invoice = models.ForeignKey(SalesInvoice, on_delete=models.PROTECT, related_name="returns")
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="+")
    reason = models.CharField(max_length=255)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.POSTED)
    print_count = models.PositiveIntegerField(default=0)


class SalesReturnLine(models.Model):
    sales_return = models.ForeignKey(SalesReturn, on_delete=models.CASCADE, related_name="lines")
    invoice_roll = models.ForeignKey(InvoiceRoll, on_delete=models.PROTECT, related_name="+")
    invoice_line = models.ForeignKey(SalesInvoiceLine, on_delete=models.PROTECT, related_name="+")
    meters = models.DecimalField(max_digits=12, decimal_places=2)
    taxable = models.DecimalField(max_digits=16, decimal_places=2)
    vat = models.DecimalField(max_digits=16, decimal_places=2)
    cost_value = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.sales_return_id}: {self.invoice_roll_id}"
