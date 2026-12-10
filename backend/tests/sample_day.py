"""Test data: a Bengaluru morning with 26 deliveries, six trucks plus a spare, and a breakdown at 08:31.
Used only by the tests; the app itself starts empty."""
from app import config, live
from app.models import DeliveredLine, DeliveryRecord, GpsFix, LoadingRecord, NewOrder, NewTruck, OrderItem
from app.planner import minute_of
from app.service import Service

# A 1×1 PNG, standing in for a receiver's signature.
SIGNATURE = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="

TRUCKS = [("C-01", "chilled", 300, "Ravi"), ("C-02", "chilled", 300, "Imran"), ("C-03", "chilled", 300, "Suresh"), ("C-04", "chilled", 300, "Joseph"),
          ("K-01", "cool", 200, "Anil"), ("F-01", "frozen", 250, "Manju")]
SPARE = ("C-05", "chilled", 300, "Venkat (on call)")

# shop, address, (product, quantity, unit)..., window
ORDERS = [
    ("Metro Fresh", "12, Tumkur Road, Yeshwanthpur", [("Rohu fish", 160, "kg")], "07:00", "09:30"),
    ("Sai Stores", "5, Bellary Road, Hebbal", [("Shimla apples", 28, "crates"), ("Pomfret", 60, "kg")], "07:30", "10:30"),
    ("Family Mart", "88, Doddaballapur Road, Yelahanka", [("Shimla apples", 22, "crates")], "08:00", "11:00"),
    ("Good Food", "3, Outer Ring Road, Banaswadi", [("Prawns", 50, "kg")], "08:30", "11:00"),
    ("Cool Corner", "41, ITPL Main Road, Whitefield", [("Grapes", 30, "crates")], "09:00", "12:30"),
    ("Daily Dairy", "7, 1st Main Road, Yeshwanthpur", [("Toned milk (packet)", 400, "litres")], "07:00", "09:00"),
    ("Nandi Stores", "19, Bull Temple Road, Basavanagudi", [("Toned milk (packet)", 300, "litres"), ("Fresh paneer", 12, "kg")], "07:30", "10:00"),
    ("Lakshmi Mart", "60, 80 Feet Road, Banashankari", [("Spinach (palak)", 20, "crates")], "08:00", "10:30"),
    ("Green Leaf", "24, 9th Main Road, Jayanagar", [("Spinach (palak)", 12, "crates"), ("Toned milk (packet)", 80, "litres"), ("Fresh paneer", 10, "kg")], "09:00", "11:30"),
    ("Green Basket", "14, 27th Main Road, HSR Layout", [("Coriander leaves", 18, "crates"), ("Curd (dahi)", 40, "kg")], "09:30", "13:00"),
    ("Milk Point", "2, Dr Rajkumar Road, Rajajinagar", [("Toned milk (packet)", 380, "litres")], "07:00", "09:30"),
    ("Veg World", "33, Sampige Road, Malleshwaram", [("Spinach (palak)", 26, "crates")], "07:30", "12:00"),
    ("Daily Needs", "100 Feet Road, Indiranagar", [("Full cream milk (packet)", 320, "litres")], "08:00", "11:00"),
    ("Organic Hub", "80 Feet Road, Koramangala", [("Coriander leaves", 18, "crates")], "09:00", "11:30"),
    ("Farm Shop", "Sector 2, HSR Layout", [("Curd (dahi)", 150, "kg")], "09:30", "13:00"),
    ("Sea Catch", "Magadi Road, Vijayanagar", [("Pomfret", 200, "kg")], "07:00", "09:00"),
    ("Fresh Mart", "5th Block, Koramangala", [("Prawns", 180, "kg")], "08:00", "10:30"),
    ("City Super", "11th Main, Jayanagar", [("Shimla apples", 20, "crates")], "08:30", "12:00"),
    ("Fruit Bay", "24th Main, JP Nagar", [("Grapes", 24, "crates")], "09:00", "12:00"),
    ("Ocean Fresh", "16th Main, BTM Layout", [("Rohu fish", 160, "kg")], "09:00", "11:30"),
    ("E-City Mart", "Phase 1, Electronic City", [("Shimla apples", 26, "crates")], "10:00", "13:30"),
    ("Mango Mandi", "KR Market", [("Alphonso mango", 40, "boxes"), ("Bananas", 30, "crates")], "07:30", "11:00"),
    ("Frost House", "8th Cross, Malleshwaram", [("Frozen green peas", 350, "packets")], "07:00", "10:00"),
    ("Ice Box", "12th Main, Indiranagar", [("Ice cream", 400, "litres")], "07:30", "11:00"),
    ("Cool Corner Frozen", "41, ITPL Main Road, Whitefield", [("Frozen chicken", 400, "kg")], "08:30", "12:30"),
    ("Chill Zone", "Outer Ring Road, Marathahalli", [("Ice cream", 350, "litres")], "09:00", "12:00"),
]


