from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models

from .roles import Role, modules_for_role


class ERPUserManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra):
        extra.setdefault("role", Role.ADMIN)
        return super().create_superuser(username, email, password, **extra)


class User(AbstractUser):
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.SALES)
    phone = models.CharField(max_length=30, blank=True)

    objects = ERPUserManager()

    @property
    def modules(self) -> list[str]:
        return modules_for_role(Role.ADMIN if self.is_superuser else self.role)

    def has_module(self, module: str) -> bool:
        return module in self.modules

    def __str__(self) -> str:
        return f"{self.username} ({self.get_role_display()})"
