from rest_framework import viewsets
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated

from apps.accounts_users.roles import Module, Role
from apps.core.api import AuditedMixin, ExcelExportMixin

from . import models as m
from . import serializers as s


class MasterPermission(BasePermission):
    """Read: anyone with the view's module (masters by default).

    Write: Admin plus the view's `write_roles`.
    """

    def has_permission(self, request, view):
        u = request.user
        if not (u and u.is_authenticated and u.has_module(view.module)):
            return False
        if request.method in SAFE_METHODS:
            return True
        return u.is_superuser or u.role == Role.ADMIN or u.role in view.write_roles


class MasterViewSet(ExcelExportMixin, AuditedMixin, viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated, MasterPermission]
    module = Module.MASTERS
    write_roles: tuple[str, ...] = ()
    filterset_fields: list[str] = ["is_active"]
    search_fields: list[str] = []
    ordering_fields = "__all__"


class UnitViewSet(MasterViewSet):
    queryset = m.Unit.objects.all()
    serializer_class = s.UnitSerializer
    write_roles = (Role.STORE,)
    search_fields = ["code", "name"]
    export_name = "units"
    export_fields = [("Code", "code"), ("Name", "name"), ("Active", "is_active")]


class WarehouseViewSet(MasterViewSet):
    queryset = m.Warehouse.objects.all()
    serializer_class = s.WarehouseSerializer
    write_roles = (Role.STORE,)
    search_fields = ["code", "name"]
    export_name = "warehouses"
    export_fields = [("Code", "code"), ("Name", "name"), ("Active", "is_active")]


class LoomViewSet(MasterViewSet):
    queryset = m.Loom.objects.select_related("current_quality", "current_color")
    serializer_class = s.LoomSerializer
    write_roles = (Role.PRODUCTION,)
    filterset_fields = ["is_active", "status"]
    search_fields = ["code", "name", "model_type"]
    export_name = "looms"
    export_fields = [
        ("Code", "code"), ("Name", "name"), ("Type/model", "model_type"),
        ("Max width (in)", "max_width_inch"), ("Status", "status"), ("Active", "is_active"),
    ]  # fmt: skip


class FabricQualityViewSet(MasterViewSet):
    queryset = m.FabricQuality.objects.all()
    serializer_class = s.FabricQualitySerializer
    write_roles = (Role.STORE, Role.PRODUCTION)
    search_fields = ["code", "name", "weave_type"]
    export_name = "fabric-qualities"
    export_fields = [
        ("Code", "code"), ("Name", "name"), ("Weave", "weave_type"), ("GSM", "gsm"),
        ("Width (in)", "width_inch"), ("Warp", "warp_count"), ("Weft", "weft_count"),
        ("Reed/pick", "reed_pick"), ("Std rate/m", "standard_rate"), ("Active", "is_active"),
    ]  # fmt: skip


class ColorViewSet(MasterViewSet):
    queryset = m.Color.objects.all()
    serializer_class = s.ColorSerializer
    write_roles = (Role.STORE, Role.PRODUCTION)
    search_fields = ["code", "name"]
    export_name = "colors"
    export_fields = [("Code", "code"), ("Name", "name"), ("Hex", "hex"), ("Active", "is_active")]


class FabricVariantViewSet(MasterViewSet):
    queryset = m.FabricVariant.objects.select_related("quality", "color")
    serializer_class = s.FabricVariantSerializer
    write_roles = (Role.STORE, Role.SALES)
    filterset_fields = ["is_active", "quality", "color"]
    search_fields = ["sku", "quality__name", "color__name"]
    export_name = "fabric-variants"
    export_fields = [
        ("SKU", "sku"), ("Quality", "quality.name"), ("Color", "color.name"),
        ("Selling price/m", "selling_price"), ("Reorder level (m)", "reorder_level_m"),
        ("Active", "is_active"),
    ]  # fmt: skip


class RawMaterialViewSet(MasterViewSet):
    queryset = m.RawMaterial.objects.select_related("unit")
    serializer_class = s.RawMaterialSerializer
    write_roles = (Role.STORE,)
    filterset_fields = ["is_active", "type"]
    search_fields = ["code", "name", "count_denier", "company"]
    export_name = "raw-materials"
    export_fields = [
        ("Code", "code"), ("Name", "name"), ("Type", "type"), ("Count/denier", "count_denier"),
        ("Unit", "unit.code"), ("Reorder level", "reorder_level"), ("Active", "is_active"),
    ]  # fmt: skip


_PARTY_EXPORT = [
    ("Name", "name"), ("PAN/VAT", "pan_vat_no"), ("Phone", "phone"), ("Email", "email"),
    ("Address", "address"), ("Credit days", "credit_days"),
    ("Opening balance", "opening_balance"),
]  # fmt: skip


class CustomerViewSet(MasterViewSet):
    queryset = m.Customer.objects.all()
    serializer_class = s.CustomerSerializer
    write_roles = (Role.SALES, Role.ACCOUNTANT)
    search_fields = ["name", "pan_vat_no", "phone"]
    export_name = "customers"
    export_fields = [*_PARTY_EXPORT, ("Credit limit", "credit_limit"), ("Active", "is_active")]


class SupplierViewSet(MasterViewSet):
    queryset = m.Supplier.objects.all()
    serializer_class = s.SupplierSerializer
    write_roles = (Role.ACCOUNTANT, Role.STORE)
    search_fields = ["name", "pan_vat_no", "phone"]
    export_name = "suppliers"
    export_fields = [*_PARTY_EXPORT, ("Active", "is_active")]


class EmployeeViewSet(MasterViewSet):
    queryset = m.Employee.objects.all()
    serializer_class = s.EmployeeSerializer
    write_roles = (Role.PRODUCTION,)
    search_fields = ["name", "phone", "role"]
    export_name = "employees"
    export_fields = [
        ("Name", "name"),
        ("Phone", "phone"),
        ("Role", "role"),
        ("Active", "is_active"),
    ]
