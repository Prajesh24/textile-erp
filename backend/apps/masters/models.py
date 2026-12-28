from decimal import Decimal

from django.db import models

from apps.core.models import SoftDeleteModel, TimeStampedModel


class Unit(TimeStampedModel, SoftDeleteModel):
    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=50)

    class Meta:
        ordering = ["code"]

    def __str__(self) -> str:
        return self.code


class Warehouse(TimeStampedModel, SoftDeleteModel):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=100)

    class Meta:
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.code} - {self.name}"


class Loom(TimeStampedModel, SoftDeleteModel):
    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        IDLE = "idle", "Idle"
        MAINTENANCE = "maintenance", "Maintenance"
        BREAKDOWN = "breakdown", "Breakdown"

    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=100, blank=True)
    model_type = models.CharField("type / model", max_length=100, blank=True)
    max_width_inch = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.IDLE)
    # What the loom is weaving right now (informational; production entries record actuals).
    current_quality = models.ForeignKey(
        "FabricQuality", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    current_color = models.ForeignKey(
        "Color", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["code"]

    def __str__(self) -> str:
        return self.code


class FabricQuality(TimeStampedModel, SoftDeleteModel):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=100)
    weave_type = models.CharField(max_length=50, blank=True)
    gsm = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    width_inch = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    warp_count = models.CharField(max_length=30, blank=True)
    weft_count = models.CharField(max_length=30, blank=True)
    reed_pick = models.CharField(max_length=30, blank=True)
    description = models.TextField(blank=True)
    standard_rate = models.DecimalField(
        "standard rate per meter", max_digits=12, decimal_places=2, default=Decimal("0")
    )
    # Yarn used per 100 m of this fabric (bags). Rolls added to stock use it up automatically.
    warp_yarn = models.ForeignKey(
        "RawMaterial", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    warp_bags_per_100m = models.DecimalField(max_digits=8, decimal_places=3, default=Decimal("0"))
    weft_yarn = models.ForeignKey(
        "RawMaterial", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    weft_bags_per_100m = models.DecimalField(max_digits=8, decimal_places=3, default=Decimal("0"))

    class Meta:
        ordering = ["code"]
        verbose_name_plural = "fabric qualities"

    def __str__(self) -> str:
        return f"{self.code} - {self.name}"


class Color(TimeStampedModel, SoftDeleteModel):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=50)
    hex = models.CharField(max_length=7, blank=True, help_text="e.g. #FF0000")

    class Meta:
        ordering = ["code"]

    def __str__(self) -> str:
        return self.name


class FabricVariant(TimeStampedModel, SoftDeleteModel):
    """The sellable product: a quality in a colour."""

    quality = models.ForeignKey(FabricQuality, on_delete=models.PROTECT, related_name="variants")
    color = models.ForeignKey(Color, on_delete=models.PROTECT, related_name="variants")
    sku = models.CharField(max_length=60, unique=True, editable=False)
    selling_price = models.DecimalField(
        "selling price per meter", max_digits=12, decimal_places=2, default=Decimal("0")
    )
    reorder_level_m = models.DecimalField(
        "reorder level (meters)", max_digits=12, decimal_places=2, default=Decimal("0")
    )

    class Meta:
        ordering = ["sku"]
        constraints = [
            models.UniqueConstraint(fields=["quality", "color"], name="uniq_variant_quality_color")
        ]

    def save(self, *args, **kwargs):
        self.sku = f"{self.quality.code}-{self.color.code}".upper().replace(" ", "")
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.sku


class RawMaterial(TimeStampedModel, SoftDeleteModel):
    class Type(models.TextChoices):
        YARN = "yarn", "Yarn"
        DYE = "dye", "Dye"
        CHEMICAL = "chemical", "Chemical"
        CONSUMABLE = "consumable", "Consumable"

    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=100)
    type = models.CharField(max_length=12, choices=Type.choices, default=Type.YARN)
    count_denier = models.CharField("count / denier", max_length=30, blank=True)
    color = models.ForeignKey(
        "Color", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    company = models.CharField(
        "company / brand", max_length=100, blank=True, help_text="Who makes or sells this yarn."
    )
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+")
    reorder_level = models.DecimalField(max_digits=14, decimal_places=3, default=Decimal("0"))

    class Meta:
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.code} - {self.name}"


class Party(TimeStampedModel, SoftDeleteModel):
    name = models.CharField(max_length=200)
    pan_vat_no = models.CharField("PAN / VAT no.", max_length=20, blank=True)
    phone = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    credit_days = models.PositiveIntegerField(default=0)
    opening_balance = models.DecimalField(
        max_digits=16, decimal_places=2, default=Decimal("0"),
        help_text="Positive = they owe us (customer) / we owe them (supplier).",
    )  # fmt: skip

    class Meta:
        abstract = True
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Customer(Party):
    credit_limit = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal("0"))

    class Meta(Party.Meta):
        indexes = [models.Index(fields=["name"])]


class Supplier(Party):
    class Meta(Party.Meta):
        indexes = [models.Index(fields=["name"])]


class Employee(TimeStampedModel, SoftDeleteModel):
    name = models.CharField(max_length=100)
    phone = models.CharField(max_length=50, blank=True)
    role = models.CharField(max_length=50, blank=True, help_text="e.g. Loom operator")

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name
