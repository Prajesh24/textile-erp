from django.db import migrations


def seed(apps, schema_editor):
    Account = apps.get_model("accounting", "Account")
    parent = Account.objects.filter(code="5000").first()
    Account.objects.get_or_create(
        code="5650",
        defaults={
            "name": "Border Tax / Customs",
            "type": "expense",
            "parent": parent,
            "is_group": False,
            "system_key": "BORDER_TAX",
            "is_cash_bank": False,
        },
    )


class Migration(migrations.Migration):
    dependencies = [("accounting", "0002_seed_default_coa")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
