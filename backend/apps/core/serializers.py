import re

from rest_framework import serializers

from .models import AppSetting, AuditLog, FiscalYear


class AppSettingSerializer(serializers.ModelSerializer):
    class Meta:
        model = AppSetting
        exclude = ["id"]
        read_only_fields = ["updated_at"]

    def validate_logo_data_url(self, value: str) -> str:
        if value and not re.match(
            r"^data:image/(png|jpeg|jpg|webp);base64,[A-Za-z0-9+/=]+$", value
        ):
            raise serializers.ValidationError("The logo must be a PNG, JPEG or WebP image.")
        if len(value) > 400_000:  # ~300 KB of image once base64-encoded
            raise serializers.ValidationError("The logo is too large (max 300 KB).")
        return value

    def validate_document_prefixes(self, value: dict) -> dict:
        from .services import DEFAULT_PREFIXES

        for key, prefix in value.items():
            if key not in DEFAULT_PREFIXES:
                raise serializers.ValidationError(f"Unknown document type '{key}'.")
            if not re.fullmatch(r"[A-Z0-9]{1,10}", str(prefix)):
                raise serializers.ValidationError(
                    f"'{prefix}': use 1-10 capital letters or digits."
                )
        return value

    def validate_pan_number(self, value: str) -> str:
        if value and not re.fullmatch(r"\d{9}", value.strip()):
            raise serializers.ValidationError("A PAN/VAT number has 9 digits.")
        return value.strip()

    def validate_vat_rate(self, value):
        if not (0 <= value <= 100):
            raise serializers.ValidationError("VAT rate must be between 0 and 100.")
        return value


class FiscalYearSerializer(serializers.ModelSerializer):
    class Meta:
        model = FiscalYear
        fields = ["id", "label", "start_date", "end_date", "is_current", "is_closed"]


class AuditLogSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True, default="")

    class Meta:
        model = AuditLog
        fields = ["id", "timestamp", "username", "action", "model_label", "object_id",
                  "object_repr", "changes", "ip_address"]  # fmt: skip
