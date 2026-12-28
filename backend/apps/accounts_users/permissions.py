"""DRF permission classes.

Usage on a view:
    permission_classes = [IsAuthenticated, HasModuleAccess]
    module = Module.SALES
"""

from rest_framework.permissions import BasePermission

from .roles import Role

VALUE_ROLES = {Role.ADMIN, Role.ACCOUNTANT, Role.STORE}


def can_see_values(user) -> bool:
    """Cost and valuation figures are hidden from Sales and Production staff."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.role in VALUE_ROLES))


class IsAdminRole(BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and (u.is_superuser or u.role == Role.ADMIN))


class HasModuleAccess(BasePermission):
    """Allows access when the user's role grants the view's `module`."""

    def has_permission(self, request, view):
        module = getattr(view, "module", None)
        u = request.user
        if not (u and u.is_authenticated and module):
            return False
        return u.has_module(module)


class HasModuleWriteAccess(BasePermission):
    """Module access to read; writes (POST/PUT/PATCH/DELETE) also need the view's `write_roles`.

    Admin may always write. A view without `write_roles` lets everyone with the module write.
    """

    def has_permission(self, request, view):
        u = request.user
        module = getattr(view, "module", None)
        if not (u and u.is_authenticated and module and u.has_module(module)):
            return False
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return True
        roles = getattr(view, "write_roles", None)
        return roles is None or u.is_superuser or u.role == Role.ADMIN or u.role in roles


def role_required(*roles: str):
    """Build a permission class allowing only the given roles (admin always allowed)."""

    class _RoleRequired(BasePermission):
        def has_permission(self, request, view):
            u = request.user
            return bool(
                u and u.is_authenticated and (u.is_superuser or u.role in (*roles, Role.ADMIN))
            )

    _RoleRequired.__name__ = "RoleRequired_" + "_".join(roles)
    return _RoleRequired
