"""Shared DRF building blocks: pagination, audit logging, Excel export, error mapping."""

from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import models
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.views import exception_handler as drf_exception_handler

from . import services
from .exports import xlsx_response


class StandardPagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 1000


def exception_handler(exc, context):
    """Services raise Django ValidationError; surface them as HTTP 400."""
    if isinstance(exc, DjangoValidationError):
        if hasattr(exc, "error_dict"):
            exc = DRFValidationError(detail=exc.message_dict)
        else:
            exc = DRFValidationError(detail={"detail": " ".join(exc.messages)})
    return drf_exception_handler(exc, context)


def _snapshot(instance: models.Model) -> dict[str, str]:
    skip = {"created_at", "updated_at"}
    return {
        f.name: str(getattr(instance, f.attname))
        for f in instance._meta.concrete_fields
        if f.name not in skip
    }


class AuditedMixin:
    """Logs create/update/delete (soft delete) to the audit log."""

    def perform_create(self, serializer):
        obj = serializer.save()
        services.log_audit(
            user=self.request.user, action="create", instance=obj, request=self.request
        )

    def perform_update(self, serializer):
        before = _snapshot(serializer.instance)
        obj = serializer.save()
        obj.refresh_from_db()
        services.log_audit(
            user=self.request.user,
            action="update",
            instance=obj,
            changes=services.diff_instances(before, _snapshot(obj)),
            request=self.request,
        )

    def perform_destroy(self, instance):
        """Master data is never hard-deleted: deactivate instead."""
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])
        services.log_audit(
            user=self.request.user,
            action="delete",
            instance=instance,
            changes={"is_active": ["True", "False"]},
            request=self.request,
        )


def _resolve(obj, path: str):
    for part in path.split("."):
        if obj is None:
            return None
        obj = getattr(obj, part)
        if callable(obj):
            obj = obj()
    return obj


class ExcelExportMixin:
    """`GET ?export=xlsx` returns every filtered row as a spreadsheet.

    Set `export_fields = [("Header", "attr.path"), ...]` and `export_name`.
    """

    export_fields: list[tuple[str, str]] = []
    export_name = "export"

    def get_export_fields(self) -> list[tuple[str, str]]:
        return self.export_fields

    def list(self, request, *args, **kwargs):
        fields = self.get_export_fields()
        if request.query_params.get("export") == "xlsx" and fields:
            qs = self.filter_queryset(self.get_queryset())
            rows = [[_resolve(o, attr) for _, attr in fields] for o in qs]
            return xlsx_response(self.export_name, [h for h, _ in fields], rows, self.export_name)
        return super().list(request, *args, **kwargs)
