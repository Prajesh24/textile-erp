from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class SoftDeleteModel(models.Model):
    """Master data is never hard-deleted; deactivate instead."""

    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        abstract = True


class AuditLog(models.Model):
    """Append-only record of who did what. Rows cannot be edited or deleted."""

    class Action(models.TextChoices):
        CREATE = "create", "Create"
        UPDATE = "update", "Update"
        CANCEL = "cancel", "Cancel"
        DELETE = "delete", "Delete"
        LOGIN = "login", "Login"
        LOGOUT = "logout", "Logout"

    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    action = models.CharField(max_length=10, choices=Action.choices)
    model_label = models.CharField(max_length=100, db_index=True)
    object_id = models.CharField(max_length=64, blank=True)
    object_repr = models.CharField(max_length=255, blank=True)
    changes = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-timestamp", "-id"]
        indexes = [models.Index(fields=["model_label", "object_id"])]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Audit log entries are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Audit log entries cannot be deleted.")

    def __str__(self) -> str:
        return f"{self.timestamp:%Y-%m-%d %H:%M} {self.action} {self.model_label}#{self.object_id}"


class FiscalYear(TimeStampedModel):
    label = models.CharField(max_length=10, unique=True, help_text="e.g. 2083/84")
    start_date = models.DateField()
    end_date = models.DateField()
    is_current = models.BooleanField(default=False)
    is_closed = models.BooleanField(default=False)

    class Meta:
        ordering = ["-start_date"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end_date__gt=models.F("start_date")), name="fy_end_after_start"
            ),
            models.UniqueConstraint(
                fields=["is_current"], condition=models.Q(is_current=True), name="fy_one_current"
            ),
        ]

    def clean(self):
        if self.start_date and self.end_date:
            overlap = FiscalYear.objects.filter(
                start_date__lte=self.end_date, end_date__gte=self.start_date
            ).exclude(pk=self.pk)
            if overlap.exists():
                raise ValidationError("Fiscal year overlaps an existing one.")

    def __str__(self) -> str:
        return self.label


class DocumentSequence(models.Model):
    """Per-prefix, per-fiscal-year counter. Use core.services.next_document_number()."""

    prefix = models.CharField(max_length=10)
    fiscal_year = models.ForeignKey(FiscalYear, on_delete=models.PROTECT, related_name="sequences")
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["prefix", "fiscal_year"], name="uniq_seq_prefix_fy")
        ]

    def __str__(self) -> str:
        return f"{self.prefix}-{self.fiscal_year.label}: {self.last_number}"


class AppSetting(models.Model):
    """Singleton (pk=1) holding company-wide configuration."""

    class CreditLimitRule(models.TextChoices):
        WARN = "warn", "Warn"
        BLOCK = "block", "Block"

    class DateDisplay(models.TextChoices):
        BS = "bs", "Bikram Sambat"
        AD = "ad", "Gregorian (AD)"

    company_name = models.CharField(max_length=200, default="My Textile Mill")
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    pan_number = models.CharField(max_length=20, blank=True)
    vat_registered = models.BooleanField(default=True)
    vat_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("13.00"))

    allow_negative_stock = models.BooleanField(default=False)
    credit_limit_rule = models.CharField(
        max_length=10, choices=CreditLimitRule.choices, default=CreditLimitRule.WARN
    )
    default_date_display = models.CharField(
        max_length=2, choices=DateDisplay.choices, default=DateDisplay.BS
    )
    document_prefixes = models.JSONField(
        default=dict,
        blank=True,
        help_text="Overrides for document prefixes, e.g. {'invoice': 'INV'}",
    )

    logo_data_url = models.TextField(
        blank=True, help_text="Company logo as a data: URL (PNG/JPEG, up to 300 KB)."
    )
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("The settings record cannot be deleted.")

    @classmethod
    def load(cls) -> AppSetting:
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self) -> str:
        return "Application settings"
