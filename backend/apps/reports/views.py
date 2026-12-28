from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts_users.permissions import HasModuleAccess, can_see_values
from apps.accounts_users.roles import Module, Role
from apps.core.exports import pdf_response, xlsx_response

from . import accounting, inventory, production, sales

# slug -> (builder, title, group, allowed roles or None for everyone with the reports module)
REGISTRY: dict = {}
for _mod in (inventory, production, sales, accounting):
    for _slug, _builder in _mod.REGISTRY.items():
        _title, _group, _roles = _mod.META[_slug]
        REGISTRY[_slug] = (_builder, _title, _group, _roles)

GROUP_ORDER = ["Inventory", "Production", "Sales", "Accounting", "VAT"]


def allowed(user, roles) -> bool:
    return roles is None or user.is_superuser or user.role == Role.ADMIN or user.role in roles


class ReportView(APIView):
    """GET /api/reports/<slug>/?<filters>[&export=xlsx|pdf]"""

    permission_classes = [IsAuthenticated, HasModuleAccess]
    module = Module.REPORTS

    def get(self, request, slug):
        entry = REGISTRY.get(slug)
        if entry is None:
            raise NotFound("Unknown report.")
        builder, _title, _group, roles = entry
        if not allowed(request.user, roles):
            raise PermissionDenied("Your role cannot view this report.")
        report = builder(request.query_params).visible(can_see_values(request.user))
        export = request.query_params.get("export")
        if export in ("xlsx", "pdf"):
            headers = [c.label for c in report.columns]
            rows = [[r.get(c.key) for c in report.columns] for r in report.rows]
            if report.totals:
                rows.append(
                    [
                        "TOTAL" if i == 0 else report.totals.get(c.key)
                        for i, c in enumerate(report.columns)
                    ]
                )
            if export == "xlsx":
                return xlsx_response(report.title, headers, rows, slug)
            return pdf_response(report.title, report.subtitle, headers, rows, slug)
        return Response(
            {
                "title": report.title,
                "subtitle": report.subtitle,
                "columns": [
                    {"key": c.key, "label": c.label, "kind": c.kind} for c in report.columns
                ],
                "rows": report.rows,
                "totals": report.totals,
            }
        )


class ReportIndexView(APIView):
    """Reports the signed-in user may open."""

    permission_classes = [IsAuthenticated, HasModuleAccess]
    module = Module.REPORTS

    def get(self, request):
        out = [
            {"slug": slug, "title": title, "group": group}
            for slug, (_b, title, group, roles) in REGISTRY.items()
            if allowed(request.user, roles)
        ]
        out.sort(key=lambda r: GROUP_ORDER.index(r["group"]))
        return Response(out)


class DashboardView(APIView):
    """Home-page widgets. Which sections appear depends on the user's role."""

    permission_classes = [IsAuthenticated, HasModuleAccess]
    module = Module.DASHBOARD

    def get(self, request):
        from .dashboard import build_dashboard

        return Response(build_dashboard(request.user))


class CalendarView(APIView):
    """Dated items for the dashboard calendar: payments due, shipment stages, deliveries."""

    permission_classes = [IsAuthenticated, HasModuleAccess]
    module = Module.DASHBOARD

    def get(self, request):
        import datetime as dt

        from django.core.exceptions import ValidationError

        from .calendar import calendar_events

        try:
            d_from = dt.date.fromisoformat(request.query_params["date_from"])
            d_to = dt.date.fromisoformat(request.query_params["date_to"])
        except (KeyError, ValueError) as exc:
            raise ValidationError("date_from and date_to (YYYY-MM-DD) are required.") from exc
        return Response(calendar_events(request.user, d_from, d_to))
