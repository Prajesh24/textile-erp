from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views as v

router = DefaultRouter()
router.register("quotations", v.QuotationViewSet, basename="quotation")
router.register("orders", v.SalesOrderViewSet, basename="salesorder")
router.register("deliveries", v.DeliveryViewSet, basename="delivery")
router.register("invoices", v.SalesInvoiceViewSet, basename="salesinvoice")
router.register("receipts", v.CustomerReceiptViewSet, basename="customerreceipt")
router.register("returns", v.SalesReturnViewSet, basename="salesreturn")

urlpatterns = [
    path("available-rolls/", v.AvailableRollsView.as_view()),
    path("customers/<int:pk>/summary/", v.CustomerSummaryView.as_view()),
    *router.urls,
]
