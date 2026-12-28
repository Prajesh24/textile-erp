import datetime as dt
from decimal import Decimal

from rest_framework import serializers

from apps.masters.models import (
    Color,
    FabricQuality,
    FabricVariant,
    Loom,
    RawMaterial,
    Warehouse,
)

from . import services
from .models import (
    FabricRoll,
    StockAdjustment,
    StockAdjustmentLine,
    StockBalance,
    StockMovement,
    StockTransfer,
    StockTransferLine,
)


class FabricRollSerializer(serializers.ModelSerializer):
    variant_sku = serializers.CharField(source="variant.sku", read_only=True)
    quality_name = serializers.CharField(source="variant.quality.name", read_only=True)
    color_name = serializers.CharField(source="variant.color.name", read_only=True)
    reed_pick = serializers.CharField(source="variant.quality.reed_pick", read_only=True)
    loom_code = serializers.CharField(source="loom.code", read_only=True, default=None)
    warehouse_code = serializers.CharField(source="warehouse.code", read_only=True)
    age_days = serializers.SerializerMethodField()

    class Meta:
        model = FabricRoll
        fields = [
            "id", "roll_no", "variant", "variant_sku", "quality_name", "color_name", "reed_pick", "loom",
            "loom_code", "length_m", "weight_kg", "grade", "warehouse", "warehouse_code",
            "status", "produced_date", "age_days",
        ]  # fmt: skip

    def get_age_days(self, obj) -> int:
        return (dt.date.today() - obj.produced_date).days


class StockMovementSerializer(serializers.ModelSerializer):
    item_name = serializers.SerializerMethodField()
    warehouse_code = serializers.CharField(source="warehouse.code", read_only=True)
    unit_code = serializers.CharField(source="unit.code", read_only=True)
    roll_no = serializers.CharField(source="roll.roll_no", read_only=True, default=None)

    class Meta:
        model = StockMovement
        fields = [
            "id", "date", "item_name", "raw_material", "variant", "roll", "roll_no", "warehouse",
            "warehouse_code", "qty_in", "qty_out", "unit_code", "rate", "value", "movement_type",
            "ref_type", "ref_id", "ref_no", "is_reversal", "created_at",
        ]  # fmt: skip

    def get_item_name(self, obj) -> str:
        return str(obj.raw_material or obj.variant)


class StockBalanceSerializer(serializers.ModelSerializer):
    item_name = serializers.SerializerMethodField()
    warehouse_code = serializers.CharField(source="warehouse.code", read_only=True)
    avg_cost = serializers.DecimalField(max_digits=18, decimal_places=4, read_only=True)

    class Meta:
        model = StockBalance
        fields = ["id", "raw_material", "variant", "item_name", "warehouse", "warehouse_code",
                  "qty", "value", "avg_cost"]  # fmt: skip

    def get_item_name(self, obj) -> str:
        return str(obj.raw_material or obj.variant)


# ------------------------------------------------------------------ opening stock


class OpeningMaterialLine(serializers.Serializer):
    raw_material = serializers.PrimaryKeyRelatedField(
        queryset=RawMaterial.objects.filter(is_active=True)
    )
    warehouse = serializers.PrimaryKeyRelatedField(
        queryset=Warehouse.objects.filter(is_active=True), required=False
    )
    qty = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=0)
    rate = serializers.DecimalField(max_digits=16, decimal_places=4, min_value=0, default=0)


class OpeningRollLine(serializers.Serializer):
    variant = serializers.PrimaryKeyRelatedField(
        queryset=FabricVariant.objects.filter(is_active=True), required=False
    )
    quality = serializers.PrimaryKeyRelatedField(
        queryset=FabricQuality.objects.filter(is_active=True), required=False, write_only=True
    )
    color = serializers.PrimaryKeyRelatedField(
        queryset=Color.objects.filter(is_active=True), required=False, write_only=True
    )
    warehouse = serializers.PrimaryKeyRelatedField(
        queryset=Warehouse.objects.filter(is_active=True), required=False
    )
    loom = serializers.PrimaryKeyRelatedField(
        queryset=Loom.objects.all(), required=False, allow_null=True
    )
    length_m = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0)
    weight_kg = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0, default=0)
    grade = serializers.ChoiceField(choices=FabricRoll.Grade.choices, default="A")
    rate_per_m = serializers.DecimalField(max_digits=16, decimal_places=4, min_value=0, default=0)
    roll_no = serializers.CharField(max_length=40, required=False, allow_blank=True)

    def validate(self, attrs):
        """Accept either a variant, or a quality + colour (the variant is created if new)."""
        quality, color = attrs.pop("quality", None), attrs.pop("color", None)
        if not attrs.get("variant"):
            if not (quality and color):
                raise serializers.ValidationError("Choose the fabric type and the color.")
            variant, _ = FabricVariant.objects.get_or_create(quality=quality, color=color)
            if not variant.is_active:
                variant.is_active = True
                variant.save(update_fields=["is_active", "updated_at"])
            attrs["variant"] = variant
        return attrs


