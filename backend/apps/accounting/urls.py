from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views as v

router = DefaultRouter()
router.register("accounts", v.AccountViewSet, basename="account")
router.register("journals", v.JournalViewSet, basename="journal")

urlpatterns = [
    path("vouchers/expense/", v.ExpenseVoucherView.as_view()),
    path("vouchers/contra/", v.ContraVoucherView.as_view()),
    path("period-lock/", v.PeriodLockView.as_view()),
    path("party-openings/", v.PartyOpeningView.as_view()),
    path("fiscal-years/<int:pk>/<str:op>/", v.FiscalYearCloseView.as_view()),
    *router.urls,
]
