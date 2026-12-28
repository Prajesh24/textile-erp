"""Seed demo data (idempotent). Development use only: it prints credentials to the console.

Phase 0: one user per role, current fiscal year.
Phase 1: looms, warehouses, qualities, colours + variants, yarns, parties, employees,
         opening stock (yarn + fabric rolls).
Phase 2: ~30 days of confirmed production (all looms, both shifts), maintenance history.
Phases 3-5: owner capital, yarn purchases (PO -> GRN -> invoice -> payment), ~100 sales invoices
(credit, cash, via delivery), receipts, credit notes, expense vouchers, bank transfers. Everything
goes through the real services, so stock, journals and statements agree.
"""

import datetime as dt
import random
from decimal import Decimal

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounting import services as acc
from apps.accounts_users.models import User
from apps.accounts_users.roles import Role
from apps.core import services
from apps.inventory import services as stock
from apps.inventory.models import FabricRoll, StockMovement
from apps.masters import models as m
from apps.production import services as production
from apps.production.models import LoomMaintenanceLog, ProductionEntry
from apps.purchases import services as buy
from apps.sales import services as sell

DEMO_PASSWORD = "Demo-pass-12345"

WAREHOUSES = [("YS", "Yarn Store"), ("FG", "Finished Goods Store"), ("DSP", "Dispatch")]
QUALITIES = [  # code, name, weave, gsm, width, warp, weft, reed/pick, std rate
    ("PLN60", "Plain Poplin 60x60", "Plain", 120, 44, "40s", "40s", "88x80", 95),
    ("TWL45", "Twill Drill 45", "Twill", 210, 58, "20s", "16s", "100x56", 150),
    ("SAT90", "Satin Sheeting 90", "Satin", 140, 90, "60s", "60s", "120x100", 210),
    ("CNV20", "Canvas 20", "Plain", 320, 60, "10s", "10s", "56x48", 240),
    ("DOB30", "Dobby Shirting 30", "Dobby", 130, 46, "30s", "30s", "76x68", 130),
]
COLORS = [
    ("WHT", "White", "#FFFFFF"), ("BLK", "Black", "#000000"), ("NVY", "Navy", "#1F2A5A"),
    ("RED", "Red", "#C62828"), ("GRN", "Green", "#2E7D32"), ("YLW", "Yellow", "#F9A825"),
    ("GRY", "Grey", "#757575"), ("BEG", "Beige", "#D7C4A3"),
]  # fmt: skip
YARNS = [  # code, name, count, reorder, rate/kg
    ("CTN20", "Cotton Yarn 20s", "20s", 300, 420), ("CTN30", "Cotton Yarn 30s", "30s", 300, 460),
    ("CTN40", "Cotton Yarn 40s", "40s", 200, 520), ("PC30", "Polyester-Cotton 30s", "30s", 250, 390),
    ("PLY150", "Polyester 150D", "150D", 150, 340),
]  # fmt: skip
CUSTOMERS = [
    ("Himalayan Garments Pvt. Ltd.", "301234567", "Kathmandu", 500000, 30),
    ("Everest Fabrics Traders", "302345678", "Birgunj", 300000, 45),
    ("Pokhara Textile House", "303456789", "Pokhara", 200000, 30),
    ("Biratnagar Cloth Store", "304567890", "Biratnagar", 150000, 15),
    ("Lumbini Readymade", "305678901", "Butwal", 250000, 30),
]  # fmt: skip
SUPPLIERS = [
    ("Nepal Spinning Mills", "601234567", "Hetauda"), ("Kailali Yarn Suppliers", "602345678", "Dhangadhi"),
    ("Dye & Chem Nepal", "603456789", "Kathmandu"),
]  # fmt: skip


