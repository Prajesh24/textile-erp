import datetime as dt

import django_filters as df
from django.db import connection
from rest_framework import generics, permissions
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.accounts_users.permissions import IsAdminRole
from apps.core.api import ExcelExportMixin

from . import bsdate, services
from .models import AppSetting, AuditLog, FiscalYear
from .serializers import AppSettingSerializer, AuditLogSerializer, FiscalYearSerializer


@api_view(["GET"])
@permission_classes([permissions.AllowAny])
def health(request):
    with connection.cursor() as cur:
        cur.execute("SELECT 1")
    return Response({"status": "ok"})


@api_view(["GET"])
def context(request):
    """Today's date in AD/BS, current fiscal year and display preferences."""
    today = dt.date.today()
    fy = services.get_current_fiscal_year(today)
    settings_obj = AppSetting.load()
    return Response(
        {
            "today_ad": today.isoformat(),
            "today_bs": bsdate.format_bs(today),
            "fiscal_year": FiscalYearSerializer(fy).data,
            "company_name": settings_obj.company_name,
            "default_date_display": settings_obj.default_date_display,
        }
    )


class AppSettingView(generics.RetrieveUpdateAPIView):
    serializer_class = AppSettingSerializer

    def get_permissions(self):
        if self.request.method in permissions.SAFE_METHODS:
            return [permissions.IsAuthenticated()]
        return [IsAdminRole()]

    def get_object(self):
        return AppSetting.load()

    def perform_update(self, serializer):
        before = AppSettingSerializer(serializer.instance).data
        obj = serializer.save()
        changes = services.diff_instances(before, AppSettingSerializer(obj).data)
        services.log_audit(
            user=self.request.user,
            action="update",
            instance=obj,
            changes=changes,
            request=self.request,
        )


class AuditLogFilter(df.FilterSet):
    date_from = df.DateFilter(field_name="timestamp", lookup_expr="date__gte")
    date_to = df.DateFilter(field_name="timestamp", lookup_expr="date__lte")
    username = df.CharFilter(field_name="user__username", lookup_expr="iexact")

    class Meta:
        model = AuditLog
        fields = ["action", "model_label", "object_id"]


class AuditLogList(ExcelExportMixin, generics.ListAPIView):
    """Read-only trail of who did what (Admin only)."""

    permission_classes = [permissions.IsAuthenticated, IsAdminRole]
    serializer_class = AuditLogSerializer
    queryset = AuditLog.objects.select_related("user")
    filterset_class = AuditLogFilter
    search_fields = ["object_repr", "model_label", "user__username"]
    ordering_fields = ["timestamp", "id"]
    export_name = "audit-log"
    export_fields = [("When", "timestamp"), ("User", "user.username"), ("Action", "action"),
                     ("Record type", "model_label"), ("Record", "object_repr"), ("Changes", "changes"),
                     ("IP address", "ip_address")]  # fmt: skip


class FiscalYearList(generics.ListAPIView):
    serializer_class = FiscalYearSerializer
    queryset = FiscalYear.objects.all()
    pagination_class = None
