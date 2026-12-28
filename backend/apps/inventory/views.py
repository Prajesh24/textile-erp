import datetime as dt

import django_filters as df
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts_users.permissions import HasModuleAccess, IsAdminRole
from apps.accounts_users.roles import Module
from apps.core import services as core
from apps.core.api import ExcelExportMixin

from . import serializers as s
from . import services
from .models import (
    FabricRoll,
    StockAdjustment,
    StockBalance,
    StockMovement,
    StockTransfer,
)


class InventoryMixin:
    permission_classes = [IsAuthenticated, HasModuleAccess]
    module = Module.INVENTORY


class RollFilter(df.FilterSet):
    quality = df.NumberFilter(field_name="variant__quality")
    color = df.NumberFilter(field_name="variant__color")
    reed_pick = df.CharFilter(field_name="variant__quality__reed_pick", lookup_expr="iexact")

    class Meta:
        model = FabricRoll
        fields = [
            "variant",
            "quality",
            "color",
            "reed_pick",
            "loom",
            "grade",
            "status",
            "warehouse",
        ]


class RollViewSet(InventoryMixin, ExcelExportMixin, viewsets.ReadOnlyModelViewSet):
    queryset = FabricRoll.objects.select_related(
        "variant__quality", "variant__color", "loom", "warehouse"
    )
    serializer_class = s.FabricRollSerializer
    filterset_class = RollFilter
    search_fields = ["roll_no", "variant__sku"]
    ordering_fields = ["roll_no", "produced_date", "length_m", "grade"]
    export_name = "rolls"
    export_fields = [
        ("Roll no", "roll_no"), ("SKU", "variant.sku"), ("Quality", "variant.quality.name"),
        ("Color", "variant.color.name"), ("Loom", "loom.code"), ("Length (m)", "length_m"),
        ("Weight (kg)", "weight_kg"), ("Grade", "grade"), ("Warehouse", "warehouse.code"),
        ("Status", "status"), ("Produced", "produced_date"),
    ]  # fmt: skip


class MovementFilter(df.FilterSet):
    date_from = df.DateFilter(field_name="date", lookup_expr="gte")
    date_to = df.DateFilter(field_name="date", lookup_expr="lte")

    class Meta:
        model = StockMovement
        fields = ["raw_material", "variant", "warehouse", "movement_type", "ref_type", "roll"]


class MovementViewSet(InventoryMixin, ExcelExportMixin, viewsets.ReadOnlyModelViewSet):
    queryset = StockMovement.objects.select_related(
        "raw_material", "variant", "warehouse", "unit", "roll"
    )
    serializer_class = s.StockMovementSerializer
    filterset_class = MovementFilter
    search_fields = ["ref_no", "roll__roll_no"]
    ordering_fields = ["date", "id", "movement_type"]
    ordering = ["-date", "-id"]
    export_name = "stock-movements"
    export_fields = [
        ("Date", "date"), ("Type", "movement_type"), ("Raw material", "raw_material.name"),
        ("Fabric", "variant.sku"), ("Roll", "roll.roll_no"), ("Warehouse", "warehouse.code"),
        ("Qty in", "qty_in"), ("Qty out", "qty_out"), ("Rate", "rate"), ("Value", "value"),
        ("Reference", "ref_no"),
    ]  # fmt: skip


class BalanceViewSet(InventoryMixin, ExcelExportMixin, viewsets.ReadOnlyModelViewSet):
    queryset = StockBalance.objects.select_related("raw_material", "variant", "warehouse")
    serializer_class = s.StockBalanceSerializer
    filterset_fields = ["raw_material", "variant", "warehouse"]
    search_fields = ["raw_material__name", "raw_material__code", "variant__sku"]
    export_name = "stock-balances"
    export_fields = [
        ("Raw material", "raw_material.name"), ("Fabric", "variant.sku"),
        ("Warehouse", "warehouse.code"), ("Qty", "qty"), ("Value", "value"),
    ]  # fmt: skip


