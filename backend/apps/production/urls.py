from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views as v

router = DefaultRouter()
router.register("entries", v.ProductionEntryViewSet, basename="productionentry")
router.register("maintenance", v.MaintenanceViewSet, basename="loommaintenance")

urlpatterns = [
    path("loom-board/", v.LoomBoardView.as_view()),
    path("monthly/", v.MonthlyProductionView.as_view()),
    *router.urls,
]
