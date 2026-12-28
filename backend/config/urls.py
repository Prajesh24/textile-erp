from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.reports.views import CalendarView, DashboardView

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
    path("api/auth/", include("apps.accounts_users.urls")),
    path("api/core/", include("apps.core.urls")),
    path("api/masters/", include("apps.masters.urls")),
    path("api/inventory/", include("apps.inventory.urls")),
    path("api/production/", include("apps.production.urls")),
    path("api/accounting/", include("apps.accounting.urls")),
    path("api/purchases/", include("apps.purchases.urls")),
    path("api/sales/", include("apps.sales.urls")),
    path("api/dashboard/calendar/", CalendarView.as_view()),
    path("api/dashboard/", DashboardView.as_view()),
    path("api/reports/", include("apps.reports.urls")),
]