class OpeningStockSerializer(serializers.Serializer):
    date = serializers.DateField()
    materials = OpeningMaterialLine(many=True, required=False)
    rolls = OpeningRollLine(many=True, required=False)


# ------------------------------------------------------------------ documents with lines


class AdjustmentLineSerializer(serializers.ModelSerializer):
    raw_material_name = serializers.CharField(
        source="raw_material.name", read_only=True, default=None
    )
    roll_no = serializers.CharField(source="roll.roll_no", read_only=True, default=None)

    class Meta:
        model = StockAdjustmentLine
        fields = [
            "id",
            "raw_material",
            "raw_material_name",
            "roll",
            "roll_no",
            "qty_change",
            "rate",
        ]


class AdjustmentSerializer(serializers.ModelSerializer):
    lines = AdjustmentLineSerializer(many=True)
    warehouse_code = serializers.CharField(source="warehouse.code", read_only=True)
    approved_by_name = serializers.CharField(
        source="approved_by.username", read_only=True, default=None
    )

    class Meta:
        model = StockAdjustment
        fields = [
            "id", "number", "date", "kind", "warehouse", "warehouse_code", "reason", "notes",
            "status", "approved_by_name", "approved_at", "rejection_reason", "lines", "created_at",
        ]  # fmt: skip
        read_only_fields = ["number", "status", "approved_at", "rejection_reason"]

    def _split(self, validated):
        lines = validated.pop("lines")
        return validated, [dict(ln) for ln in lines]

    def create(self, validated):
        header, lines = self._split(validated)
        return services.create_adjustment(
            header=header, lines=lines, user=self.context["request"].user
        )

    def update(self, instance, validated):
        header, lines = self._split(validated)
        return services.update_adjustment(instance, header=header, lines=lines)


class TransferLineSerializer(serializers.ModelSerializer):
    raw_material_name = serializers.CharField(
        source="raw_material.name", read_only=True, default=None
    )
    roll_no = serializers.CharField(source="roll.roll_no", read_only=True, default=None)

    class Meta:
        model = StockTransferLine
        fields = ["id", "raw_material", "raw_material_name", "roll", "roll_no", "qty"]


class TransferSerializer(serializers.ModelSerializer):
    lines = TransferLineSerializer(many=True)
    from_code = serializers.CharField(source="from_warehouse.code", read_only=True)
    to_code = serializers.CharField(source="to_warehouse.code", read_only=True)

    class Meta:
        model = StockTransfer
        fields = [
            "id", "number", "date", "from_warehouse", "from_code", "to_warehouse", "to_code",
            "notes", "status", "lines", "created_at",
        ]  # fmt: skip
        read_only_fields = ["number", "status"]

    def create(self, validated):
        lines = [dict(ln) for ln in validated.pop("lines")]
        return services.create_transfer(
            header=validated, lines=lines, user=self.context["request"].user
        )

    def update(self, instance, validated):
        lines = [dict(ln) for ln in validated.pop("lines")]
        return services.update_transfer(instance, header=validated, lines=lines)


class FabricAddSerializer(serializers.Serializer):
    rolls = serializers.ListField(
        child=serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01")),
        min_length=1,
        max_length=200,
    )  # meters of each roll
    date = serializers.DateField(required=False)
    loom = serializers.PrimaryKeyRelatedField(
        queryset=Loom.objects.filter(is_active=True), required=False, allow_null=True
    )
    use_yarn = serializers.BooleanField(required=False, default=True)


class FabricTakeLine(serializers.Serializer):
    roll = serializers.IntegerField()
    meters = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))


class FabricSubtractSerializer(serializers.Serializer):
    rolls = FabricTakeLine(many=True, allow_empty=False)
    date = serializers.DateField(required=False)
    note = serializers.CharField(max_length=200, required=False, allow_blank=True)


class YarnQuantitySerializer(serializers.Serializer):
    qty = serializers.DecimalField(max_digits=14, decimal_places=3, min_value=Decimal("0.001"))
    rate = serializers.DecimalField(
        max_digits=16, decimal_places=4, min_value=0, required=False, allow_null=True
    )
    date = serializers.DateField(required=False)
    note = serializers.CharField(max_length=200, required=False, allow_blank=True)
