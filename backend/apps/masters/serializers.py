from rest_framework import serializers

from . import models as m


def _simple(model, **extra):
    meta = type("Meta", (), {"model": model, "fields": "__all__"})
    return type(
        f"{model.__name__}Serializer", (serializers.ModelSerializer,), {"Meta": meta, **extra}
    )


UnitSerializer = _simple(m.Unit)
WarehouseSerializer = _simple(m.Warehouse)
FabricQualitySerializer = _simple(m.FabricQuality)
ColorSerializer = _simple(m.Color)
CustomerSerializer = _simple(m.Customer)
SupplierSerializer = _simple(m.Supplier)
EmployeeSerializer = _simple(m.Employee)


LoomSerializer = _simple(
    m.Loom,
    current_quality_name=serializers.CharField(
        source="current_quality.name", read_only=True, default=None
    ),
    current_color_name=serializers.CharField(
        source="current_color.name", read_only=True, default=None
    ),
)


class FabricVariantSerializer(serializers.ModelSerializer):
    quality_name = serializers.CharField(source="quality.name", read_only=True)
    quality_code = serializers.CharField(source="quality.code", read_only=True)
    color_name = serializers.CharField(source="color.name", read_only=True)

    class Meta:
        model = m.FabricVariant
        fields = "__all__"
        read_only_fields = ["sku"]


class RawMaterialSerializer(serializers.ModelSerializer):
    unit_code = serializers.CharField(source="unit.code", read_only=True)
    color_name = serializers.CharField(source="color.name", read_only=True, default=None)

    class Meta:
        model = m.RawMaterial
        fields = "__all__"
