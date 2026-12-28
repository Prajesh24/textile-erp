from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import SoftDeleteModel, TimeStampedModel
from apps.masters.models import Employee, FabricVariant, Loom, RawMaterial, Warehouse

ZERO = Decimal("0")


class ProductionEntry(TimeStampedModel):
    """One loom, one shift. Editable as a draft; confirming posts stock and costs the fabric."""

    class Shift(models.TextChoices):
        DAY = "day", "Day"
        NIGHT = "night", "Night"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        CONFIRMED = "confirmed", "Confirmed"
        CANCELLED = "cancelled", "Cancelled"

    number = models.CharField(max_length=40, unique=True)
    date = models.DateField(db_index=True)
    shift = models.CharField(max_length=5, choices=Shift.choices, default=Shift.DAY)
    loom = models.ForeignKey(Loom, on_delete=models.PROTECT, related_name="production_entries")
    operator = models.ForeignKey(
        Employee, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    variant = models.ForeignKey(FabricVariant, on_delete=models.PROTECT, related_name="+")
    warehouse = models.ForeignKey(
        Warehouse, on_delete=models.PROTECT, related_name="+", help_text="Where the rolls go."
    )
    efficiency_pct = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    downtime_minutes = models.PositiveIntegerField(default=0)
    downtime_reason = models.CharField(max_length=200, blank=True)
    remarks = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)

    # Derived; set by the service (meters from roll lines, cost on confirmation).
    meters_produced = models.DecimalField(max_digits=12, decimal_places=2, default=ZERO)
    yarn_cost = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    cost_per_m = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name_plural = "production entries"
        indexes = [
            models.Index(fields=["date", "loom"]),
            models.Index(fields=["status", "date"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["loom", "date", "shift"],
                condition=~Q(status="cancelled"),
                name="uniq_entry_loom_date_shift",
            ),
            models.CheckConstraint(
                condition=Q(efficiency_pct__isnull=True)
                | (Q(efficiency_pct__gte=0) & Q(efficiency_pct__lte=100)),
                name="entry_efficiency_0_100",
            ),
        ]

    def __str__(self) -> str:
        return self.number


class ProductionRollLine(models.Model):
    entry = models.ForeignKey(ProductionEntry, on_delete=models.CASCADE, related_name="roll_lines")
    length_m = models.DecimalField(max_digits=12, decimal_places=2)
    weight_kg = models.DecimalField(max_digits=12, decimal_places=3, default=ZERO)
    grade = models.CharField(max_length=6, default="A")

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(length_m__gt=0), name="prl_length_pos")]

    def __str__(self) -> str:
        return f"{self.entry_id}: {self.length_m} m"


class ProductionYarnLine(models.Model):
    entry = models.ForeignKey(ProductionEntry, on_delete=models.CASCADE, related_name="yarn_lines")
    raw_material = models.ForeignKey(RawMaterial, on_delete=models.PROTECT, related_name="+")
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="+")
    qty_kg = models.DecimalField(max_digits=14, decimal_places=3)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(qty_kg__gt=0), name="pyl_qty_pos")]

    def __str__(self) -> str:
        return f"{self.entry_id}: {self.raw_material} {self.qty_kg}"


class LoomMaintenanceLog(TimeStampedModel, SoftDeleteModel):
    loom = models.ForeignKey(Loom, on_delete=models.PROTECT, related_name="maintenance_logs")
    date = models.DateField(db_index=True)
    issue = models.CharField(max_length=255)
    action = models.CharField("action taken", max_length=255, blank=True)
    downtime_minutes = models.PositiveIntegerField(default=0)
    cost = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)

    class Meta:
        ordering = ["-date", "-id"]
        indexes = [models.Index(fields=["loom", "date"])]

    def __str__(self) -> str:
        return f"{self.loom} {self.date}: {self.issue}"
