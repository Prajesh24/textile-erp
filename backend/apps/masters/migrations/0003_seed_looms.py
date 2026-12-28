from django.db import migrations


def seed(apps, schema_editor):
    Loom = apps.get_model("masters", "Loom")
    for i in range(1, 15):
        Loom.objects.get_or_create(code=f"Loom-{i:02d}", defaults={"name": f"Loom {i}"})


class Migration(migrations.Migration):
    dependencies = [("masters", "0002_seed_units")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
