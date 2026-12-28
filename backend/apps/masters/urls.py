from rest_framework.routers import DefaultRouter

from . import views as v

router = DefaultRouter()
router.register("units", v.UnitViewSet)
router.register("warehouses", v.WarehouseViewSet)
router.register("looms", v.LoomViewSet)
router.register("qualities", v.FabricQualityViewSet)
router.register("colors", v.ColorViewSet)
router.register("variants", v.FabricVariantViewSet)
router.register("raw-materials", v.RawMaterialViewSet)
router.register("customers", v.CustomerViewSet)
router.register("suppliers", v.SupplierViewSet)
router.register("employees", v.EmployeeViewSet)

urlpatterns = router.urls
