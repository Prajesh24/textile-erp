from rest_framework import serializers

from apps.accounts_users.permissions import can_see_values

from . import services
from .models import LoomMaintenanceLog, ProductionEntry, ProductionRollLine, ProductionYarnLine


class RollLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductionRollLine
        fields = ["id", "length_m", "weight_kg", "grade"]
        extra_kwargs = {"weight_kg": {"required": False}, "grade": {"required": False}}


class YarnLineSerializer(serializers.ModelSerializer):
    raw_material_name = serializers.CharField(source="raw_material.name", read_only=True)
    warehouse_code = serializers.CharField(source="warehouse.code", read_only=True)

    class Meta:
        model = ProductionYarnLine
        fields = [
            "id",
            "raw_material",
            "raw_material_name",
            "warehouse",
            "warehouse_code",
            "qty_kg",
        ]


class ProductionEntrySerializer(serializers.ModelSerializer):
    roll_lines = RollLineSerializer(many=True)
    yarn_lines = YarnLineSerializer(many=True)
    loom_code = serializers.CharField(source="loom.code", read_only=True)
    operator_name = serializers.CharField(source="operator.name", read_only=True, default=None)
    variant_sku = serializers.CharField(source="variant.sku", read_only=True)
    warehouse_code = serializers.CharField(source="warehouse.code", read_only=True)
    roll_numbers = serializers.SerializerMethodField()

    class Meta:
        model = ProductionEntry
        fields = [
            "id", "number", "date", "shift", "loom", "loom_code", "operator", "operator_name",
            "variant", "variant_sku", "warehouse", "warehouse_code", "efficiency_pct",
            "downtime_minutes", "downtime_reason", "remarks", "status", "meters_produced",
            "yarn_cost", "cost_per_m", "roll_lines", "yarn_lines", "roll_numbers", "created_at",
        ]  # fmt: skip
        read_only_fields = ["number", "status", "meters_produced", "yarn_cost", "cost_per_m"]
        # Slot uniqueness (ignoring cancelled entries) is enforced in services._check_slot_free.
        validators: list = []

    COST_FIELDS = ("yarn_cost", "cost_per_m")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        if request is not None and not can_see_values(request.user):
            for f in self.COST_FIELDS:
                data.pop(f, None)
        return data

    def get_roll_numbers(self, obj) -> list[str]:
        return [r.roll_no for r in obj.rolls.all()]

    def _split(self, validated):
        yarn = [dict(x) for x in validated.pop("yarn_lines")]
        rolls = [dict(x) for x in validated.pop("roll_lines")]
        return validated, yarn, rolls

    def create(self, validated):
        header, yarn, rolls = self._split(validated)
        return services.create_entry(
            header=header, yarn_lines=yarn, roll_lines=rolls, user=self.context["request"].user
        )

    def update(self, instance, validated):
        header, yarn, rolls = self._split(validated)
        return services.update_entry(instance, header=header, yarn_lines=yarn, roll_lines=rolls)


class MaintenanceSerializer(serializers.ModelSerializer):
    loom_code = serializers.CharField(source="loom.code", read_only=True)

    class Meta:
        model = LoomMaintenanceLog
        fields = "__all__"