class OpeningStockView(InventoryMixin, APIView):
    def post(self, request):
        ser = s.OpeningStockSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        result = services.post_opening_stock(
            date=d["date"],
            materials=[dict(m) for m in d.get("materials", [])],
            rolls=[dict(r) for r in d.get("rolls", [])],
            user=request.user,
        )
        core.log_audit(
            user=request.user, action="create", model_label="inventory.OpeningStock",
            changes=result, request=request,
        )  # fmt: skip
        return Response(result, status=status.HTTP_201_CREATED)


class DocFilter(df.FilterSet):
    date_from = df.DateFilter(field_name="date", lookup_expr="gte")
    date_to = df.DateFilter(field_name="date", lookup_expr="lte")


def _doc_filter(model, extra):
    meta = type("Meta", (), {"model": model, "fields": extra})
    return type(f"{model.__name__}Filter", (DocFilter,), {"Meta": meta})


class _DocumentViewSet(
    InventoryMixin,
    ExcelExportMixin,
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Create / read / edit-while-draft, plus state-change actions. No DELETE: cancel instead."""

    search_fields = ["number", "notes"]
    ordering_fields = ["date", "number", "id"]

    def _audit(self, obj, act, changes=None):
        core.log_audit(
            user=self.request.user, action=act, instance=obj, changes=changes, request=self.request
        )

    def perform_create(self, serializer):
        self._audit(serializer.save(), "create")

    def perform_update(self, serializer):
        self._audit(serializer.save(), "update")

    def _respond(self, obj):
        return Response(self.get_serializer(obj).data)


class AdjustmentViewSet(_DocumentViewSet):
    queryset = StockAdjustment.objects.select_related("warehouse", "approved_by").prefetch_related(
        "lines__raw_material", "lines__roll"
    )
    serializer_class = s.AdjustmentSerializer
    filterset_class = _doc_filter(StockAdjustment, ["status", "kind", "warehouse"])
    export_name = "stock-adjustments"
    export_fields = [
        ("Number", "number"), ("Date", "date"), ("Kind", "kind"), ("Warehouse", "warehouse.code"),
        ("Reason", "reason"), ("Status", "status"),
    ]  # fmt: skip

    @action(detail=True, methods=["post"], permission_classes=[IsAuthenticated, IsAdminRole])
    def approve(self, request, pk=None):
        obj = services.approve_adjustment(self.get_object(), user=request.user)
        self._audit(obj, "update", {"status": ["pending", "approved"]})
        return self._respond(obj)

    @action(detail=True, methods=["post"], permission_classes=[IsAuthenticated, IsAdminRole])
    def reject(self, request, pk=None):
        obj = services.reject_adjustment(
            self.get_object(), user=request.user, reason=request.data.get("reason", "")
        )
        self._audit(obj, "update", {"status": ["pending", "rejected"]})
        return self._respond(obj)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        adj = self.get_object()
        if adj.status == StockAdjustment.Status.APPROVED and not (
            request.user.is_superuser or request.user.role == "admin"
        ):
            return Response(
                {"detail": "Only an Admin can cancel an approved adjustment."},
                status=status.HTTP_403_FORBIDDEN,
            )
        old = adj.status
        obj = services.cancel_adjustment(adj, user=request.user)
        self._audit(obj, "cancel", {"status": [old, "cancelled"]})
        return self._respond(obj)


class TransferViewSet(_DocumentViewSet):
    queryset = StockTransfer.objects.select_related(
        "from_warehouse", "to_warehouse"
    ).prefetch_related("lines__raw_material", "lines__roll")
    serializer_class = s.TransferSerializer
    filterset_class = _doc_filter(StockTransfer, ["status", "from_warehouse", "to_warehouse"])
    export_name = "stock-transfers"
    export_fields = [
        ("Number", "number"), ("Date", "date"), ("From", "from_warehouse.code"),
        ("To", "to_warehouse.code"), ("Status", "status"),
    ]  # fmt: skip

    @action(detail=True, methods=["post"])
    def post(self, request, pk=None):
        obj = services.post_transfer(self.get_object(), user=request.user)
        self._audit(obj, "update", {"status": ["draft", "posted"]})
        return self._respond(obj)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        tr = self.get_object()
        old = tr.status
        obj = services.cancel_transfer(tr, user=request.user)
        self._audit(obj, "cancel", {"status": [old, "cancelled"]})
        return self._respond(obj)


class FabricStockView(InventoryMixin, APIView):
    """One entry per fabric (quality x color) with its stock; also add / subtract meters."""

    def post(self, request):
        """Create a fabric (quality x color); an earlier deleted one is brought back."""
        from apps.masters.models import Color, FabricQuality, FabricVariant

        try:
            quality = FabricQuality.objects.get(pk=request.data.get("quality"), is_active=True)
            color = Color.objects.get(pk=request.data.get("color"), is_active=True)
        except (FabricQuality.DoesNotExist, Color.DoesNotExist, ValueError, TypeError):
            return Response({"detail": "Choose a fabric type and a color."}, status=400)
        v, created = FabricVariant.objects.get_or_create(quality=quality, color=color)
        if not created:
            if v.is_active:
                return Response({"detail": "That fabric already exists."}, status=400)
            v.is_active = True
            v.save(update_fields=["is_active", "updated_at"])
        core.log_audit(user=request.user, action="create", instance=v, request=request)
        return Response({"id": v.pk}, status=status.HTTP_201_CREATED)

    def get(self, request):
        from collections import defaultdict

        from django.db.models import Count, Sum

        from apps.masters.models import FabricVariant

        rolls = (
            FabricRoll.objects.filter(status=FabricRoll.Status.IN_STOCK)
            .values("variant", "loom__code")
            .annotate(n=Count("id"), m=Sum("length_m"))
            .order_by("loom__code")
        )
        stock: dict[int, dict] = defaultdict(lambda: {"rolls": 0, "meters": 0, "looms": []})
        for r in rolls:
            e = stock[r["variant"]]
            e["rolls"] += r["n"]
            e["meters"] += r["m"]
            e["looms"].append({"loom": r["loom__code"] or "—", "meters": r["m"]})
        out = []
        qs = FabricVariant.objects.filter(is_active=True).select_related("quality", "color")
        for v in qs.order_by("quality__name", "color__name"):
            e = stock.get(v.pk, {"rolls": 0, "meters": 0, "looms": []})
            out.append(
                {
                    "id": v.pk,
                    "quality": v.quality.name,
                    "color": v.color.name,
                    "reed_pick": v.quality.reed_pick,
                    "recipe": [
                        {"yarn": m.name, "bags_per_100m": str(b)}
                        for m, b in services.fabric_recipe(v)
                    ],
                    **e,
                }  # fmt: skip
            )
        return Response(out)


class FabricQuantityView(InventoryMixin, APIView):
    mode = "add"

    def post(self, request, variant_id):
        from django.shortcuts import get_object_or_404

        from apps.masters.models import FabricVariant

        variant = get_object_or_404(FabricVariant, pk=variant_id, is_active=True)
        if self.mode == "add":
            ser = s.FabricAddSerializer(data=request.data)
            ser.is_valid(raise_exception=True)
            d = ser.validated_data
            rolls = services.add_fabric_rolls(
                variant=variant, lengths=d["rolls"], date=d.get("date") or dt.date.today(),
                loom=d.get("loom"), use_yarn=d.get("use_yarn", True), user=request.user,
            )  # fmt: skip
            added = sum(r.length_m for r in rolls)
            result = {"rolls": len(rolls), "added_m": added, "yarn_used": [
                {"yarn": m.name, "bags": str(n)}
                for m, n in (services.yarn_needed(variant, added) if d.get("use_yarn", True) else [])
                if n > 0
            ]}  # fmt: skip
        else:
            ser = s.FabricSubtractSerializer(data=request.data)
            ser.is_valid(raise_exception=True)
            d = ser.validated_data
            result = services.subtract_fabric_rolls(
                variant=variant, items=[(x["roll"], x["meters"]) for x in d["rolls"]],
                date=d.get("date") or dt.date.today(), note=d.get("note", ""), user=request.user,
            )  # fmt: skip
        core.log_audit(
            user=request.user, action="update", model_label="inventory.FabricStock",
            changes={"variant": str(variant), self.mode: str(result)}, request=request,
        )  # fmt: skip
        return Response(result, status=status.HTTP_201_CREATED)


class YarnStockView(InventoryMixin, APIView):
    """One entry per yarn (quality, count, color, company) with bags in stock."""

    def get(self, request):
        from django.db.models import Sum

        from apps.masters.models import RawMaterial

        sums = {
            r["raw_material"]: r
            for r in StockBalance.objects.filter(raw_material__type="yarn")
            .values("raw_material")
            .annotate(q=Sum("qty"), v=Sum("value"))
        }
        qty = {k: r["q"] for k, r in sums.items()}
        mats = RawMaterial.objects.filter(is_active=True, type="yarn")
        mats = mats.select_related("color", "unit").order_by("name", "color__name", "company")
        return Response(
            [
                {
                    "id": m.pk,
                    "name": m.name,
                    "count": m.count_denier,
                    "color": m.color.name if m.color else "",
                    "company": m.company,
                    "unit": m.unit.code,
                    "qty": qty.get(m.pk) or 0,
                    # real cost per bag: yarn + the transport and border tax it came with
                    "avg_cost": round(sums[m.pk]["v"] / sums[m.pk]["q"], 2)
                    if m.pk in sums and sums[m.pk]["q"] and sums[m.pk]["q"] > 0
                    else None,
                }  # fmt: skip
                for m in mats
            ]
        )


class YarnQuantityView(InventoryMixin, APIView):
    mode = "add"

    def post(self, request, material_id):
        from django.shortcuts import get_object_or_404

        from apps.masters.models import RawMaterial

        material = get_object_or_404(RawMaterial, pk=material_id, is_active=True, type="yarn")
        ser = s.YarnQuantitySerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        date = d.get("date") or dt.date.today()
        if self.mode == "add":
            mv = services.add_yarn_quantity(
                material=material, qty=d["qty"], date=date, rate=d.get("rate"), user=request.user
            )
        else:
            mv = services.subtract_yarn_quantity(
                material=material, qty=d["qty"], date=date, note=d.get("note", ""),
                user=request.user,
            )  # fmt: skip
        core.log_audit(
            user=request.user, action="update", model_label="inventory.YarnStock",
            changes={"yarn": str(material), self.mode: str(d["qty"])}, request=request,
        )  # fmt: skip
        return Response({"ref_no": mv.ref_no, "qty": d["qty"]}, status=status.HTTP_201_CREATED)


class FabricDeleteView(InventoryMixin, APIView):
    """Remove a fabric card. Only possible once no meters of it are left in stock."""

    def delete(self, request, variant_id):
        from django.shortcuts import get_object_or_404

        from apps.masters.models import FabricVariant

        v = get_object_or_404(FabricVariant, pk=variant_id, is_active=True)
        if FabricRoll.objects.filter(
            variant=v, status__in=[FabricRoll.Status.IN_STOCK, FabricRoll.Status.RESERVED]
        ).exists():
            return Response(
                {"detail": "This fabric still has stock. Subtract all of it before deleting."},
                status=400,
            )
        v.is_active = False
        v.save(update_fields=["is_active", "updated_at"])
        core.log_audit(user=request.user, action="delete", instance=v, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class YarnDeleteView(InventoryMixin, APIView):
    """Remove a yarn card. Only possible once no stock of it is left."""

    def delete(self, request, material_id):
        from django.db.models import Sum
        from django.shortcuts import get_object_or_404

        from apps.masters.models import RawMaterial

        m = get_object_or_404(RawMaterial, pk=material_id, is_active=True, type="yarn")
        left = StockBalance.objects.filter(raw_material=m).aggregate(q=Sum("qty"))["q"] or 0
        if left != 0:
            return Response(
                {"detail": "This yarn still has stock. Subtract all of it before deleting."},
                status=400,
            )
        m.is_active = False
        m.save(update_fields=["is_active", "updated_at"])
        core.log_audit(user=request.user, action="delete", instance=m, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)