class Command(BaseCommand):
    help = "Create demo users, master data and opening stock. Dev only."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Allow when DEBUG is off.")

    @transaction.atomic
    def handle(self, *args, **opts):
        if not settings.DEBUG and not opts["force"]:
            raise CommandError("Refusing to seed demo users with DEBUG off (use --force).")

        fy = services.get_current_fiscal_year()
        self.stdout.write(f"Fiscal year: {fy.label}")
        self.seed_users(opts["force"])
        self.seed_masters()
        self.seed_opening_stock()
        self.seed_books_and_purchases()
        self.seed_production()
        self.seed_sales_and_expenses()

    def seed_users(self, force: bool):
        self.stdout.write("\nDemo credentials (development only):")
        for role in Role.values:
            username = f"demo_{role}"
            user, created = User.objects.get_or_create(
                username=username,
                defaults={"role": role, "first_name": role.title(), "is_staff": role == Role.ADMIN},
            )
            if created or force:
                user.set_password(DEMO_PASSWORD)
                user.save()
            self.stdout.write(f"  {username:<18} {DEMO_PASSWORD}   ({user.get_role_display()})")

    def seed_masters(self):
        for i in range(1, 15):
            m.Loom.objects.get_or_create(
                code=f"Loom-{i:02d}",
                defaults={"name": f"Loom {i}", "model_type": "Air-jet", "max_width_inch": 96,
                          "status": "running" if i <= 11 else "idle"},
            )  # fmt: skip
        for code, name in WAREHOUSES:
            m.Warehouse.objects.get_or_create(code=code, defaults={"name": name})
        for code, name, weave, gsm, width, warp, weft, rp, rate in QUALITIES:
            m.FabricQuality.objects.get_or_create(
                code=code,
                defaults={"name": name, "weave_type": weave, "gsm": gsm, "width_inch": width,
                          "warp_count": warp, "weft_count": weft, "reed_pick": rp,
                          "standard_rate": rate},
            )  # fmt: skip
        for code, name, hexv in COLORS:
            m.Color.objects.get_or_create(code=code, defaults={"name": name, "hex": hexv})
        for q in m.FabricQuality.objects.all():
            for c in m.Color.objects.all():
                m.FabricVariant.objects.get_or_create(
                    quality=q, color=c,
                    defaults={"selling_price": q.standard_rate * Decimal("1.15"),
                              "reorder_level_m": 150},
                )  # fmt: skip
        kg = m.Unit.objects.get(code="kg")
        for code, name, count, reorder, _ in YARNS:
            m.RawMaterial.objects.get_or_create(
                code=code,
                defaults={"name": name, "type": "yarn", "count_denier": count, "unit": kg,
                          "reorder_level": reorder},
            )  # fmt: skip
        for name, pan, city, limit, days in CUSTOMERS:
            m.Customer.objects.get_or_create(
                name=name,
                defaults={"pan_vat_no": pan, "address": city, "credit_limit": limit,
                          "credit_days": days, "phone": "98" + pan[:8]},
            )  # fmt: skip
        for name, pan, city in SUPPLIERS:
            m.Supplier.objects.get_or_create(
                name=name, defaults={"pan_vat_no": pan, "address": city, "credit_days": 30}
            )
        for name in ["Ram Bahadur", "Shyam Thapa", "Hari Prasad", "Sita Gurung"]:
            m.Employee.objects.get_or_create(name=name, defaults={"role": "Loom operator"})
        self.stdout.write(
            f"\nMasters: {m.Loom.objects.count()} looms, {m.Warehouse.objects.count()} warehouses, "
            f"{m.FabricVariant.objects.count()} fabric variants, {m.RawMaterial.objects.count()} yarns, "
            f"{m.Customer.objects.count()} customers, {m.Supplier.objects.count()} suppliers"
        )

    def seed_opening_stock(self):
        if StockMovement.objects.filter(movement_type="OPENING").exists():
            self.stdout.write("Opening stock already present: skipped.")
            return
        rnd = random.Random(42)
        start = dt.date.today() - dt.timedelta(days=30)
        ys, fg = m.Warehouse.objects.get(code="YS"), m.Warehouse.objects.get(code="FG")
        rates = {code: rate for code, *_, rate in YARNS}
        materials = [
            {"raw_material": rm, "warehouse": ys, "qty": Decimal(rnd.randint(150, 900)),
             "rate": Decimal(rates[rm.code])}
            for rm in m.RawMaterial.objects.filter(code__in=rates)
        ]  # fmt: skip
        looms = list(m.Loom.objects.all())
        rolls = []
        for v in m.FabricVariant.objects.select_related("quality").all()[:20]:
            for _ in range(rnd.randint(1, 4)):
                length = Decimal(rnd.randint(60, 120))
                rolls.append(
                    {"variant": v, "warehouse": fg, "length_m": length,
                     "weight_kg": (length * Decimal("0.18")).quantize(Decimal("0.001")),
                     "grade": rnd.choice(["A", "A", "A", "B"]), "loom": rnd.choice(looms),
                     "rate_per_m": v.quality.standard_rate * Decimal("0.7")}
                )  # fmt: skip
        res = stock.post_opening_stock(date=start, materials=materials, rolls=rolls)
        self.stdout.write(
            f"Opening stock {res['ref_no']}: {res['materials']} yarn lines, {res['rolls']} fabric rolls"
        )

    def seed_production(self):
        if ProductionEntry.objects.exists():
            self.stdout.write("Production already present: skipped.")
            return
        rnd = random.Random(7)
        today = dt.date.today()
        start = today - dt.timedelta(days=30)
        ys, fg = m.Warehouse.objects.get(code="YS"), m.Warehouse.objects.get(code="FG")
        rate = {code: r for code, *_, r in YARNS}
        yarns = {y.code: y for y in m.RawMaterial.objects.filter(code__in=rate)}
        yarn_for = {
            "PLN60": "CTN40",
            "TWL45": "CTN20",
            "SAT90": "PLY150",
            "CNV20": "CTN20",
            "DOB30": "CTN30",
        }
        looms = list(m.Loom.objects.order_by("code"))
        variants = list(m.FabricVariant.objects.select_related("quality").order_by("sku"))
        operators = list(m.Employee.objects.all())
        reasons = ["Warp break", "Weft break", "Beam change", "Power cut", "Shuttle jam", ""]
        n = 0
        for offset in range(1, 31):
            day = start + dt.timedelta(days=offset)
            for i, loom in enumerate(looms):
                if loom.code in ("Loom-13", "Loom-14") and rnd.random() < 0.8:
                    continue  # breakdown / maintenance looms rarely run
                variant = variants[(i * 3 + offset // 10) % len(variants)]
                for shift, chance in (("day", 0.92), ("night", 0.6)):
                    if rnd.random() > chance:
                        continue
                    rolls = [
                        {"length_m": Decimal(rnd.randint(40, 65)), "grade": rnd.choice("AAAAAB") if rnd.random() > 0.04 else "REJECT"}
                        for _ in range(rnd.randint(2, 3))
                    ]  # fmt: skip
                    meters = sum(r["length_m"] for r in rolls)
                    for r in rolls:
                        r["weight_kg"] = (r["length_m"] * Decimal("0.18")).quantize(
                            Decimal("0.001")
                        )
                    kg = (meters * Decimal(str(round(rnd.uniform(0.15, 0.19), 3)))).quantize(
                        Decimal("0.001")
                    )
                    entry = production.create_entry(
                        header={
                            "date": day,
                            "shift": shift,
                            "loom": loom,
                            "variant": variant,
                            "warehouse": fg,
                            "operator": rnd.choice(operators),
                            "efficiency_pct": Decimal(rnd.randint(68, 93)),
                            "downtime_minutes": rnd.choice([0, 0, 10, 20, 35, 60]),
                            "downtime_reason": rnd.choice(reasons),
                        },  # fmt: skip
                        yarn_lines=[
                            {
                                "raw_material": yarns[yarn_for[variant.quality.code]],
                                "warehouse": ys,
                                "qty_kg": kg,
                            }
                        ],
                        roll_lines=rolls,
                    )
                    production.confirm_entry(entry, user=None)
                    n += 1
        issues = [
            ("Belt broken", "Replaced drive belt", 90, 1500), ("Reed damaged", "Reed replaced", 180, 6200),
            ("Oil leakage", "Seals changed", 60, 800), ("Sensor fault", "Sensor replaced", 120, 3400),
            ("Warp stop motion fault", "Adjusted and tested", 45, 0), ("Gearbox noise", "Greased and tightened", 75, 450),
        ]  # fmt: skip
        for k, (issue, action_taken, down, cost) in enumerate(issues):
            LoomMaintenanceLog.objects.create(
                loom=looms[(k * 3) % len(looms)], date=start + dt.timedelta(days=4 + k * 4),
                issue=issue, action=action_taken, downtime_minutes=down, cost=Decimal(cost),
            )  # fmt: skip
        for loom in looms:
            loom.status = {"Loom-12": "idle", "Loom-13": "breakdown", "Loom-14": "maintenance"}.get(
                loom.code, "running"
            )
            loom.save(update_fields=["status", "updated_at"])
        self.stdout.write(
            f"Production: {n} confirmed entries over 30 days, {len(issues)} maintenance logs"
        )

    # ------------------------------------------------------------------ books and purchases

    def _start(self) -> dt.date:
        return dt.date.today() - dt.timedelta(days=30)

    def seed_books_and_purchases(self):
        from apps.purchases.models import PurchaseOrder

        if PurchaseOrder.objects.exists():
            self.stdout.write("Purchases already present: skipped.")
            return
        start = self._start()
        acc.post_journal(
            date=start - dt.timedelta(days=1), voucher_type="JOURNAL", narration="Owner capital introduced",
            lines=[acc.line("CASH", debit=3_000_000), acc.line("BANK", debit=9_000_000),
                   acc.line("CAPITAL", credit=12_000_000)],
        )  # fmt: skip
        # master opening balances of one customer and one supplier, posted into the books
        m.Customer.objects.filter(name__startswith="Everest").update(
            opening_balance=Decimal("25000")
        )
        m.Supplier.objects.filter(name__startswith="Nepal Spinning").update(
            opening_balance=Decimal("60000")
        )
        acc.post_party_opening_balances(date=start - dt.timedelta(days=1))

        suppliers = list(m.Supplier.objects.order_by("name"))
        yarns = {y.code: y for y in m.RawMaterial.objects.filter(code__in={c for c, *_ in YARNS})}
        rate = {code: r for code, *_, r in YARNS}
        first = {"CTN20": 5500, "CTN30": 5000, "CTN40": 5500, "PLY150": 5000, "PC30": 500}
        for i, (code, qty) in enumerate(first.items()):
            self._buy(
                suppliers[i % 2], start, yarns[code], qty, Decimal(rate[code]) * Decimal("1.02"), i
            )
        self._mid_purchases = (yarns, rate, suppliers)
        self.stdout.write(
            f"Purchases: {PurchaseOrder.objects.count()} orders received, invoiced and part-paid"
        )

    def _buy(self, supplier, date, yarn, qty, rate, n, pay_ratio=Decimal("0.6")):
        ys = m.Warehouse.objects.get(code="YS")
        po = buy.confirm_order(
            buy.create_order(header={"supplier": supplier, "date": date},
                             lines=[{"raw_material": yarn, "qty": qty, "rate": rate}])
        )  # fmt: skip
        grn = buy.post_receipt(
            buy.create_receipt(header={"supplier": supplier, "order": po, "warehouse": ys, "date": date,
                                       "supplier_ref": f"CH-{n + 100}"},
                               lines=[{"raw_material": yarn, "qty": qty}])
        )  # fmt: skip
        inv = buy.post_invoice(
            buy.create_invoice(header={"supplier": supplier, "date": date, "receipt": grn,
                                       "supplier_bill_no": f"SB-{n + 5000}"})
        )  # fmt: skip
        part = (inv.total * pay_ratio).quantize(Decimal("1"))
        buy.create_payment(
            header={"supplier": supplier, "date": min(date + dt.timedelta(days=3), dt.date.today()),
                    "amount": part, "method": "bank", "reference": f"CHQ-{n + 700}"},
            allocations=[{"invoice": inv, "amount": part}],
        )  # fmt: skip
        return inv

    # ------------------------------------------------------------------ sales, receipts, expenses

    def seed_sales_and_expenses(self):
        from apps.purchases.models import PurchaseInvoice
        from apps.sales.models import SalesInvoice

        if SalesInvoice.objects.exists():
            self.stdout.write("Sales already present: skipped.")
            return
        rnd = random.Random(11)
        today, start = dt.date.today(), self._start()
        customers = list(m.Customer.objects.order_by("name"))
        credit_invoices: list = []
        n_inv = n_cash = n_delivery = 0

        for offset in range(3, 31):
            day = start + dt.timedelta(days=offset)
            stocked: dict[int, list] = {}
            for r in FabricRoll.objects.filter(
                status="in_stock", produced_date__lte=day
            ).select_related("variant"):
                stocked.setdefault(r.variant_id, []).append(r)
            usable = [rs for rs in stocked.values() if len(rs) >= 3]
            for _ in range(rnd.choice([1, 2, 3, 4])):
                if not usable:
                    break
                rs = rnd.choice(usable)
                picked = rnd.sample(rs, k=min(len(rs), rnd.randint(2, 5)))
                for r in picked:
                    rs.remove(r)
                usable = [x for x in usable if len(x) >= 3]
                customer = rnd.choice(customers)
                header = {"customer": customer, "date": day}
                pricing = {picked[0].variant_id: {"discount_pct": rnd.choice([0, 0, 2, 5])}}
                cash = rnd.random() < 0.2
                if cash:
                    header |= {"payment_mode": "cash", "cash_method": rnd.choice(["cash", "bank"])}
                if not cash and rnd.random() < 0.3:  # dispatch first: challan, then invoice from it
                    d = sell.post_delivery(sell.create_delivery(
                        header={"customer": customer, "date": day, "vehicle_no": f"Ba {rnd.randint(1, 9)} Pa {rnd.randint(1000, 9999)}"},
                        rolls=picked))  # fmt: skip
                    inv = sell.create_invoice(header=header | {"delivery": d}, pricing=pricing)
                    n_delivery += 1
                else:
                    inv = sell.create_invoice(header=header, rolls=picked, pricing=pricing)
                inv = sell.post_invoice(inv)
                n_inv += 1
                if cash:
                    n_cash += 1
                else:
                    credit_invoices.append(inv)

        # receipts: most credit customers pay, usually partly, 3-18 days later
        n_rec = 0
        for inv in credit_invoices:
            if rnd.random() > 0.65:
                continue
            when = inv.date + dt.timedelta(days=rnd.randint(3, 18))
            if when > today:
                continue
            ratio = Decimal(str(rnd.choice([0.5, 0.75, 1.0, 1.0])))
            amount = min(inv.outstanding, (inv.total * ratio).quantize(Decimal("1")))
            sell.create_receipt(
                header={"customer": inv.customer, "date": when, "amount": amount,
                        "method": rnd.choice(["bank", "cash", "bank"]), "reference": f"RCPT-{inv.pk}"},
                allocations=[{"invoice": inv, "amount": amount}],
            )  # fmt: skip
            n_rec += 1
        # a few returns
        n_ret = 0
        for inv in rnd.sample(credit_invoices, k=min(3, len(credit_invoices))):
            when = inv.date + dt.timedelta(days=2)
            ir = inv.rolls.filter(returned=False).first()
            if ir and when <= today and inv.rolls.count() > 1:
                sell.create_return(header={"invoice": inv, "date": when, "reason": rnd.choice(["Shade mismatch", "Width short", "Damaged in transit"])},
                                   invoice_rolls=[ir])  # fmt: skip
                n_ret += 1

        # restock mid-period, pay the balance of the first purchases, expenses, bank transfers
        yarns, rate, suppliers = getattr(self, "_mid_purchases", (None, None, None))
        if yarns:
            self._buy(suppliers[2 % len(suppliers)], start + dt.timedelta(days=14), yarns["CTN20"], 1500,
                      Decimal(rate["CTN20"]) * Decimal("1.04"), 90, pay_ratio=Decimal("0.5"))  # fmt: skip
        for inv in PurchaseInvoice.objects.filter(status="posted"):
            if (
                inv.outstanding > 0
                and inv.date + dt.timedelta(days=20) <= today
                and inv.supplier.name.startswith("Kailali")
            ):
                buy.create_payment(header={"supplier": inv.supplier, "date": inv.date + dt.timedelta(days=20),
                                           "amount": inv.outstanding, "method": "bank"},
                                   allocations=[{"invoice": inv, "amount": inv.outstanding}])  # fmt: skip
        cash, bank = acc.account_by_key("CASH"), acc.account_by_key("BANK")
        expense = lambda code: acc.Account.objects.get(code=code)  # noqa: E731
        for offset in range(1, 31):
            day = start + dt.timedelta(days=offset)
            if offset % 7 == 0:
                acc.post_expense(date=day, paid_from=cash, narration="Weekly wages",
                                 items=[{"account": expense("5200"), "amount": Decimal("62000")}])  # fmt: skip
            if offset == 1:
                acc.post_expense(date=day, paid_from=bank, narration="Factory rent",
                                 items=[{"account": expense("5500"), "amount": Decimal("45000"), "vat": Decimal("5850")}])  # fmt: skip
            if offset == 16:
                acc.post_expense(date=day, paid_from=bank, narration="Electricity bill",
                                 items=[{"account": expense("5300"), "amount": Decimal("92000"), "vat": Decimal("11960")}])  # fmt: skip
            if offset == 10:
                acc.post_contra(
                    date=day, from_account=cash, to_account=bank, amount=Decimal("150000")
                )
            if offset == 24:
                acc.post_contra(
                    date=day, from_account=bank, to_account=cash, amount=Decimal("100000")
                )
        self.stdout.write(
            f"Sales: {n_inv} invoices ({n_cash} cash, {n_delivery} via delivery challan), {n_rec} receipts, {n_ret} credit notes; "
            "expense vouchers and bank transfers posted"
        )
