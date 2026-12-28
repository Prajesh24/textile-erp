from django.db import migrations

UNITS = [("kg", "Kilogram"), ("meter", "Meter"), ("roll", "Roll"), ("piece", "Piece"), ("liter", "Liter")]


def seed_units(apps, schema_editor):
    Unit = apps.get_model("masters", "Unit")
    for code, name in UNITS:
        Unit.objects.get_or_create(code=code, defaults={"name": name})


class Migration(migrations.Migration):
    dependencies = [("masters", "0001_initial")]
    operations = [migrations.RunPython(seed_units, migrations.RunPython.noop)]
