from __future__ import annotations

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.core.models import SoftDeleteModel, TimeStampedModel

ZERO = Decimal("0")


class Account(TimeStampedModel, SoftDeleteModel):
    class Type(models.TextChoices):
        ASSET = "asset", "Asset"
        LIABILITY = "liability", "Liability"
        EQUITY = "equity", "Equity"
        INCOME = "income", "Income"
        EXPENSE = "expense", "Expense"

    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=100)
    type = models.CharField(max_length=10, choices=Type.choices)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="children"
    )
    is_group = models.BooleanField(default=False, help_text="Groups hold accounts; no postings.")
    is_cash_bank = models.BooleanField(
        default=False, help_text="Selectable as a cash/bank account."
    )
    system_key = models.CharField(
        max_length=30, blank=True, help_text="Used by auto-posting (e.g. CASH, AR, SALES)."
    )

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(
                fields=["system_key"], condition=~Q(system_key=""), name="uniq_account_system_key"
            )
        ]

    @property
    def debit_normal(self) -> bool:
        return self.type in (self.Type.ASSET, self.Type.EXPENSE)

    def __str__(self) -> str:
        return f"{self.code} {self.name}"


class VoucherType(models.TextChoices):
    JOURNAL = "JOURNAL", "Journal"
    SALES = "SALES", "Sales invoice"
    CREDIT_NOTE = "CREDIT_NOTE", "Credit note"
    PURCHASE = "PURCHASE", "Purchase invoice"
    RECEIPT = "RECEIPT", "Receipt"
    PAYMENT = "PAYMENT", "Payment"
    CONTRA = "CONTRA", "Contra"
    EXPENSE = "EXPENSE", "Expense"
    STOCK = "STOCK", "Stock"
    OPENING = "OPENING", "Opening balance"


class ImmutableQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ValidationError("Journal entries are immutable.")

    def delete(self):
        raise ValidationError("Journal entries are immutable.")

    def bulk_update(self, *args, **kwargs):
        raise ValidationError("Journal entries are immutable.")


class JournalEntry(models.Model):
    """A posted voucher. Never edited or deleted: corrections are reversing entries."""

    number = models.CharField(max_length=40, unique=True)
    date = models.DateField(db_index=True)
    voucher_type = models.CharField(max_length=12, choices=VoucherType.choices)
    narration = models.CharField(max_length=500, blank=True)
    ref_type = models.CharField(max_length=30, blank=True)
    ref_id = models.BigIntegerField(null=True, blank=True)
    ref_no = models.CharField(max_length=60, blank=True)
    is_reversal = models.BooleanField(default=False)
    reverses = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversed_by"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ImmutableQuerySet.as_manager()

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name_plural = "journal entries"
        indexes = [
            models.Index(fields=["ref_type", "ref_id"]),
            models.Index(fields=["voucher_type", "date"]),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Journal entries are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Journal entries are immutable.")

    def __str__(self) -> str:
        return self.number


class JournalLine(models.Model):
    entry = models.ForeignKey(JournalEntry, on_delete=models.PROTECT, related_name="lines")
    date = models.DateField(db_index=True, help_text="Copy of the entry date, for fast ledgers.")
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="lines")
    debit = models.DecimalField(max_digits=18, decimal_places=2, default=ZERO)
    credit = models.DecimalField(max_digits=18, decimal_places=2, default=ZERO)
    party_type = models.CharField(max_length=10, blank=True)  # "customer" | "supplier"
    party_id = models.BigIntegerField(null=True, blank=True)
    description = models.CharField(max_length=255, blank=True)

    objects = ImmutableQuerySet.as_manager()

    class Meta:
        ordering = ["id"]
        indexes = [
            models.Index(fields=["account", "date"]),
            models.Index(fields=["party_type", "party_id", "account"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(Q(debit__gt=0, credit=0) | Q(debit=0, credit__gt=0)),
                name="line_one_side",
            )
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Journal lines are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Journal lines are immutable.")

    def __str__(self) -> str:
        return f"{self.account_id}: Dr {self.debit} Cr {self.credit}"


class PeriodLock(models.Model):
    """Singleton (pk=1). Nothing can be posted on or before `locked_until`."""

    locked_until = models.DateField(null=True, blank=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls) -> PeriodLock:
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self) -> str:
        return f"Locked until {self.locked_until}"
