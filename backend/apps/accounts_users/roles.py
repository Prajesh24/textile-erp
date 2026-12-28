"""Roles and the module-access matrix.

Single source of truth: the frontend reads it via /api/auth/me/.
"""

from django.db import models


class Role(models.TextChoices):
    ADMIN = "admin", "Admin / Owner"
    ACCOUNTANT = "accountant", "Accountant"
    SALES = "sales", "Sales"
    STORE = "store", "Store keeper"
    PRODUCTION = "production", "Production supervisor"


class Module:
    DASHBOARD = "dashboard"
    MASTERS = "masters"
    INVENTORY = "inventory"
    PRODUCTION = "production"
    PURCHASES = "purchases"
    SALES = "sales"
    ACCOUNTING = "accounting"
    REPORTS = "reports"
    SETTINGS = "settings"
    USERS = "users"
    AUDIT = "audit"


ALL_MODULES = [
    Module.DASHBOARD,
    Module.MASTERS,
    Module.INVENTORY,
    Module.PRODUCTION,
    Module.PURCHASES,
    Module.SALES,
    Module.ACCOUNTING,
    Module.REPORTS,
    Module.SETTINGS,
    Module.USERS,
    Module.AUDIT,
]

ROLE_MODULES: dict[str, list[str]] = {
    Role.ADMIN: ALL_MODULES,
    Role.ACCOUNTANT: [
        Module.DASHBOARD,
        Module.MASTERS,
        Module.PURCHASES,
        Module.SALES,
        Module.ACCOUNTING,
        Module.REPORTS,
    ],
    Role.SALES: [Module.DASHBOARD, Module.MASTERS, Module.SALES, Module.REPORTS],
    Role.STORE: [
        Module.DASHBOARD,
        Module.MASTERS,
        Module.INVENTORY,
        Module.PURCHASES,
        Module.REPORTS,
    ],
    Role.PRODUCTION: [Module.DASHBOARD, Module.MASTERS, Module.PRODUCTION, Module.REPORTS],
}


def modules_for_role(role: str) -> list[str]:
    return list(ROLE_MODULES.get(role, []))
