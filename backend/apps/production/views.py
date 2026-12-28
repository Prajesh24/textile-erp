import datetime as dt

import django_filters as df
from django.db.models import Count, Sum
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts_users.permissions import HasModuleAccess, can_see_values
from apps.accounts_users.roles import Module, Role
from apps.core import services as core
from apps.core.api import ExcelExportMixin
from apps.masters.models import Loom
from apps.masters.views import MasterViewSet

from . import services
from .models import LoomMaintenanceLog, ProductionEntry
from .serializers import MaintenanceSerializer, ProductionEntrySerializer


class EntryFilter(df.FilterSet):
    date_from = df.DateFilter(field_name="date", lookup_expr="gte")
    date_to = df.DateFilter(field_name="date", lookup_expr="lte")

    class Meta:
        model = ProductionEntry
        fields = ["status", "loom", "shift", "variant", "operator"]


class ProductionEntryViewSet(
    ExcelExportMixin,
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Create / read / edit-while-draft. Confirm and cancel are actions; there is no DELETE."""

    permission_classes = [IsAuthenticated, HasModuleAccess]
    module = Module.PRODUCTION
    serializer_class = ProductionEntrySerializer
    queryset = ProductionEntry.objects.select_related(
        "loom", "operator", "variant", "warehouse"
    ).prefetch_related("roll_lines", "yarn_lines__raw_material", "yarn_lines__warehouse", "rolls")
    filterset_class = EntryFilter
    search_fields = ["number", "remarks", "loom__code", "variant__sku"]
    ordering_fields = ["date", "number", "meters_produced", "id"]
    export_name = "production-entries"
    export_fields = [
        ("Number", "number"), ("Date", "date"), ("Shift", "shift"), ("Loom", "loom.code"),
        ("Operator", "operator.name"), ("Fabric", "variant.sku"), ("Meters", "meters_produced"),
        ("Efficiency %", "efficiency_pct"), ("Downtime (min)", "downtime_minutes"),
        ("Yarn cost", "yarn_cost"), ("Cost / m", "cost_per_m"), ("Status", "status"),
    ]  # fmt: skip

    def get_export_fields(self):
        if can_see_values(self.request.user):
            return self.export_fields
        return [f for f in self.export_fields if f[0] not in ("Yarn cost", "Cost / m")]

    def _audit(self, obj, act, changes=None):
        core.log_audit(
            user=self.request.user, action=act, instance=obj, changes=changes, request=self.request
        )

    def perform_create(self, serializer):
        self._audit(serializer.save(), "create")

    def perform_update(self, serializer):
        self._audit(serializer.save(), "update")

    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        obj = services.confirm_entry(self.get_object(), user=request.user)
        self._audit(obj, "update", {"status": ["draft", "confirmed"]})
        return Response(self.get_serializer(obj).data)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        entry = self.get_object()
        old = entry.status
        obj = services.cancel_entry(entry, user=request.user)
        self._audit(obj, "cancel", {"status": [old, "cancelled"]})
        return Response(self.get_serializer(obj).data)


class MaintenanceViewSet(MasterViewSet):
    """Loom maintenance history. Logs are deactivated, never deleted."""

    module = Module.PRODUCTION
    write_roles = (Role.PRODUCTION,)
    queryset = LoomMaintenanceLog.objects.select_related("loom")
    serializer_class = MaintenanceSerializer
    filterset_fields = ["is_active", "loom"]
    search_fields = ["issue", "action", "loom__code"]
    export_name = "loom-maintenance"
    export_fields = [
        ("Date", "date"), ("Loom", "loom.code"), ("Issue", "issue"), ("Action", "action"),
        ("Downtime (min)", "downtime_minutes"), ("Cost", "cost"),
    ]  # fmt: skip


class LoomBoardView(APIView):
    """Every active loom with its status and today's confirmed output."""

    permission_classes = [IsAuthenticated, HasModuleAccess]
    module = Module.PRODUCTION

    def get(self, request):
        today = dt.date.today()
        out = {
            r["loom"]: r
            for r in ProductionEntry.objects.filter(
                date=today, status=ProductionEntry.Status.CONFIRMED
            )
            .values("loom")
            .annotate(meters=Sum("meters_produced"), shifts=Count("id"))
        }
        board = [
            {
                "id": loom.pk,
                "code": loom.code,
                "name": loom.name,
                "status": loom.status,
                "fabric_type": loom.current_quality.name if loom.current_quality else None,
                "quality_id": loom.current_quality_id,
                "color_id": loom.current_color_id,
                "color": loom.current_color.name if loom.current_color else None,
                "meters_today": out.get(loom.pk, {}).get("meters") or 0,
                "shifts_today": out.get(loom.pk, {}).get("shifts") or 0,
            }
            for loom in Loom.objects.filter(is_active=True)
            .select_related("current_quality", "current_color")
            .order_by("code")
        ]
        return Response(
            {
                "date": today.isoformat(),
                "total_meters_today": sum(b["meters_today"] for b in board),
                "looms": board,
            }
        )


class MonthlyProductionView(APIView):
    """Fabric made per month (BS or AD), from production entries and rolls added on a card."""

    permission_classes = [IsAuthenticated, HasModuleAccess]
    module = Module.PRODUCTION

    def get(self, request):
        from django.core.exceptions import ValidationError

        from .monthly import monthly_production

        try:
            months = int(request.query_params.get("months", 12))
        except ValueError as exc:
            raise ValidationError("months must be a number.") from exc
        return Response(
            monthly_production(
                calendar=request.query_params.get("calendar", "bs"),
                group=request.query_params.get("group", "total"),
                months=months,
            )
        )
