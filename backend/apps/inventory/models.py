from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedModel
from apps.masters.models import FabricVariant, Loom, RawMaterial, Unit, Warehouse

ZERO = Decimal("0")


class FabricRoll(TimeStampedModel):
    class Grade(models.TextChoices):
        A = "A", "A"
        B = "B", "B"
        REJECT = "REJECT", "Reject"

    class Status(models.TextChoices):
        IN_STOCK = "in_stock", "In stock"
        RESERVED = "reserved", "Reserved"
        SOLD = "sold", "Sold"
        RETURNED = "returned", "Returned"
        DAMAGED = "damaged", "Damaged / written off"
        VOID = "void", "Void (production cancelled)"

    class Origin(models.TextChoices):
        PRODUCTION = "production", "Production entry"
        ADDED = "added", "Added as production"  # rolls added on a fabric card
        OPENING = "opening", "Opening stock"
        CUT = "cut", "Remainder after a cut"

    roll_no = models.CharField(max_length=40, unique=True)
    variant = models.ForeignKey(FabricVariant, on_delete=models.PROTECT, related_name="rolls")
    loom = models.ForeignKey(
        Loom, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    length_m = models.DecimalField(max_digits=12, decimal_places=2)
    weight_kg = models.DecimalField(max_digits=12, decimal_places=3, default=ZERO)
    grade = models.CharField(max_length=6, choices=Grade.choices, default=Grade.A)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.IN_STOCK)
    origin = models.CharField(max_length=12, choices=Origin.choices, default=Origin.PRODUCTION)
    produced_date = models.DateField(db_index=True)
    production_entry = models.ForeignKey(
        "production.ProductionEntry",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="rolls",
    )

    class Meta:
        ordering = ["-produced_date", "-id"]
        indexes = [
            models.Index(fields=["status", "variant"]),
            models.Index(fields=["warehouse", "status"]),
        ]
        constraints = [models.CheckConstraint(condition=Q(length_m__gt=0), name="roll_length_pos")]

    def __str__(self) -> str:
        return self.roll_no


class MovementType(models.TextChoices):
    PURCHASE_RECEIPT = "PURCHASE_RECEIPT", "Purchase receipt"
    PRODUCTION_IN = "PRODUCTION_IN", "Production in"
    MATERIAL_ISSUE = "MATERIAL_ISSUE", "Material issue"
    SALE_OUT = "SALE_OUT", "Sale out"
    SALES_RETURN = "SALES_RETURN", "Sales return"
    PURCHASE_RETURN = "PURCHASE_RETURN", "Purchase return"
    TRANSFER_IN = "TRANSFER_IN", "Transfer in"
    TRANSFER_OUT = "TRANSFER_OUT", "Transfer out"
    ADJUSTMENT = "ADJUSTMENT", "Adjustment"
    DAMAGE = "DAMAGE", "Damage"
    OPENING = "OPENING", "Opening stock"


class ImmutableQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Stock movements are immutable.")

    def delete(self):
        raise ValidationError("Stock movements are immutable.")

    def bulk_update(self, *args, **kwargs):
        raise ValidationError("Stock movements are immutable.")


