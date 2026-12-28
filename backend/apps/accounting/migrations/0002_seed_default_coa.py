from django.db import migrations

from apps.accounting.coa import CASH_BANK_CODES, COA


def seed(apps, schema_editor):
    Account = apps.get_model("accounting", "Account")
    by_code = {}
    for code, name, typ, parent, is_group, key in COA:
        by_code[code] = Account.objects.get_or_create(
            code=code,
            defaults={
                "name": name,
                "type": typ,
                "parent": by_code.get(parent),
                "is_group": is_group,
                "system_key": key,
                "is_cash_bank": code in CASH_BANK_CODES,
            },
        )[0]


class Migration(migrations.Migration):
    dependencies = [("accounting", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
