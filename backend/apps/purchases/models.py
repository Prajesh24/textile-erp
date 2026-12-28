from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.accounting.models import Account
from apps.core.models import TimeStampedModel
from apps.masters.models import RawMaterial, Supplier, Warehouse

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


class PurchaseOrder(_Document, _Totals):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        CONFIRMED = "confirmed", "Confirmed"
        PARTIAL = "partially_received", "Partially received"
        RECEIVED = "received", "Received"
        CANCELLED = "cancelled", "Cancelled"

    class Origin(models.TextChoices):
        NEPAL = "nepal", "Nepal (local)"
        INDIA = "india", "India (import)"

    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="+")
    origin = models.CharField(max_length=10, choices=Origin.choices, default=Origin.NEPAL)
    # Imports from India only: freight, and border tax charged on the goods value.
    transport_cost = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    border_tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("1.00"))
    border_tax_amount = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    expected_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)

    # Shipment stages of an import from India (tracking only; dates are filled in as they happen).
    bbni_no = models.CharField("BBNI no.", max_length=60, blank=True)
    bbni_date = models.DateField(null=True, blank=True)  # BBNI made at the bank, given to transport
    border_arrival_date = models.DateField(null=True, blank=True)  # yarn reached the border
    border_tax_paid_date = models.DateField(null=True, blank=True)
    border_tax_method = models.CharField(max_length=10, blank=True)  # cash / bank, paid at border
    border_tax_posted = models.BooleanField(default=False)  # the payment is in the books
    delivered_date = models.DateField(null=True, blank=True)  # yarn delivered to the mill
    payment_due_date = models.DateField(null=True, blank=True)  # whole amount due (about 3 months)
    # The goods receipt made automatically when the order is marked delivered.
    delivery_receipt = models.ForeignKey(
        "GoodsReceipt", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta(_Document.Meta):
        indexes = [models.Index(fields=["supplier", "status"])]

    @property
    def shipment_stage(self) -> str:
        if self.origin != self.Origin.INDIA:
            return ""
        for done, label in (
            (self.delivered_date, "Delivered"),
            (self.border_tax_paid_date, "Border tax paid"),
            (self.border_arrival_date, "At border"),
            (self.bbni_date, "BBNI sent"),
        ):
            if done:
                return label
        return "Ordered"


class PurchaseOrderLine(models.Model):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    raw_material = models.ForeignKey(RawMaterial, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(max_digits=14, decimal_places=3)
    rate = models.DecimalField(max_digits=14, decimal_places=4)
    vat_rate = models.DecimalField(max_digits=5, decimal_places=2, default=VAT_DEFAULT)
    taxable = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    vat = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    amount = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    received_qty = models.DecimalField(max_digits=14, decimal_places=3, default=ZERO)

    class Meta:
        ordering = ["id"]
        constraints = [models.CheckConstraint(condition=Q(qty__gt=0), name="pol_qty_pos")]

    def __str__(self) -> str:
        return f"{self.order_id}: {self.raw_material} {self.qty}"


class GoodsReceipt(_Document):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        POSTED = "posted", "Posted"
        CANCELLED = "cancelled", "Cancelled"

    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="+")
    order = models.ForeignKey(
        PurchaseOrder, null=True, blank=True, on_delete=models.PROTECT, related_name="receipts"
    )
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="+")
    supplier_ref = models.CharField("supplier challan no.", max_length=60, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    total_value = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)

    class Meta(_Document.Meta):
        indexes = [models.Index(fields=["supplier", "status"])]


class GoodsReceiptLine(models.Model):
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.CASCADE, related_name="lines")
    raw_material = models.ForeignKey(RawMaterial, on_delete=models.PROTECT, related_name="+")
    qty = models.DecimalField(max_digits=14, decimal_places=3)
    rate = models.DecimalField(max_digits=14, decimal_places=4)
    po_line = models.ForeignKey(
        PurchaseOrderLine, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # Share of the order's transport and border tax that is part of this yarn's cost.
    landed_cost = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)

    class Meta:
        ordering = ["id"]
        constraints = [models.CheckConstraint(condition=Q(qty__gt=0), name="grl_qty_pos")]

    def __str__(self) -> str:
        return f"{self.receipt_id}: {self.raw_material} {self.qty}"


class PurchaseInvoice(_Document, _Totals):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        POSTED = "posted", "Posted"
        CANCELLED = "cancelled", "Cancelled"

    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="+")
    receipt = models.ForeignKey(
        GoodsReceipt, null=True, blank=True, on_delete=models.PROTECT, related_name="invoices"
    )
    supplier_bill_no = models.CharField(max_length=60, blank=True)
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    paid_amount = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)

    class Meta(_Document.Meta):
        indexes = [
            models.Index(fields=["supplier", "status"]),
            models.Index(fields=["status", "due_date"]),
        ]

    @property
    def outstanding(self) -> Decimal:
        return self.total - self.paid_amount


class PurchaseInvoiceLine(models.Model):
    """Stock lines (raw_material) come from a GRN; expense lines (account) are standalone."""

    invoice = models.ForeignKey(PurchaseInvoice, on_delete=models.CASCADE, related_name="lines")
    raw_material = models.ForeignKey(
        RawMaterial, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    account = models.ForeignKey(
        Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    description = models.CharField(max_length=255, blank=True)
    qty = models.DecimalField(max_digits=14, decimal_places=3, default=Decimal("1"))
    rate = models.DecimalField(max_digits=14, decimal_places=4)
    vat_rate = models.DecimalField(max_digits=5, decimal_places=2, default=VAT_DEFAULT)
    taxable = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    vat = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    amount = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(raw_material__isnull=False, account__isnull=True)
                    | Q(raw_material__isnull=True, account__isnull=False)
                ),
                name="pil_stock_or_expense",
            ),  # fmt: skip
        ]

    def __str__(self) -> str:
        return f"{self.invoice_id}: {self.raw_material or self.account} {self.amount}"


class SupplierPayment(_Document):
    class Status(models.TextChoices):
        POSTED = "posted", "Posted"
        CANCELLED = "cancelled", "Cancelled"

    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        BANK = "bank", "Bank"
        CHEQUE = "cheque", "Cheque"

    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="+")
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    method = models.CharField(max_length=8, choices=Method.choices, default=Method.CASH)
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    reference = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.POSTED)

    class Meta(_Document.Meta):
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="spay_amount_pos")]
        indexes = [models.Index(fields=["supplier", "status"])]

    @property
    def unallocated(self) -> Decimal:
        used = sum((a.amount for a in self.allocations.all()), ZERO)
        return self.amount - used


class PaymentAllocation(models.Model):
    payment = models.ForeignKey(
        SupplierPayment, on_delete=models.CASCADE, related_name="allocations"
    )
    invoice = models.ForeignKey(
        PurchaseInvoice, on_delete=models.PROTECT, related_name="allocations"
    )
    amount = models.DecimalField(max_digits=16, decimal_places=2)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="palloc_amount_pos")]

    def __str__(self) -> str:
        return f"{self.payment_id} -> {self.invoice_id}: {self.amount}"
