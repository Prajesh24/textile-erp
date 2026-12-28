from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.masters.models import Customer, Supplier

from . import services
from .models import Account, JournalEntry, JournalLine, PeriodLock


class AccountSerializer(serializers.ModelSerializer):
    parent_code = serializers.CharField(source="parent.code", read_only=True, default=None)

    class Meta:
        model = Account
        fields = [
            "id", "code", "name", "type", "parent", "parent_code", "is_group", "is_cash_bank",
            "system_key", "is_active",
        ]  # fmt: skip
        read_only_fields = ["system_key"]

    def validate(self, attrs):
        parent = attrs.get("parent")
        if parent is not None:
            if not parent.is_group:
                raise serializers.ValidationError({"parent": "The parent must be a group account."})
            if attrs.get("type") and parent.type != attrs["type"]:
                raise serializers.ValidationError({"type": "Must match the parent's type."})
        inst = self.instance
        if inst is not None and JournalLine.objects.filter(account=inst).exists():
            for f in ("type", "is_group"):
                if f in attrs and attrs[f] != getattr(inst, f):
                    raise serializers.ValidationError(
                        {f: "Cannot change: the account has postings."}
                    )
        return attrs


class LineReadSerializer(serializers.ModelSerializer):
    account_code = serializers.CharField(source="account.code", read_only=True)
    account_name = serializers.CharField(source="account.name", read_only=True)
    party_name = serializers.SerializerMethodField()

    class Meta:
        model = JournalLine
        fields = ["id", "account", "account_code", "account_name", "debit", "credit",
                  "party_type", "party_id", "party_name", "description"]  # fmt: skip

    def get_party_name(self, obj) -> str:
        if not obj.party_type:
            return ""
        model = Customer if obj.party_type == "customer" else Supplier
        cache = self.context.setdefault("_parties", {})
        key = (obj.party_type, obj.party_id)
        if key not in cache:
            p = model.objects.filter(pk=obj.party_id).first()
            cache[key] = p.name if p else ""
        return cache[key]


class JournalListSerializer(serializers.ModelSerializer):
    total = serializers.DecimalField(max_digits=18, decimal_places=2, read_only=True)
    reversed = serializers.SerializerMethodField()

    class Meta:
        model = JournalEntry
        fields = ["id", "number", "date", "voucher_type", "narration", "ref_no", "is_reversal",
                  "reversed", "total"]  # fmt: skip

    def get_reversed(self, obj) -> bool:
        return hasattr(obj, "reversed_by")


class JournalDetailSerializer(JournalListSerializer):
    lines = LineReadSerializer(many=True, read_only=True)

    class Meta(JournalListSerializer.Meta):
        fields = [*JournalListSerializer.Meta.fields, "lines", "created_at"]


class JournalLineWrite(serializers.Serializer):
    account = serializers.PrimaryKeyRelatedField(queryset=Account.objects.all())
    debit = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=0, default=0)
    credit = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=0, default=0)
    party_id = serializers.IntegerField(required=False, allow_null=True)
    description = serializers.CharField(
        max_length=255, required=False, allow_blank=True, default=""
    )


class ManualJournalSerializer(serializers.Serializer):
    date = serializers.DateField()
    narration = serializers.CharField(max_length=500, allow_blank=True, default="")
    lines = JournalLineWrite(many=True)

    def create(self, validated):
        lines = []
        for ln in validated["lines"]:
            acct = ln["account"]
            party = None
            kind = services.PARTY_KEYS.get(acct.system_key)
            if kind:
                model = Customer if kind == "customer" else Supplier
                party = model.objects.filter(pk=ln.get("party_id")).first()
            lines.append(services.line(acct, ln["debit"], ln["credit"], party=party,
                                       description=ln["description"]))  # fmt: skip
        try:
            return services.post_journal(
                date=validated["date"], voucher_type="JOURNAL", lines=lines,
                narration=validated["narration"], user=self.context["request"].user,
            )  # fmt: skip
        except DjangoValidationError:
            raise


class ExpenseItem(serializers.Serializer):
    account = serializers.PrimaryKeyRelatedField(queryset=Account.objects.filter(type="expense"))
    amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=0)
    vat = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=0, default=0)
    description = serializers.CharField(
        max_length=255, required=False, allow_blank=True, default=""
    )


class ExpenseSerializer(serializers.Serializer):
    date = serializers.DateField()
    paid_from = serializers.PrimaryKeyRelatedField(
        queryset=Account.objects.filter(is_cash_bank=True), required=False, allow_null=True
    )
    supplier = serializers.PrimaryKeyRelatedField(
        queryset=Supplier.objects.all(), required=False, allow_null=True
    )
    narration = serializers.CharField(max_length=500, allow_blank=True, default="")
    items = ExpenseItem(many=True)

    def validate(self, attrs):
        if not attrs.get("paid_from") and not attrs.get("supplier"):
            raise serializers.ValidationError(
                "Choose a cash/bank account or a supplier (on credit)."
            )
        return attrs


class ContraSerializer(serializers.Serializer):
    date = serializers.DateField()
    from_account = serializers.PrimaryKeyRelatedField(
        queryset=Account.objects.filter(is_cash_bank=True)
    )
    to_account = serializers.PrimaryKeyRelatedField(
        queryset=Account.objects.filter(is_cash_bank=True)
    )
    amount = serializers.DecimalField(max_digits=18, decimal_places=2, min_value=0)
    narration = serializers.CharField(max_length=500, allow_blank=True, default="")


class PartyOpeningSerializer(serializers.Serializer):
    date = serializers.DateField()


class PeriodLockSerializer(serializers.ModelSerializer):
    class Meta:
        model = PeriodLock
        fields = ["locked_until", "updated_at"]
        read_only_fields = ["updated_at"]
