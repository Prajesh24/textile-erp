import datetime as dt
from decimal import Decimal as D

import pytest

from apps.accounts_users.roles import Role
from apps.core import bsdate
from apps.inventory import services as svc
from apps.masters.tests.factories import FabricVariantFactory, LoomFactory

pytestmark = pytest.mark.django_db
TODAY = dt.date.today()


def months(cli, **p):
    return cli.get("/api/production/monthly/", p)


def test_rolls_added_on_a_card_count_as_production_but_cut_leftovers_do_not(client_for):
    v, lm = FabricVariantFactory(), LoomFactory(name="Loom 3")
    cli = client_for(Role.STORE)
    base = f"/api/inventory/fabric-stock/{v.pk}"
    cli.post(f"{base}/add/", {"rolls": ["100", "60"], "loom": lm.pk}, format="json")
    # cutting 30 m off a roll leaves a 70 m remainder roll: that is not new production
    from apps.inventory.models import FabricRoll

    roll = FabricRoll.objects.get(length_m=100)
    cli.post(f"{base}/subtract/", {"rolls": [{"roll": roll.pk, "meters": "30"}]}, format="json")
    res = client_for(Role.PRODUCTION).get("/api/production/monthly/?months=3")
    assert res.status_code == 200
    this_month = res.data["months"][-1]
    assert (D(this_month["meters"]), this_month["rolls"]) == (D("160"), 2)
    assert len(res.data["months"]) == 3 and res.data["months"][0]["meters"] == 0


def test_monthly_groups_by_loom_and_quality_and_calendar_modes(client_for):
    a, b = LoomFactory(name="Loom A"), LoomFactory(name="Loom B")
    v = FabricVariantFactory()
    svc.receive_roll(variant=v, warehouse=svc.default_warehouse(), length_m=40, loom=a,
                     date=TODAY, movement_type="PRODUCTION_IN", rate_per_m=1)  # fmt: skip
    svc.receive_roll(variant=v, warehouse=svc.default_warehouse(), length_m=25, loom=b,
                     date=TODAY, movement_type="PRODUCTION_IN", rate_per_m=1)  # fmt: skip
    cli = client_for(Role.PRODUCTION)
    by_loom = months(cli, group="loom", months=2).data
    assert by_loom["names"] == ["Loom A", "Loom B"]
    assert {k: D(x) for k, x in by_loom["months"][-1]["parts"].items()} == {
        "Loom A": D("40"), "Loom B": D("25"),
    }  # fmt: skip
    by_q = months(cli, group="quality", months=2).data
    assert by_q["names"] == [v.quality.name]
    bs = months(cli, calendar="bs", months=2).data["months"][-1]
    ad = months(cli, calendar="ad", months=2).data["months"][-1]
    assert str(bsdate.ad_to_bs(TODAY).year) in bs["label"]
    assert ad["date_from"] == TODAY.replace(day=1)
    assert months(cli, group="bad").status_code == 400
    assert months(client_for(Role.SALES)).status_code == 403
