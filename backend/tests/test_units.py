"""Fast checks of the pure parts — the freshness model, the clock of the operating day and the route solver — with no
database or web server. Each runs in well under a second, so a broken formula shows up before the slower day tests."""
import math

import pytest

from app import config, quality
from app.planner import hhmm, minute_of
from app.vrp import VrpInput, solve, solve_with_times


# ---------------- Freshness (paper, Section III-A)
def test_quality_halves_after_one_half_life():
    assert quality.quality_after(1.0, 48, 48) == pytest.approx(0.5)
    assert quality.quality_after(0.9, 48, 0) == pytest.approx(0.9)
    assert quality.quality_after(1.0, 48, -5) == pytest.approx(1.0)  # no time on the road, no loss


def test_spoils_faster_when_warmer_and_at_the_stated_rate_at_storage_temperature():
    at_set = quality.rate_per_hour(48, 4, 4)
    assert at_set == pytest.approx(math.log(2) / 48)
    assert quality.rate_per_hour(48, 10, 4) > at_set > quality.rate_per_hour(48, 0, 4)


def test_labels_follow_the_configured_levels():
    assert quality.label(config.GOOD_QUALITY) == "Good"
    assert quality.label(config.OK_QUALITY) == "OK"
    assert quality.label(config.OK_QUALITY - 0.01) == "Watch"


def test_cargo_warms_towards_the_outside_after_cooling_stops():
    assert quality.cargo_temp_after_failure(4, 30, 0) == pytest.approx(4)
    one_tau = quality.cargo_temp_after_failure(4, 30, config.WARMING_TAU_HOURS)
    assert one_tau == pytest.approx(30 - 26 / math.e)
    assert quality.cargo_temp_after_failure(4, 30, 1000) == pytest.approx(30, abs=0.01)


def test_storage_temperature_is_the_middle_of_the_range():
    assert quality.storage_temp(2, 8) == 5


# ---------------- The operating day's clock
def test_times_before_the_day_starts_belong_to_the_night_shift():
    assert config.DAY_STARTS_AT == "04:00"
    assert minute_of("04:00") == 240
    assert minute_of("23:00") == 1380
    assert minute_of("01:30") == 1530  # after 23:00, not before 04:00
    assert minute_of("03:59") > minute_of("23:59")


def test_clock_text_wraps_past_midnight():
    assert hhmm(1530) == "01:30"
    assert hhmm(539.6) == "09:00"
    assert hhmm(minute_of("02:15")) == "02:15"


# ---------------- The route solver
SECONDS = 0.3  # the solver searches for this long; plenty for a handful of stops


def _line(n: int, gap_km: float = 10.0) -> list[list[float]]:
    """Points on a straight road, `gap_km` apart; point 0 is the depot."""
    return [[abs(i - j) * gap_km for j in range(n)] for i in range(n)]


def _road(*positions: float) -> list[list[float]]:
    """Points at these kilometre marks on one road; the first is the depot."""
    return [[abs(a - b) for b in positions] for a in positions]


def _input(n: int, vehicles: int = 1, km=None, **kw) -> VrpInput:
    km = km or _line(n)
    base = dict(km=km, minutes=km, service=[0.0] * n, windows=[(0.0, 24 * 60.0)] * n, load=[0.0] + [-1.0] * (n - 1),
                capacity=[10.0] * vehicles, cost_per_km=10.0, cost_per_late_minute=5.0)
    base.update(kw)
    return VrpInput(**base)


def test_visits_every_stop_once_in_road_order():
    routes = solve(_input(4), SECONDS)
    assert routes is not None and sorted(routes[0]) == [1, 2, 3]
    assert routes[0] in ([1, 2, 3], [3, 2, 1])  # out and back along the road, no zig-zag


def test_time_window_decides_the_order():
    # the far stop closes at minute 30 and the middle one opens at 60: going near-to-far would reach the far stop at 70
    windows = [(0.0, 1440.0), (0.0, 1440.0), (60.0, 1440.0), (0.0, 30.0)]
    routes = solve(_input(4, windows=windows, cost_per_late_minute=1000.0), SECONDS)
    assert routes[0] == [3, 2, 1]


def test_capacity_splits_the_work_across_trucks():
    routes = solve(_input(5, vehicles=2, capacity=[2.0, 2.0]), SECONDS)
    assert routes is not None and all(len(r) <= 2 for r in routes)
    assert sorted(s for r in routes for s in r) == [1, 2, 3, 4]


def test_incompatible_goods_go_on_different_trucks():
    routes = solve(_input(3, vehicles=2, separate=[(1, 2)]), SECONDS)
    truck_of = {s: v for v, r in enumerate(routes) for s in r}
    assert truck_of[1] != truck_of[2]


def test_temperature_class_limits_which_truck_carries_a_stop():
    routes = solve(_input(3, vehicles=2, allowed={1: [1], 2: [1]}), SECONDS)
    assert routes[0] == [] and sorted(routes[1]) == [1, 2]


def test_a_collection_comes_before_its_drop_on_the_same_truck():
    # node 2 is collected (goods come on board) and dropped at node 1, which is nearer the depot
    load = [0.0, -1.0, 1.0]
    routes = solve(_input(3, vehicles=2, load=load, pairs=[(2, 1)]), SECONDS)
    route = next(r for r in routes if r)
    assert route.index(2) < route.index(1)


def test_a_stop_that_cannot_fit_is_left_out_instead_of_failing():
    routes = solve(_input(3, capacity=[1.0], drop_cost=10_000.0), SECONDS)
    assert routes is not None and len(routes[0]) == 1


def test_flexible_start_leaves_just_in_time_for_a_late_window():
    windows = [(0.0, 2880.0), (1380.0, 1440.0)]  # one stop, open 23:00–24:00, 10 minutes from the depot
    routes, leaves = solve_with_times(_input(2, windows=windows, flexible_start=True, start_minute=600.0, balance_per_minute=1.0), SECONDS)
    assert routes[0] == [1]
    assert 1300 <= leaves[0] <= 1380  # leaves in the evening, not at 10:00 to wait all day


def test_each_truck_starts_from_its_own_depot():
    # nodes 0 and 3 are depots 102 km apart; one stop sits a kilometre from each
    routes = solve(_input(4, vehicles=2, km=_road(0, 1, 101, 102), starts=[0, 3], load=[0.0, -1.0, -1.0, 0.0]), SECONDS)
    assert routes == [[1], [2]]


def test_shift_limit_spreads_work_over_trucks():
    # stops 10 km either side of the depot: one truck would work 40 minutes, the limit is 30
    routes = solve(_input(3, vehicles=2, km=_road(0, 10, -10), max_work_minutes=30.0), SECONDS)
    assert sorted(map(len, routes)) == [1, 1]
    assert solve(_input(3, vehicles=1, km=_road(0, 10, -10), max_work_minutes=30.0), SECONDS) is None  # and one truck cannot
