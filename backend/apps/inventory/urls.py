from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views as v

router = DefaultRouter()
router.register("rolls", v.RollViewSet)
router.register("movements", v.MovementViewSet)
router.register("balances", v.BalanceViewSet)
router.register("adjustments", v.AdjustmentViewSet)
router.register("transfers", v.TransferViewSet)

urlpatterns = [
    path("opening-stock/", v.OpeningStockView.as_view()),
    path("fabric-stock/", v.FabricStockView.as_view()),
    path("fabric-stock/<int:variant_id>/add/", v.FabricQuantityView.as_view(mode="add")),
    path("fabric-stock/<int:variant_id>/subtract/", v.FabricQuantityView.as_view(mode="subtract")),
    path("fabric-stock/<int:variant_id>/", v.FabricDeleteView.as_view()),
    path("yarn-stock/", v.YarnStockView.as_view()),
    path("yarn-stock/<int:material_id>/", v.YarnDeleteView.as_view()),
    path("yarn-stock/<int:material_id>/add/", v.YarnQuantityView.as_view(mode="add")),
    path("yarn-stock/<int:material_id>/subtract/", v.YarnQuantityView.as_view(mode="subtract")),
    *router.urls,
]
