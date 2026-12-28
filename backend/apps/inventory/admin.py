from django.contrib import admin

from .models import FabricRoll, StockBalance, StockMovement


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(StockMovement)
class StockMovementAdmin(ReadOnlyAdmin):
    list_display = (
        "date",
        "movement_type",
        "raw_material",
        "variant",
        "warehouse",
        "qty_in",
        "qty_out",
        "value",
    )
    list_filter = ("movement_type", "warehouse")


admin.site.register(StockBalance, ReadOnlyAdmin)
admin.site.register(FabricRoll)