class StockMovement(models.Model):
    """Append-only stock ledger. Current stock is the sum of these rows.

    Create rows only through `inventory.services.post_movement`.
    """

    date = models.DateField(db_index=True)
    raw_material = models.ForeignKey(
        RawMaterial, null=True, blank=True, on_delete=models.PROTECT, related_name="movements"
    )
    variant = models.ForeignKey(
        FabricVariant, null=True, blank=True, on_delete=models.PROTECT, related_name="movements"
    )
    roll = models.ForeignKey(
        FabricRoll, null=True, blank=True, on_delete=models.PROTECT, related_name="movements"
    )
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="movements")
    qty_in = models.DecimalField(max_digits=14, decimal_places=3, default=ZERO)
    qty_out = models.DecimalField(max_digits=14, decimal_places=3, default=ZERO)
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    rate = models.DecimalField(max_digits=16, decimal_places=4, default=ZERO)
    value = models.DecimalField(max_digits=16, decimal_places=2, default=ZERO)
    movement_type = models.CharField(max_length=20, choices=MovementType.choices)
    ref_type = models.CharField(max_length=30, blank=True)
    ref_id = models.BigIntegerField(null=True, blank=True)
    ref_no = models.CharField(max_length=60, blank=True)
    is_reversal = models.BooleanField(default=False)
    reverses = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversed_by"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ImmutableQuerySet.as_manager()

    class Meta:
        ordering = ["date", "id"]
        indexes = [
            models.Index(fields=["raw_material", "warehouse", "date"]),
            models.Index(fields=["variant", "warehouse", "date"]),
            models.Index(fields=["ref_type", "ref_id"]),
            models.Index(fields=["movement_type", "date"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(raw_material__isnull=False, variant__isnull=True)
                    | Q(raw_material__isnull=True, variant__isnull=False)
                ),
                name="movement_one_item",
            ),  # fmt: skip
            models.CheckConstraint(
                condition=(Q(qty_in__gt=0, qty_out=0) | Q(qty_in=0, qty_out__gt=0)),
                name="movement_one_direction",
            ),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Stock movements are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Stock movements are immutable.")

    @property
    def quantity(self) -> Decimal:
        return self.qty_in - self.qty_out

    def __str__(self) -> str:
        return f"{self.date} {self.movement_type} {self.qty_in or -self.qty_out}"


class StockBalance(models.Model):
    """Derived cache of qty and value per item+warehouse. Written only by the stock service.

    Can always be rebuilt from StockMovement (see services.rebuild_balances).
    """

    raw_material = models.ForeignKey(
        RawMaterial, null=True, blank=True, on_delete=models.PROTECT, related_name="balances"
    )
    variant = models.ForeignKey(
        FabricVariant, null=True, blank=True, on_delete=models.PROTECT, related_name="balances"
    )
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="balances")
    qty = models.DecimalField(max_digits=16, decimal_places=3, default=ZERO)
    value = models.DecimalField(max_digits=18, decimal_places=2, default=ZERO)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["raw_material", "warehouse"],
                condition=Q(raw_material__isnull=False),
                name="uniq_balance_material_wh",
            ),
            models.UniqueConstraint(
                fields=["variant", "warehouse"],
                condition=Q(variant__isnull=False),
                name="uniq_balance_variant_wh",
            ),
        ]

    @property
    def avg_cost(self) -> Decimal:
        return (self.value / self.qty) if self.qty else ZERO

    def __str__(self) -> str:
        return f"{self.raw_material or self.variant} @ {self.warehouse}: {self.qty}"


class _DocumentBase(TimeStampedModel):
    number = models.CharField(max_length=40, unique=True)
    date = models.DateField(db_index=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        abstract = True
        ordering = ["-date", "-id"]

    def __str__(self) -> str:
        return self.number


class StockAdjustment(_DocumentBase):
    """Needs Admin approval before it touches stock. Editable while PENDING."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    class Kind(models.TextChoices):
        ADJUSTMENT = "adjustment", "Adjustment"
        DAMAGE = "damage", "Damage / write-off"

    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.ADJUSTMENT)
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="+")
    reason = models.CharField(max_length=255)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=255, blank=True)

    class Meta(_DocumentBase.Meta):
        indexes = [models.Index(fields=["status", "date"])]


class StockAdjustmentLine(models.Model):
    """Raw material: signed `qty_change` (+ needs `rate`). Fabric: write off a whole `roll`."""

    adjustment = models.ForeignKey(StockAdjustment, on_delete=models.CASCADE, related_name="lines")
    raw_material = models.ForeignKey(RawMaterial, null=True, blank=True, on_delete=models.PROTECT)
    roll = models.ForeignKey(FabricRoll, null=True, blank=True, on_delete=models.PROTECT)
    qty_change = models.DecimalField(max_digits=14, decimal_places=3, default=ZERO)
    rate = models.DecimalField(
        max_digits=16, decimal_places=4, null=True, blank=True,
        help_text="Cost per unit for increases; defaults to current average cost.",
    )  # fmt: skip

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(raw_material__isnull=False, roll__isnull=True)
                    | Q(raw_material__isnull=True, roll__isnull=False)
                ),
                name="adjline_one_item",
            ),  # fmt: skip
        ]

    def __str__(self) -> str:
        return f"{self.adjustment_id}: {self.raw_material or self.roll} {self.qty_change}"


class StockTransfer(_DocumentBase):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        POSTED = "posted", "Posted"
        CANCELLED = "cancelled", "Cancelled"

    from_warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="+")
    to_warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)

    class Meta(_DocumentBase.Meta):
        constraints = [
            models.CheckConstraint(
                condition=~Q(from_warehouse=models.F("to_warehouse")),
                name="transfer_distinct_warehouses",
            )
        ]


class StockTransferLine(models.Model):
    transfer = models.ForeignKey(StockTransfer, on_delete=models.CASCADE, related_name="lines")
    raw_material = models.ForeignKey(RawMaterial, null=True, blank=True, on_delete=models.PROTECT)
    roll = models.ForeignKey(FabricRoll, null=True, blank=True, on_delete=models.PROTECT)
    qty = models.DecimalField(max_digits=14, decimal_places=3, default=ZERO)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(raw_material__isnull=False, roll__isnull=True, qty__gt=0)
                    | Q(raw_material__isnull=True, roll__isnull=False)
                ),
                name="trfline_one_item",
            ),  # fmt: skip
        ]

    def __str__(self) -> str:
        return f"{self.transfer_id}: {self.raw_material or self.roll} {self.qty}"
