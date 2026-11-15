"""Products, which truck each needs, and what may travel together. Rules are data (data/rules.json)."""
import json
from functools import lru_cache
from typing import Optional, Sequence

from . import config
from .models import CheckItem, CheckLine, CheckResult, KeepApart, OrderItem, Product, TruckType

TRUCK_LABEL: dict[str, str] = {"chilled": "Chilled truck (about 3 °C)", "cool": "Cool truck (about 13 °C)", "frozen": "Frozen truck (−18 °C)"}


def truck_phrase(truck_type: str) -> str:
    """The label for use inside a sentence: "chilled truck (about 3 °C)"."""
    label = TRUCK_LABEL[truck_type]
    return label[0].lower() + label[1:]


@lru_cache
def default_products() -> list[Product]:
    raw = json.loads((config.DATA_DIR / "products.json").read_text(encoding="utf-8"))
    return [Product.model_validate(p) for p in raw["products"]]


@lru_cache
def _keep_apart() -> list[dict]:
    return json.loads((config.DATA_DIR / "rules.json").read_text(encoding="utf-8"))["keepApart"]


def truck_type_for(storage_min_c: float, storage_max_c: float) -> TruckType:
    """Frozen: kept at −15 °C or colder. Cool: must stay at 10 °C or warmer. Otherwise chilled."""
    if storage_max_c <= -15:
        return "frozen"
    if storage_min_c >= 10:
        return "cool"
    return "chilled"


def find(name: str, products: Sequence[Product]) -> Optional[Product]:
    key = name.strip().lower()
    return next((p for p in products if p.name.lower() == key), None)


def conflicts(a: CheckItem | OrderItem, b: CheckItem | OrderItem, products: Sequence[Product]) -> list[str]:
    """Every reason why two products should not share a truck. Empty when they can."""
    reasons = []
    if max(a.storage_min_c, b.storage_min_c) > min(a.storage_max_c, b.storage_max_c):
        reasons.append(f"they need different temperatures ({a.storage_min_c:g} to {a.storage_max_c:g} °C and {b.storage_min_c:g} to {b.storage_max_c:g} °C)")
    for r in _keep_apart():
        if {a.category, b.category} == {r["a"], r["b"]}:
            reasons.append(r["reason"])
    pa, pb = find(a.product, products), find(b.product, products)
    if pa and pb and ((pa.ethylene_producer and pb.ethylene_sensitive) or (pb.ethylene_producer and pa.ethylene_sensitive)):
        reasons.append("gas from ripening fruit spoils leafy produce")
    return reasons


def check(items: Sequence[CheckItem], products: Sequence[Product]) -> CheckResult:
    """What the order form shows: the truck each line needs, what it is kept apart from, and clashes inside the delivery."""
    lines = []
    for it in items:
        valid = it.storage_min_c <= it.storage_max_c
        apart = []
        for p in products:
            if p.name.lower() == it.product.strip().lower():
                continue
            other = CheckItem(product=p.name, category=p.category, storage_min_c=p.storage_min_c, storage_max_c=p.storage_max_c)
            reasons = [r for r in conflicts(it, other, products) if not r.startswith("they need different")]
            if reasons:
                apart.append(KeepApart(product=p.name, reason=reasons[0]))
        lines.append(CheckLine(truck_type=truck_type_for(it.storage_min_c, it.storage_max_c) if valid else None, keep_apart=apart))
    clashes = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            r = conflicts(items[i], items[j], products)
            if r:
                clashes.append(f"{items[i].product} and {items[j].product}: {'; '.join(r)}.")
    return CheckResult(lines=lines, clashes=clashes)