def seed(svc: Service) -> None:
    if svc.trucks():
        return
    for t in TRUCKS:
        svc.add_truck(NewTruck(id=t[0], type=t[1], capacity=t[2], driver=t[3]))  # type: ignore[arg-type]
    svc.add_truck(NewTruck(id=SPARE[0], type=SPARE[1], capacity=SPARE[2], driver=SPARE[3], spare=True))  # type: ignore[arg-type]
    products = {p.name: p for p in svc.products()}
    day = live.today().isoformat()
    for n, (shop, address, lines, start, end) in enumerate(ORDERS, start=1):
        items = [OrderItem(product=name, category=products[name].category, quantity=q, unit=u, half_life_hours=products[name].half_life_hours,  # type: ignore[arg-type]
                           storage_min_c=products[name].storage_min_c, storage_max_c=products[name].storage_max_c, source="list") for name, q, u in lines]
        svc.add_order(NewOrder(shop=shop, pickup=config.DEPOT_NAME, drop=address, items=items, deliver_from=start, deliver_until=end, packed_on=day),
                      order_id=f"d{n:02d}")

    # The sample morning was planned before the trucks left, at dawn; the tests then look at it later in the morning.
    clock, config.FIXED_CLOCK = config.FIXED_CLOCK, "05:00"
    try:
        plan = svc.stored_plan()
    finally:
        config.FIXED_CLOCK = clock
    now = live.now_minute()
    breakdown_at = minute_of("08:31")
    broken = next((r for r in plan.routes if r.truck_id == "C-03"), None)
    for k, r in enumerate(plan.routes):
        svc.record_loading(r.truck_id, _loading(len(r.stops), k, at=plan.depot), at=minute_of(config.DISPATCH_TIME) - 30)
        limit = breakdown_at if r is broken else now
        for n, s in enumerate(r.stops, start=1):
            if s.eta + config.SERVICE_MINUTES <= limit:
                svc.record_delivery(r.truck_id, DeliveryRecord(truck_id=r.truck_id, stop_id=s.key, door_seconds=300 + 37 * ((n + k) % 4),
                                                               delivered=[DeliveredLine(name=it.product, delivered=it.quantity, expected=it.quantity, unit=it.unit) for it in s.items],
                                                               received_by=s.shop, signature=SIGNATURE, position=at(s.position)), at=s.eta + 5)
    if broken and now > breakdown_at:
        svc.report_problem(broken.truck_id, "breakdown", at=breakdown_at)


def _loading(stops: int, k: int, at: tuple[float, float]) -> LoadingRecord:
    return LoadingRecord(door_seconds=(14 + 2 * (k % 3)) * 60, stops_loaded=stops, position=globals()["at"](at))


def at(place: tuple[float, float]) -> GpsFix:
    """The phone's position when it is at a place (as the driver app sends it with every record)."""
    return GpsFix(lat=place[0], lng=place[1], accuracy_m=10)

