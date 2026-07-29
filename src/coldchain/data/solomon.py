"""Solomon VRPTW benchmark instances: parse real files, or generate offline.

`load()` reads the standard Solomon text format if the file is present. When it is
not -- the common case on a fresh clone, since the benchmark files are not
redistributed here -- `generate()` produces an instance with the same structural
characteristics (R = uniform random, C = clustered, RC = mixed) from a fixed seed,
so every result in this project is reproducible without a download step.

Time scaling: Solomon states times in abstract units with a horizon of a few hundred.
Spoilage kinetics need real hours, so all times are rescaled to a working day of
`day_hours`. Travel time equals distance in the original units, so vehicle speed
absorbs the same factor and route geometry is unchanged.
"""

from __future__ import annotations

import random
from pathlib import Path

from ..config import PRODUCTS
from .instance import Customer, Instance

DEFAULT_DAY_HOURS = 10.0

_CLASS_OF = {"R": "random", "C": "clustered", "RC": "mixed"}


def instance_class(name: str) -> str:
    """'R101' -> 'random'. Used for grouping benchmark results."""
    prefix = "".join(ch for ch in name.upper() if ch.isalpha())[:2]
    if prefix.startswith("RC"):
        return _CLASS_OF["RC"]
    return _CLASS_OF.get(prefix[:1], "random")


def load(path: str | Path, n: int | None = None, day_hours: float = DEFAULT_DAY_HOURS) -> Instance:
    """Parse a Solomon-format instance file.

    `n` truncates to the first n customers, which is how the small instances used
    for QUBO experiments are produced -- the truncation is stated in results rather
    than silently applied.
    """
    path = Path(path)
    lines = [ln.rstrip() for ln in path.read_text().splitlines()]

    name = lines[0].strip()
    vehicles = capacity = None
    rows: list[list[float]] = []
    reading = False

    for ln in lines[1:]:
        stripped = ln.strip()
        if not stripped:
            continue
        if stripped.upper().startswith("VEHICLE"):
            reading = False
            continue
        if stripped.upper().startswith("CUSTOMER"):
            reading = True
            continue
        parts = stripped.split()
        if not parts[0].replace(".", "").replace("-", "").isdigit():
            continue  # header row such as "CUST NO. XCOORD. ..."
        nums = [float(p) for p in parts]
        if not reading and vehicles is None and len(nums) == 2:
            vehicles, capacity = int(nums[0]), nums[1]
        elif reading and len(nums) >= 7:
            rows.append(nums)

    if vehicles is None or not rows:
        raise ValueError(f"{path} is not a readable Solomon instance")

    depot_row, cust_rows = rows[0], rows[1:]
    if n is not None:
        cust_rows = cust_rows[:n]

    horizon_raw = depot_row[5]
    scale = day_hours / horizon_raw  # abstract time units -> hours

    customers = [
        Customer(
            id=int(r[0]),
            x=r[1],
            y=r[2],
            demand=r[3],
            ready=r[4] * scale,
            due=r[5] * scale,
            service=r[6] * scale,
        )
        for r in cust_rows
    ]

    return Instance(
        name=name if n is None else f"{name}-{len(customers)}",
        depot=(depot_row[1], depot_row[2]),
        customers=customers,
        vehicles=int(vehicles),
        capacity=float(capacity),
        horizon=day_hours,
        speed=1.0 / scale,
    )


PRODUCT_MIXES = {
    "produce": ["leafy_greens", "leafy_greens", "berries", "bananas", "bananas", "dairy"],
    "dairy": ["dairy", "dairy", "dairy", "meat"],
    "pharma": ["pharma", "pharma", "dairy"],
    # `mixed` deliberately spans incompatible bands (bananas at 12-16 C against
    # meat at -1 to 4 C) so the co-loading constraint is exercised, not decorative
    "mixed": list(PRODUCTS),
}
"""Order books a real depot actually loads. Weighted by repetition rather than by a
weights table -- the duplication is the weighting, and it stays readable."""


