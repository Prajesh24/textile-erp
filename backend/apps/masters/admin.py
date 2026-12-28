from django.contrib import admin

from . import models

for model in (
    models.Unit, models.Warehouse, models.Loom, models.FabricQuality, models.Color,
    models.FabricVariant, models.RawMaterial, models.Customer, models.Supplier, models.Employee,
):  # fmt: skip
    admin.site.register(model)
