from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views as v

router = DefaultRouter()
router.register("orders", v.PurchaseOrderViewSet, basename="purchaseorder")
router.register("receipts", v.GoodsReceiptViewSet, basename="goodsreceipt")
router.register("invoices", v.PurchaseInvoiceViewSet, basename="purchaseinvoice")
router.register("payments", v.SupplierPaymentViewSet, basename="supplierpayment")

urlpatterns = [path("suppliers/<int:pk>/summary/", v.SupplierSummaryView.as_view()), *router.urls]
