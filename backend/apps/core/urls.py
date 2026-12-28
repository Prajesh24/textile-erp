from django.urls import path

from . import views

urlpatterns = [
    path("health/", views.health),
    path("context/", views.context),
    path("settings/", views.AppSettingView.as_view()),
    path("fiscal-years/", views.FiscalYearList.as_view()),
    path("audit-logs/", views.AuditLogList.as_view()),
]
