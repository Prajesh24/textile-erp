from django.contrib import admin

from .models import LoomMaintenanceLog, ProductionEntry

admin.site.register(ProductionEntry)
admin.site.register(LoomMaintenanceLog)
