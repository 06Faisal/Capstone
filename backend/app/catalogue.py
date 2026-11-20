"""Products, which truck each needs, and what may travel together.

There is no fixed list of product pairs. Each product has a few properties (models.Traits) and the rules
below follow from them, so they cover any number of products, including ones added later.
"""
import json
from functools import lru_cache
from typing import Optional, Sequence

from . import config
from .models import CheckItem, CheckLine, CheckResult, KeepApart, OrderItem, Product, Traits, TruckType

TRUCK_LABEL: dict[str, str] = {"chilled": "Chilled truck (0 to 8 °C)", "cool": "Cool truck (10 to 15 °C)", "frozen": "Frozen truck (−15 °C or colder)"}


def truck_phrase(truck_type: str) -> str:
    """The label for use inside a sentence: "chilled truck (about 3 °C)"."""
    label = TRUCK_LABEL[truck_type]
    return label[0].lower() + label[1:]


@lru_cache
def default_products() -> list[Product]:
    raw = json.loads((config.DATA_DIR / "products.json").read_text(encoding="utf-8"))
    return [Product.model_validate(p) for p in raw["products"]]


# Only used when a product is not in the product list and no AI suggestion is available: the usual properties of its kind.
DEFAULT_TRAITS: dict[str, Traits] = {
    "dairy": Traits(absorbs_odour=True, ready_to_eat=True),
    "fish and seafood": Traits(strong_odour=True, raw_meat_or_fish=True),
    "meat and poultry": Traits(raw_meat_or_fish=True),
    "eggs": Traits(absorbs_odour=True),
    "fruit (chill-safe)": Traits(ready_to_eat=True),
    "fruit (keep cool, not cold)": Traits(ethylene_producer=True, ready_to_eat=True),
    "vegetables and greens": Traits(ethylene_sensitive=True),
    "frozen food": Traits(),
    "vaccines and medicines": Traits(medicine=True),
    "other": Traits(),
}

# Why two products must be kept apart, worked out from their properties. Each reason is phrased generally,
# so the plan's list of checks stays short however many products there are.
SMELL = "strong smells pass into food that absorbs them"
GAS = "gas from ripening fruit spoils produce that is sensitive to it"
RAW = "raw meat or fish must not travel with ready-to-eat food"
MEDICINE = "medicines travel separately from food"


def traits_of(item: CheckItem | OrderItem, products: Sequence[Product]) -> Traits:
    given = getattr(item, "traits", None)
    return given or find(item.product, products) or DEFAULT_TRAITS.get(item.category, Traits())


def truck_type_for(storage_min_c: float, storage_max_c: float) -> Optional[TruckType]:
    """The kind of truck that can be set within the product's storage range (the one sharing most of it, if two can).
    None when no truck can: the range falls between what the trucks can be set to (e.g. 8.5 to 9.5 °C)."""
    best, overlap = None, -1.0
    for kind, (lo, hi) in config.TRUCK_RANGE.items():
        shared = min(hi, storage_max_c) - max(lo, storage_min_c)
        if shared >= 0 and shared > overlap:
            best, overlap = kind, shared
    return best  # type: ignore[return-value]


def no_truck_reason(product: str, storage_min_c: float, storage_max_c: float) -> str:
    ranges = "; ".join(f"{TRUCK_LABEL[k].split(' (')[0].lower()} {TRUCK_LABEL[k].split(' (')[1].rstrip(')')}" for k in config.TRUCK_RANGE)
    return f"no truck can keep {product} at {storage_min_c:g} to {storage_max_c:g} °C (trucks: {ranges})"


def find(name: str, products: Sequence[Product]) -> Optional[Product]:
    key = name.strip().lower()
    return next((p for p in products if p.name.lower() == key), None)


def conflicts(a: CheckItem | OrderItem, b: CheckItem | OrderItem, products: Sequence[Product]) -> list[str]:
    """Every reason why two products should not share a truck. Empty when they can."""
    reasons = []
    if max(a.storage_min_c, b.storage_min_c) > min(a.storage_max_c, b.storage_max_c):
        reasons.append(f"they need different temperatures ({a.storage_min_c:g} to {a.storage_max_c:g} °C and {b.storage_min_c:g} to {b.storage_max_c:g} °C)")
    ta, tb = traits_of(a, products), traits_of(b, products)
    either = lambda f, g: (f(ta) and g(tb)) or (f(tb) and g(ta))  # noqa: E731
    both_frozen = a.storage_max_c <= -15 and b.storage_max_c <= -15  # frozen solid and sealed: no smell or drip passes
    if not both_frozen and either(lambda t: t.strong_odour, lambda t: t.absorbs_odour):
        reasons.append(SMELL)
    if either(lambda t: t.ethylene_producer, lambda t: t.ethylene_sensitive):
        reasons.append(GAS)
    if not both_frozen and either(lambda t: t.raw_meat_or_fish, lambda t: t.ready_to_eat):
        reasons.append(RAW)
    if ta.medicine != tb.medicine:
        reasons.append(MEDICINE)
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
        kind = truck_type_for(it.storage_min_c, it.storage_max_c) if valid else None
        problem = no_truck_reason(it.product, it.storage_min_c, it.storage_max_c).capitalize() + "." if valid and kind is None else None
        lines.append(CheckLine(truck_type=kind, keep_apart=apart, problem=problem))
    clashes = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            r = conflicts(items[i], items[j], products)
            if r:
                clashes.append(f"{items[i].product} and {items[j].product}: {'; '.join(r)}.")
    return CheckResult(lines=lines, clashes=clashes)
