import datetime as dt

import django_filters as df
from django.core.exceptions import ValidationError
from django.db.models import Sum
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts_users.permissions import HasModuleAccess, IsAdminRole
from apps.accounts_users.roles import Module, Role
from apps.core import services as core
from apps.core.api import ExcelExportMixin
from apps.core.models import FiscalYear
from apps.masters.views import MasterViewSet

from . import serializers as s
from . import services
from .models import Account, JournalEntry, PeriodLock


class AccountViewSet(MasterViewSet):
    module = Module.ACCOUNTING
    write_roles = (Role.ACCOUNTANT,)
    queryset = Account.objects.select_related("parent")
    serializer_class = s.AccountSerializer
    filterset_fields = ["is_active", "type", "is_group", "is_cash_bank", "parent"]
    search_fields = ["code", "name"]
    export_name = "chart-of-accounts"
    export_fields = [("Code", "code"), ("Name", "name"), ("Type", "type"), ("Parent", "parent.code"),
                     ("Group", "is_group"), ("Active", "is_active")]  # fmt: skip

    def perform_destroy(self, instance):
        if instance.system_key:
            raise ValidationError("System accounts used by auto-posting cannot be deactivated.")
        if instance.is_group and instance.children.filter(is_active=True).exists():
            raise ValidationError("Deactivate the child accounts first.")
        super().perform_destroy(instance)


def journal_queryset():
    return JournalEntry.objects.annotate(total=Sum("lines__debit")).select_related("reversed_by")


class JournalFilter(df.FilterSet):
    date_from = df.DateFilter(field_name="date", lookup_expr="gte")
    date_to = df.DateFilter(field_name="date", lookup_expr="lte")
    account = df.NumberFilter(field_name="lines__account", distinct=True)

    class Meta:
        model = JournalEntry
        fields = ["voucher_type", "is_reversal", "ref_type"]


class JournalViewSet(
    ExcelExportMixin,
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    """Posted vouchers are immutable. Manual journals can be created; fixes are reversals."""

    permission_classes = [IsAuthenticated, HasModuleAccess]
    module = Module.ACCOUNTING
    queryset = journal_queryset().order_by("-date", "-id")
    filterset_class = JournalFilter
    search_fields = ["number", "narration", "ref_no"]
    ordering_fields = ["date", "number", "id", "total"]
    export_name = "journal-vouchers"
    export_fields = [("Number", "number"), ("Date", "date"), ("Type", "voucher_type"),
                     ("Narration", "narration"), ("Reference", "ref_no"), ("Amount", "total")]  # fmt: skip

    def get_serializer_class(self):
        if self.action == "retrieve":
            return s.JournalDetailSerializer
        if self.action == "create":
            return s.ManualJournalSerializer
        return s.JournalListSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        return qs.prefetch_related("lines__account") if self.action == "retrieve" else qs

    def create(self, request, *args, **kwargs):
        ser = s.ManualJournalSerializer(data=request.data, context={"request": request})
        ser.is_valid(raise_exception=True)
        entry = ser.save()
        core.log_audit(user=request.user, action="create", instance=entry, request=request)
        return Response(
            s.JournalDetailSerializer(journal_queryset().get(pk=entry.pk)).data,
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["post"])
    def reverse(self, request, pk=None):
        entry = self.get_object()
        rev = services.reverse_journal(
            entry, user=request.user, narration=request.data.get("narration", "")
        )
        core.log_audit(user=request.user, action="cancel", instance=entry,
                       changes={"reversed_by": ["", rev.number]}, request=request)  # fmt: skip
        return Response(s.JournalDetailSerializer(journal_queryset().get(pk=rev.pk)).data)


class _VoucherView(APIView):
    permission_classes = [IsAuthenticated, HasModuleAccess]
    module = Module.ACCOUNTING


class ExpenseVoucherView(_VoucherView):
    def post(self, request):
        ser = s.ExpenseSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        entry = services.post_expense(
            date=d["date"], paid_from=d.get("paid_from"), supplier=d.get("supplier"),
            narration=d["narration"], items=[dict(i) for i in d["items"]], user=request.user,
        )  # fmt: skip
        core.log_audit(user=request.user, action="create", instance=entry, request=request)
        return Response(
            s.JournalDetailSerializer(journal_queryset().get(pk=entry.pk)).data, status=201
        )


class ContraVoucherView(_VoucherView):
    def post(self, request):
        ser = s.ContraSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        entry = services.post_contra(
            date=d["date"], from_account=d["from_account"], to_account=d["to_account"],
            amount=d["amount"], narration=d["narration"], user=request.user,
        )  # fmt: skip
        core.log_audit(user=request.user, action="create", instance=entry, request=request)
        return Response(
            s.JournalDetailSerializer(journal_queryset().get(pk=entry.pk)).data, status=201
        )


class PartyOpeningView(_VoucherView):
    """Post master opening balances of customers and suppliers into the books."""

    def post(self, request):
        ser = s.PartyOpeningSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        result = services.post_party_opening_balances(
            date=ser.validated_data["date"], user=request.user
        )
        core.log_audit(user=request.user, action="create", model_label="accounting.PartyOpening",
                       changes=result, request=request)  # fmt: skip
        return Response(result, status=201)


class PeriodLockView(APIView):
    """GET: any accounting user. PUT {locked_until}: Admin only."""

    def get_permissions(self):
        if self.request.method == "PUT":
            return [IsAuthenticated(), IsAdminRole()]
        return [IsAuthenticated(), HasModuleAccess()]

    module = Module.ACCOUNTING

    def get(self, request):
        return Response(s.PeriodLockSerializer(PeriodLock.load()).data)

    def put(self, request):
        ser = s.PeriodLockSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        before = PeriodLock.load().locked_until
        lock = services.set_period_lock(
            locked_until=ser.validated_data.get("locked_until"), user=request.user
        )
        core.log_audit(user=request.user, action="update", instance=lock,
                       changes={"locked_until": [str(before), str(lock.locked_until)]}, request=request)  # fmt: skip
        return Response(s.PeriodLockSerializer(lock).data)


class FiscalYearCloseView(APIView):
    """POST /fiscal-years/<id>/close|reopen/ (Admin only)."""

    permission_classes = [IsAuthenticated, IsAdminRole]

    def post(self, request, pk, op):
        fy = FiscalYear.objects.get(pk=pk)
        if op == "close" and fy.end_date > dt.date.today():
            raise ValidationError("A fiscal year can only be closed after it has ended.")
        fy.is_closed = op == "close"
        fy.save(update_fields=["is_closed", "updated_at"])
        core.log_audit(user=request.user, action="update", instance=fy,
                       changes={"is_closed": [str(not fy.is_closed), str(fy.is_closed)]}, request=request)  # fmt: skip
        return Response({"id": fy.pk, "label": fy.label, "is_closed": fy.is_closed})