def generate(
    n: int = 15,
    kind: str = "R",
    vehicles: int = 3,
    capacity: float = 200.0,
    seed: int = 0,
    day_hours: float = DEFAULT_DAY_HOURS,
    product_mix: str = "mixed",
    dispatch_hour: float = 6.0,
    ambient: list[float] | None = None,
) -> Instance:
    """Build a Solomon-style instance offline.

    `kind` follows Solomon's classes: R scatters customers uniformly, C places them
    in tight clusters around a few hubs, RC mixes both -- in operational terms, a
    spread-out rural round, a dense urban round, and a city with outlying stops.

    Time windows are narrow (type-1 style) so the time dimension actually binds --
    wide windows would make the routing problem uninterestingly easy and hide the
    spoilage effect the project is about.

    `dispatch_hour` and `ambient` are physical inputs, not cosmetics: the same route
    dispatched at 05:00 and at 13:00 delivers different quality, because the cargo
    is exposed to a different part of the day's temperature curve.
    """
    rng = random.Random(seed)
    kind = kind.upper()
    depot = (50.0, 50.0)
    names = PRODUCT_MIXES.get(product_mix, PRODUCT_MIXES["mixed"])

    def sample_point() -> tuple[float, float]:
        if kind == "C" or (kind == "RC" and rng.random() < 0.5):
            hubs = [(25.0, 25.0), (75.0, 30.0), (30.0, 75.0), (70.0, 72.0)]
            hx, hy = hubs[rng.randrange(len(hubs))]
            return (
                min(100.0, max(0.0, rng.gauss(hx, 6.0))),
                min(100.0, max(0.0, rng.gauss(hy, 6.0))),
            )
        return (rng.uniform(5.0, 95.0), rng.uniform(5.0, 95.0))

    # Solomon R1 instances span 100 coordinate units against a horizon of 230 time
    # units, so crossing the map costs roughly 43% of the day. Matching that ratio
    # keeps generated instances as tight as the real benchmark -- no tighter, or the
    # time windows become unsatisfiable and every solver looks equally bad.
    speed = 100.0 / (0.43 * day_hours)
    customers: list[Customer] = []

    for i in range(1, n + 1):
        x, y = sample_point()
        reach = ((x - depot[0]) ** 2 + (y - depot[1]) ** 2) ** 0.5 / speed
        width = rng.uniform(1.2, 2.6)
        # window must open no earlier than the truck could possibly arrive
        ready = rng.uniform(reach, max(reach, day_hours - width - 0.6))
        customers.append(
            Customer(
                id=i,
                x=round(x, 2),
                y=round(y, 2),
                demand=float(rng.randrange(5, 36, 5)),
                ready=round(ready, 3),
                due=round(min(day_hours - 0.2, ready + width), 3),
                service=round(rng.uniform(0.1, 0.25), 3),
                product=names[rng.randrange(len(names))],
                priority=round(rng.random(), 2),
                age_at_load_h=round(rng.uniform(0.0, 12.0), 2),
            )
        )

    return Instance(
        name=f"{kind}-gen-{n}-s{seed}",
        depot=depot,
        customers=customers,
        vehicles=vehicles,
        capacity=capacity,
        horizon=day_hours,
        speed=speed,
        dispatch_hour=dispatch_hour,
        ambient=ambient,
    )


def load_or_generate(name: str, n: int = 15, seed: int = 0, data_dir: str | Path = "data") -> Instance:
    """Prefer a real Solomon file, fall back to a generated equivalent.

    Drop Solomon `.txt` files into `data/` and the benchmark switches to real
    instances with no code change.
    """
    candidate = Path(data_dir) / f"{name}.txt"
    if candidate.exists():
        return load(candidate, n=n)
    return generate(n=n, kind="".join(ch for ch in name if ch.isalpha()) or "R", seed=seed)
