from django.db import migrations


def seed(apps, schema_editor):
    Unit = apps.get_model("masters", "Unit")
    Unit.objects.get_or_create(code="bag", defaults={"name": "Bag"})


class Migration(migrations.Migration):
    dependencies = [("masters", "0005_rawmaterial_color")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
