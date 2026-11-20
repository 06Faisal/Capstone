"""Which way of planning the day is cheaper: CP-SAT assignment then routing per truck ("two-step"),
or assignment and routing solved together by the OR-Tools routing solver ("joint")?

Runs offline (no map services) on the test day and on 10 random Bengaluru days, and prints the planned cost
(₹: km + lateness + freshness lost) and the deliveries left out. Run from the repository root:
    python experiments/compare_planners.py
"""
import datetime as dt
import os
import random
import sys
import tempfile
from pathlib import Path

os.environ["USE_ONLINE_SERVICES"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from types import SimpleNamespace  # noqa: E402

from app import planner, vrp  # noqa: E402
import two_step  # noqa: E402
from app.models import NewOrder, NewTruck, OrderItem  # noqa: E402
from app.service import Service  # noqa: E402
from app.store import Store  # noqa: E402
from app.geo import _localities  # noqa: E402
from tests.sample_day import ORDERS  # noqa: E402

TRUCKS = [("C-01", "chilled", 300), ("C-02", "chilled", 300), ("C-03", "chilled", 300), ("C-04", "chilled", 300), ("K-01", "cool", 200), ("F-01", "frozen", 250)]
QTY = {"litres": (80, 300), "kg": (20, 150), "crates": (10, 30), "boxes": (10, 40), "packets": (100, 350)}


def random_day(svc: Service, rng: random.Random, n_orders: int, day: dt.date) -> None:
    products = [p for p in svc.products() if p.default_unit in QTY and p.category != "vaccines and medicines"]
    places = [p["name"] for p in _localities()]
    for n in range(n_orders):
        items = []
        for p in rng.sample(products, rng.choice([1, 1, 1, 2])):
            lo, hi = QTY[p.default_unit]
            items.append(OrderItem(product=p.name, category=p.category, quantity=rng.randint(lo, hi), unit=p.default_unit, half_life_hours=p.half_life_hours,
                                   storage_min_c=p.storage_min_c, storage_max_c=p.storage_max_c, source="list"))
        start = rng.choice(range(7 * 60, 10 * 60 + 1, 30))
        end = start + rng.choice([120, 180, 240])
        svc.add_order(NewOrder(shop=f"Shop {n + 1}", pickup="Peenya depot", drop=rng.choice(places), items=items, deliver_from=f"{start // 60:02d}:{start % 60:02d}",
                               deliver_until=f"{end // 60:02d}:{end % 60:02d}", packed_on=day), order_id=f"o{n:02d}")


def run(seed: int) -> dict[str, tuple[float, int]]:
    out = {}
    for strategy in ("joint", "two-step"):
        with tempfile.TemporaryDirectory() as d:
            svc = Service(Store(path=f"{d}/x.db", url=""))
            for t in TRUCKS:
                svc.add_truck(NewTruck(id=t[0], type=t[1], capacity=t[2], driver="Driver"))  # type: ignore[arg-type]
            day = dt.date.today()
            if seed < 0:
                products = {p.name: p for p in svc.products()}
                for n, (shop, address, lines, start, end) in enumerate(ORDERS):
                    items = [OrderItem(product=name, category=products[name].category, quantity=q, unit=u, half_life_hours=products[name].half_life_hours,  # type: ignore[arg-type]
                                       storage_min_c=products[name].storage_min_c, storage_max_c=products[name].storage_max_c, source="list") for name, q, u in lines]
                    svc.add_order(NewOrder(shop=shop, pickup="Peenya depot", drop=address, items=items, deliver_from=start, deliver_until=end, packed_on=day), order_id=f"d{n:02d}")
            else:
                random_day(svc, random.Random(seed), 24, day)
            planner.vrp = vrp if strategy == "joint" else SimpleNamespace(VrpInput=vrp.VrpInput, solve=two_step.solve)
            plan = planner.build(list(reversed(svc.orders())), svc.trucks(), day, svc.store, svc.products())
            out[strategy] = (plan.planned_cost, len(plan.unplanned))
    return out


if __name__ == "__main__":
    rows = [("test day", run(-1))] + [(f"random {s}", run(s)) for s in range(1, 11)]
    print(f"{'case':<10} {'joint ₹':>10} {'left out':>8} {'two-step ₹':>11} {'left out':>8}")
    wins = 0
    for name, r in rows:
        (cj, uj), (ct, ut) = r["joint"], r["two-step"]
        wins += (uj, cj) < (ut, ct)
        print(f"{name:<10} {cj:>10,.0f} {uj:>8} {ct:>11,.0f} {ut:>8}")
    tj = sum(r["joint"][0] for _, r in rows)
    tt = sum(r["two-step"][0] for _, r in rows)
    print(f"\ntotal: joint ₹{tj:,.0f}, two-step ₹{tt:,.0f} ({(tt - tj) / tj:+.1%}); joint better in {wins} of {len(rows)} cases")
