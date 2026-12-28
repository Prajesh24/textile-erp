from django.contrib import admin

from .models import AppSetting, AuditLog, DocumentSequence, FiscalYear


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("timestamp", "user", "action", "model_label", "object_repr")
    list_filter = ("action", "model_label")
    search_fields = ("object_repr", "object_id")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register(FiscalYear)
admin.site.register(DocumentSequence)
admin.site.register(AppSetting)
