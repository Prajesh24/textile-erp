"""Base viewset for numbered documents (orders, invoices, receipts, ...)."""

import django_filters as df
from rest_framework import mixins, viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts_users.permissions import HasModuleWriteAccess

from . import services
from .api import ExcelExportMixin


def doc_filterset(model, fields: list[str], date_field: str = "date"):
    """FilterSet with `date_from` / `date_to` plus exact filters on `fields`."""
    meta = type("Meta", (), {"model": model, "fields": fields})
    return type(
        f"{model.__name__}Filter",
        (df.FilterSet,),
        {
            "Meta": meta,
            "date_from": df.DateFilter(field_name=date_field, lookup_expr="gte"),
            "date_to": df.DateFilter(field_name=date_field, lookup_expr="lte"),
        },
    )


class DocumentViewSet(
    ExcelExportMixin,
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Create / read / edit-while-draft; state changes are `@action`s using `transition`.

    There is no DELETE: posted documents are cancelled (reversed), never removed.
    """

    permission_classes = [IsAuthenticated, HasModuleWriteAccess]
    search_fields = ["number", "notes"]
    ordering_fields = ["date", "number", "id"]

    def audit(self, obj, act, changes=None):
        services.log_audit(
            user=self.request.user, action=act, instance=obj, changes=changes, request=self.request
        )

    def perform_create(self, serializer):
        self.audit(serializer.save(), "create")

    def perform_update(self, serializer):
        self.audit(serializer.save(), "update")

    def transition(self, fn, *, act="update", **kwargs):
        obj = self.get_object()
        old = obj.status
        obj = fn(obj, user=self.request.user, **kwargs)
        self.audit(obj, act, {"status": [old, obj.status]})
        return Response(self.get_serializer(self.get_queryset().get(pk=obj.pk)).data)
