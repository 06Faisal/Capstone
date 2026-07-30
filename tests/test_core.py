"""Tests for the parts that can silently corrupt every reported number.

Not a coverage exercise. Each test here guards a specific way the benchmark could
produce confident nonsense:

- encode/decode round-trip: if it breaks, routes mean something different going in
  than coming out and every metric is noise.
- penalty calibration: if penalties are too small, the annealer buys a cheaper
  energy by dropping customers and the QUBO "wins" by not doing the job.
- decay kinetics: if the shelf-life relationship is wrong, spoilage figures are
  fiction regardless of how good the routing is.
- metric agreement: both solvers must be scored by the same function.
- feasibility: checked by code that shares nothing with the solvers.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from coldchain.config import PRODUCTS  # noqa: E402
from coldchain.control.monitor import Thresholds, assess  # noqa: E402
from coldchain.data.disruption import NONE, Disruption, random_disruption  # noqa: E402
from coldchain.data.instance import Route, Solution  # noqa: E402
from coldchain.data.solomon import generate, load  # noqa: E402
from coldchain.evaluate.metrics import is_feasible, simulate  # noqa: E402
from coldchain.optimize.baseline import solve_baseline  # noqa: E402
from coldchain.optimize.encoding import Encoding  # noqa: E402
from coldchain.optimize.qubo import build, variable_report  # noqa: E402
from coldchain.optimize.solve import reoptimize, repair, solve  # noqa: E402
from coldchain.predict.decay import (  # noqa: E402
    Container,
    ambient_c,
    choose_setpoint,
    compatible,
    compatible_load,
    hours_until_floor,
    quality_at_constant_temp,
    rate_k,
    thermally_forbidden,
)
from coldchain.predict.urgency import urgency_scores  # noqa: E402


@pytest.fixture
def inst():
    return generate(n=12, kind="R", vehicles=3, seed=1)


# --------------------------------------------------------------------------- #
# encoding
# --------------------------------------------------------------------------- #

def test_round_trip_is_exact(inst):
    """The keystone test: a valid plan must survive encode then decode unchanged."""
    enc = Encoding(inst)
    ids = [c.id for c in inst.customers]
    routes = [
        Route(vehicle=0, stops=ids[0:4]),
        Route(vehicle=1, stops=ids[4:8]),
        Route(vehicle=2, stops=ids[8:12]),
    ]
    decoded, violations = enc.decode(enc.encode(routes))
    assert violations == []
    assert [r.stops for r in decoded] == [r.stops for r in routes]
    assert enc.round_trip_ok(routes)


def test_decode_reports_missing_and_duplicate(inst):
    """Infeasible samples must be described, not silently accepted."""
    enc = Encoding(inst)
    sample = {v: 0 for v in enc.all_vars()}
    sample[(0, 0, 0)] = 1
    sample[(0, 1, 0)] = 1  # same customer twice

    _, violations = enc.decode(sample)
    assert any("more than once" in v for v in violations)
    assert any("unserved" in v for v in violations)


def test_decode_ignores_slack_variables(inst):
    """Capacity slack bits share the sample but carry no routing meaning."""
    enc = Encoding(inst)
    sample = {v: 0 for v in enc.all_vars()}
    for k in range(inst.vehicles):
        for b in range(6):
            sample[("slack", k, b)] = 1
    routes, _ = enc.decode(sample)
    assert all(r.stops == [] for r in routes)


def test_encode_rejects_overlong_route(inst):
    """Silent truncation would let the round-trip test pass while losing stops."""
    enc = Encoding(inst)
    ids = [c.id for c in inst.customers]
    with pytest.raises(ValueError):
        enc.encode([Route(vehicle=0, stops=ids)])


# --------------------------------------------------------------------------- #
# QUBO
# --------------------------------------------------------------------------- #

def test_penalties_dominate_the_objective(inst):
    """No constraint violation may ever lower the energy."""
    qb = build(inst)
    assert qb.calibrated(), f"penalty {qb.penalty} <= max objective {qb.max_objective}"


@pytest.mark.parametrize("n,kind,seed", [(8, "R", 0), (12, "C", 3), (16, "RC", 7)])
def test_penalties_calibrated_across_instances(n, kind, seed):
    qb = build(generate(n=n, kind=kind, vehicles=3, seed=seed))
    assert qb.calibrated()


def test_pruning_never_strands_a_customer(inst):
    """Reduction may shrink the model but must not make the instance unsolvable."""
    qb = build(inst, prune=True)
    reachable = {i for (i, _, _) in qb.bqm.variables if isinstance(i, int)}
    assert reachable == set(range(inst.n))


def test_spoilage_term_changes_the_model(inst):
    """c_spoil=0 must reproduce a conventional routing QUBO, not the same model."""
    plain = build(inst, c_spoil=0.0)
    aware = build(inst, c_spoil=2.0)
    differing = [
        v for v in plain.bqm.variables
        if abs(plain.bqm.get_linear(v) - aware.bqm.get_linear(v)) > 1e-9
    ]
    assert differing, "spoilage weight had no effect on the objective"


def test_variable_report_is_consistent(inst):
    r = variable_report(build(inst))
    assert r["variables_built"] + r["pruned"] >= r["variables_full"] - r["vehicles"] * 6
    assert r["calibrated"] is True


# --------------------------------------------------------------------------- #
# spoilage kinetics
# --------------------------------------------------------------------------- #

def test_q10_rule_holds():
    """A 10 degree rise must multiply the rate by exactly q10."""
    for name, p in PRODUCTS.items():
        lo = rate_k(name, p.t_ref)
        hi = rate_k(name, p.t_ref + 10.0)
        assert hi / lo == pytest.approx(p.q10, rel=1e-9)


def test_shelf_life_is_consistent_with_rate():
    """Quality must reach zero exactly at the stated shelf life, at T_ref."""
    for name, p in PRODUCTS.items():
        assert quality_at_constant_temp(name, p.t_ref, p.shelf_life_h) == pytest.approx(0.0, abs=1e-9)
        assert quality_at_constant_temp(name, p.t_ref, 0.0) == pytest.approx(1.0)


def test_warmer_spoils_faster():
    for name, p in PRODUCTS.items():
        cold = quality_at_constant_temp(name, p.t_ref, 6.0)
        warm = quality_at_constant_temp(name, p.t_ref + 8.0, 6.0)
        assert warm < cold


def test_prior_age_reduces_quality():
    fresh = quality_at_constant_temp("berries", 4.0, 4.0, age_at_load_h=0.0)
    stale = quality_at_constant_temp("berries", 4.0, 4.0, age_at_load_h=20.0)
    assert stale < fresh


def test_container_holds_setpoint_then_drifts_when_reefer_fails():
    c = Container.start("dairy")
    for _ in range(20):
        c.step(0.25, ambient_c(14.0))
    assert c.temp_c == pytest.approx(PRODUCTS["dairy"].setpoint, abs=0.05)

    c.reefer_ok = False
    for _ in range(20):
        c.step(0.25, ambient_c(14.0))
    assert c.temp_c > PRODUCTS["dairy"].setpoint + 5.0


def test_door_opening_costs_more_in_the_heat():
    """The dispatch hour is a physical decision, not a label."""
    cool = Container.start("berries")
    hot = Container.start("berries")
    cool.open_doors(18.0)
    hot.open_doors(45.0)
    assert hot.temp_c > cool.temp_c


def test_reefer_loses_ground_beyond_its_pulldown_capacity():
    c = Container.start("meat")  # setpoint 0 C
    for _ in range(40):
        c.step(0.25, 52.0)
    assert c.temp_c > c.setpoint_c, "unit held setpoint against a 52 C gap"


def test_hotter_day_and_later_shift_both_raise_spoilage():
    """The whole argument for scheduling by spoilage risk depends on this."""
    from coldchain.data.weather import synthetic_profile

    def loss(high, start):
        inst = generate(
            n=14, kind="C", vehicles=3, seed=1,
            dispatch_hour=start, ambient=synthetic_profile(high),
        )
        return simulate(inst, solve_baseline(inst, variant="cost", time_limit_s=2)).spoilage_rate

    assert loss(42.0, 13.0) > loss(42.0, 5.0), "midday shift spoiled no more than dawn"
    assert loss(42.0, 13.0) > loss(18.0, 13.0), "hot day spoiled no more than mild day"


def test_weather_falls_back_without_network():
    """Nothing may break because a website is down."""
    from coldchain.data import weather

    profile, source = weather.fetch_profile(0.0, 0.0, use_cache=False)
    assert len(profile) == 24
    assert source in {"open-meteo", "fallback"}
    assert weather.describe(profile)["high_c"] >= weather.describe(profile)["low_c"]


def test_product_mix_selects_the_right_catalogue():
    from coldchain.data.solomon import PRODUCT_MIXES

    for mix, allowed in PRODUCT_MIXES.items():
        inst = generate(n=20, seed=2, product_mix=mix)
        assert {c.product for c in inst.customers} <= set(allowed)


def test_ambient_profile_overrides_fallback_curve():
    profile = [10.0] * 24
    assert ambient_c(3.0, profile) == pytest.approx(10.0)
    assert ambient_c(3.0) != pytest.approx(10.0)


def test_urgency_is_normalised(inst):
    scores = urgency_scores(inst)
    assert set(scores) == {c.id for c in inst.customers}
    assert min(scores.values()) == pytest.approx(0.0)
    assert max(scores.values()) == pytest.approx(1.0)


# --------------------------------------------------------------------------- #
# simulation and metrics
# --------------------------------------------------------------------------- #

def test_unserved_cargo_counts_as_total_loss(inst):
    """Otherwise dropping the most perishable stops would look like an improvement."""
    ids = [c.id for c in inst.customers]
    full = Solution(routes=[Route(0, ids[:6]), Route(1, ids[6:]), Route(2, [])], solver="t")
    partial = Solution(routes=[Route(0, ids[:6]), Route(1, []), Route(2, [])], solver="t")

    assert simulate(inst, partial).spoilage_rate > simulate(inst, full).spoilage_rate


def test_disruption_never_improves_a_fixed_plan(inst):
    """Same plan, worse conditions: cost must not fall."""
    sol = solve_baseline(inst, variant="cost", time_limit_s=2)
    clean = simulate(inst, sol)
    for kind in ("traffic", "zone", "reefer", "delays"):
        hit = simulate(inst, sol, random_disruption(inst, seed=3, kind=kind))
        assert hit.total_cost >= clean.total_cost - 1e-6, kind


def test_reefer_failure_raises_delivered_temperature(inst):
    sol = solve_baseline(inst, variant="cost", time_limit_s=2)
    clean = simulate(inst, sol)
    failed = simulate(inst, sol, Disruption(onset_h=0.0, reefer_failed={0}, label="t"))

    clean_v0 = [s.temp_c for s in clean.stops if s.vehicle == 0]
    failed_v0 = [s.temp_c for s in failed.stops if s.vehicle == 0]
    assert failed_v0 and max(failed_v0) > max(clean_v0)


def test_feasibility_checker_catches_duplicates(inst):
    ids = [c.id for c in inst.customers]
    bad = Solution(routes=[Route(0, ids), Route(1, ids[:1])], solver="t")
    ok, problems = is_feasible(inst, bad)
    assert not ok and any("duplicated" in p for p in problems)


def test_feasibility_checker_catches_overload(inst):
    ids = [c.id for c in inst.customers]
    overloaded = Solution(routes=[Route(0, ids), Route(1, []), Route(2, [])], solver="t")
    ok, problems = is_feasible(inst, overloaded)
    assert not ok and any("capacity" in p for p in problems)


def test_solvers_are_scored_by_the_same_function(inst):
    """The comparison is only meaningful if one function judges both."""
    qubo, _, _ = solve(inst, reads=30, sweeps=600, rounds=1)
    classical = solve_baseline(inst, variant="cost", time_limit_s=2)
    for sol in (qubo, classical):
        ev = simulate(inst, sol)
        assert ev.cargo_value == pytest.approx(
            sum(c.demand * PRODUCTS[c.product].unit_value for c in inst.customers)
        )
        assert 0.0 <= ev.spoilage_rate <= 1.0


# --------------------------------------------------------------------------- #
# solving
# --------------------------------------------------------------------------- #

def test_repair_produces_a_complete_plan(inst):
    """Cheapest insertion must leave every customer served exactly once."""
    routes, changed = repair(inst, [Route(0, [inst.customers[0].id]), Route(1, []), Route(2, [])])
    assert changed
    served = [c for r in routes for c in r.stops]
    assert sorted(served) == sorted(c.id for c in inst.customers)


def test_solve_returns_a_complete_feasible_plan(inst):
    sol, stats, _ = solve(inst, reads=40, sweeps=800, rounds=2)
    ok, problems = is_feasible(inst, sol)
    assert ok, problems
    assert stats.variables > 0


def test_refinement_rounds_do_not_hurt(inst):
    """Extra rounds may not help every instance, but must never be worse:
    `solve` keeps the best round, so more rounds can only widen the search."""
    one, _, _ = solve(inst, reads=40, sweeps=800, rounds=1, seed=11)
    three, _, _ = solve(inst, reads=40, sweeps=800, rounds=3, seed=11)
    assert simulate(inst, three).total_cost <= simulate(inst, one).total_cost + 1e-6


def test_baseline_variants_both_serve_everyone(inst):
    for variant in ("cost", "spoilage"):
        sol = solve_baseline(inst, variant=variant, time_limit_s=2)
        ok, problems = is_feasible(inst, sol)
        assert ok, (variant, problems)


def test_reoptimization_never_commits_a_worse_plan(inst):
    """A dispatcher does not tear up a working plan for a worse one."""
    sol, _, _ = solve(inst, reads=40, sweeps=800, rounds=1)
    done = {r.stops[0] for r in sol.routes if r.stops}

    for kind in ("traffic", "breakdown", "reefer"):
        dis = random_disruption(inst, seed=4, kind=kind)
        new, _ = reoptimize(inst, sol, dis, completed=done, reads=40, sweeps=600)
        before = simulate(inst, sol, dis).total_cost
        after = simulate(inst, new, dis).total_cost
        assert after <= before + 1e-6, kind


def test_reoptimization_returns_a_full_day_plan(inst):
    """Not just the tail: completed stops must still be in the returned plan."""
    sol, _, _ = solve(inst, reads=40, sweeps=800, rounds=1)
    done = {r.stops[0] for r in sol.routes if r.stops}
    dis = random_disruption(inst, seed=4, kind="breakdown")
    new, _ = reoptimize(inst, sol, dis, completed=done, reads=40, sweeps=600)
    assert done.issubset(set(new.served))


# --------------------------------------------------------------------------- #
# temperature constraints
# --------------------------------------------------------------------------- #

def test_incompatible_products_are_recognised():
    """Bananas suffer chilling injury below ~12 C; meat must ride near zero."""
    assert not compatible(["bananas", "meat"])
    assert not compatible(["bananas", "berries"])
    assert compatible(["dairy", "leafy_greens", "pharma"])
    assert compatible(["bananas"])
    assert compatible([])


def test_same_destination_pair_is_exempt_from_thermal_forbid():
    """Two incompatible lines at the same address share one arrival time, so
    there is no route-dependent exposure window to bound."""
    assert not thermally_forbidden("bananas", "destA", "dairy", "destA")


def test_cross_destination_pair_stays_forbidden():
    assert thermally_forbidden("bananas", "destA", "dairy", "destB")


def test_blank_dest_id_never_exempts():
    """Benchmark instances (data/solomon.py) leave dest_id at its default ''
    -- the relaxation must not silently activate there."""
    assert thermally_forbidden("bananas", "", "dairy", "")


def test_compatible_load_allows_mixed_bands_at_one_destination():
    cargo = [("bananas", "destA"), ("dairy", "destA"), ("meat", "destB")]
    # bananas/dairy share destA (exempt); dairy/meat and bananas/meat are
    # cross-destination and both genuinely incompatible -> load is illegal
    assert not compatible_load(cargo)
    assert compatible_load([("bananas", "destA"), ("dairy", "destA")])


def test_hours_until_floor_agrees_with_quality_at_constant_temp():
    hours = hours_until_floor("dairy", 13.0, floor=0.85)
    assert hours is not None
    q = quality_at_constant_temp("dairy", 13.0, hours)
    assert abs(q - 0.85) < 1e-6


def test_hours_until_floor_zero_when_budget_already_spent():
    hours = hours_until_floor("pharma", 5.0, floor=0.0, age_at_load_h=100000.0)
    assert hours == 0.0


def test_hours_until_floor_zero_when_already_past_floor_at_load():
    hours = hours_until_floor("berries", 20.0, floor=0.99, age_at_load_h=1000.0)
    assert hours == 0.0


def test_qubo_does_not_penalise_same_destination_clash():
    from coldchain.data.instance import Customer, Instance
    from coldchain.optimize.qubo import thermal_clash_count

    inst = Instance(
        name="t", depot=(0.0, 0.0), vehicles=1, capacity=100.0, horizon=10.0,
        customers=[
            Customer(id=1, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="bananas", dest_id="destA"),
            Customer(id=2, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="dairy", dest_id="destA"),
        ],
    )
    assert thermal_clash_count(inst) == 0


def test_qubo_still_penalises_cross_destination_clash():
    from coldchain.data.instance import Customer, Instance
    from coldchain.optimize.qubo import thermal_clash_count

    inst = Instance(
        name="t", depot=(0.0, 0.0), vehicles=1, capacity=100.0, horizon=10.0,
        customers=[
            Customer(id=1, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="bananas", dest_id="destA"),
            Customer(id=2, x=2.0, y=2.0, demand=10, ready=0, due=10, service=0.1,
                     product="dairy", dest_id="destB"),
        ],
    )
    assert thermal_clash_count(inst) == 1


def test_ortools_and_greedy_allow_same_destination_mix():
    """A third, farther customer at a different destination keeps greedy's
    per-vehicle round-robin cap (`ceil(n/vehicles)`) from artificially
    forcing a split between customers 1 and 2 for capacity-balancing reasons
    unrelated to compatibility -- with only 2 customers and 2 vehicles, that
    cap alone (not thermal compatibility) would force one-per-vehicle
    regardless of this relaxation, which would make the test pass or fail
    for the wrong reason."""
    from coldchain.data.instance import Customer, Instance
    from coldchain.optimize.baseline import nearest_neighbour, HAVE_ORTOOLS, solve_baseline

    inst = Instance(
        name="t", depot=(0.0, 0.0), vehicles=2, capacity=100.0, horizon=10.0,
        customers=[
            Customer(id=1, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="bananas", dest_id="destA"),
            Customer(id=2, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="dairy", dest_id="destA"),
            Customer(id=3, x=5.0, y=5.0, demand=10, ready=0, due=10, service=0.1,
                     product="dairy", dest_id="destB"),
        ],
    )
    greedy = nearest_neighbour(inst, variant="cost")
    vehicle_of = {cid: r.vehicle for r in greedy.routes for cid in r.stops}
    assert vehicle_of.get(1) == vehicle_of.get(2), "greedy must be allowed to merge same-destination lines"

    if HAVE_ORTOOLS:
        sol = solve_baseline(inst, variant="cost", time_limit_s=2)
        vehicle_of2 = {cid: r.vehicle for r in sol.routes for cid in r.stops}
        assert vehicle_of2.get(1) == vehicle_of2.get(2)


def test_repair_does_not_evict_same_destination_mix():
    from coldchain.data.instance import Customer, Instance, Route
    from coldchain.optimize.solve import repair

    inst = Instance(
        name="t", depot=(0.0, 0.0), vehicles=2, capacity=100.0, horizon=10.0,
        customers=[
            Customer(id=1, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="bananas", dest_id="destA"),
            Customer(id=2, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="dairy", dest_id="destA"),
        ],
    )
    routes = [Route(vehicle=0, stops=[1, 2]), Route(vehicle=1, stops=[])]
    cleaned, changed = repair(inst, routes)
    vehicle_of = {cid: r.vehicle for r in cleaned for cid in r.stops}
    assert vehicle_of[1] == vehicle_of[2], "same-destination mix must not be split by repair"


def test_stop_result_carries_deadline_for_off_setpoint_item():
    from coldchain.data.instance import Customer, Instance, Route, Solution
    from coldchain.evaluate.metrics import simulate

    inst = Instance(
        name="t", depot=(0.0, 0.0), vehicles=1, capacity=100.0, horizon=10.0,
        customers=[
            Customer(id=1, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="bananas", dest_id="destA"),
            Customer(id=2, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="dairy", dest_id="destA"),
        ],
    )
    sol = Solution(routes=[Route(vehicle=0, stops=[1, 2])], solver="t")
    ev = simulate(inst, sol)
    off_setpoint_count = sum(1 for s in ev.stops if s.deadline_h is not None)
    assert off_setpoint_count >= 1


def test_stop_result_has_no_deadline_when_on_setpoint():
    from coldchain.data.instance import Customer, Instance, Route, Solution
    from coldchain.evaluate.metrics import simulate

    inst = Instance(
        name="t", depot=(0.0, 0.0), vehicles=1, capacity=100.0, horizon=10.0,
        customers=[
            Customer(id=1, x=1.0, y=1.0, demand=10, ready=0, due=10, service=0.1,
                     product="dairy", dest_id="destA"),
        ],
    )
    sol = Solution(routes=[Route(vehicle=0, stops=[1])], solver="t")
    ev = simulate(inst, sol)
    assert ev.stops[0].deadline_h is None


def test_cold_damages_products_below_their_band():
    """Cold is not simply slower spoilage -- that mistake makes the coldest truck
    look safest, which is the error the chilling term exists to prevent."""
    at_band = rate_k("bananas", 13.0)
    too_cold = rate_k("bananas", 2.0)
    assert too_cold > at_band


def test_setpoint_is_coldest_legal_temperature_for_a_valid_load():
    sp, ok = choose_setpoint(["dairy", "leafy_greens"])
    assert ok
    assert sp == max(PRODUCTS[p].temp_min for p in ("dairy", "leafy_greens"))


def test_conflicting_load_is_flagged_not_hidden():
    sp, ok = choose_setpoint(["bananas", "meat"])
    assert not ok
    assert PRODUCTS["meat"].temp_min <= sp <= PRODUCTS["bananas"].temp_max


def test_solvers_do_not_build_thermally_illegal_loads():
    """Both the QUBO and the classical baseline must respect co-loading."""
    inst = generate(n=16, kind="C", vehicles=3, seed=3, product_mix="mixed")
    by_id = {c.id: c for c in inst.customers}

    plans = {
        "qubo": solve(inst, reads=60, sweeps=1200, rounds=2)[0],
        "ortools": solve_baseline(inst, variant="cost", time_limit_s=4),
    }
    for name, sol in plans.items():
        for r in sol.routes:
            products = [by_id[c].product for c in r.stops]
            assert compatible(products), f"{name} loaded {sorted(set(products))} together"


def test_thermal_conflict_is_reported_when_one_is_forced():
    """A hand-built illegal load must be caught by the metric, not smoothed over."""
    inst = generate(n=16, kind="C", vehicles=3, seed=3, product_mix="mixed")
    by_p = {}
    for c in inst.customers:
        by_p.setdefault(c.product, []).append(c.id)
    if "bananas" not in by_p or "meat" not in by_p:
        pytest.skip("instance lacks an incompatible pair")

    forced = [by_p["bananas"][0], by_p["meat"][0]]
    rest = [c.id for c in inst.customers if c.id not in forced]
    sol = Solution(routes=[Route(0, forced), Route(1, rest), Route(2, [])], solver="t")

    ev = simulate(inst, sol)
    assert any("incompatible" in v for v in ev.violations)
    assert ev.routes[0].thermal_conflict


# --------------------------------------------------------------------------- #
# monitoring: deciding when to re-plan
# --------------------------------------------------------------------------- #

def test_monitor_stays_quiet_when_nothing_changed(inst):
    sol, _, _ = solve(inst, reads=40, sweeps=800, rounds=1)
    verdict = assess(inst, sol, NONE)
    assert not verdict.replan
    assert verdict.severity == "none"
    assert verdict.reasons == []


def test_monitor_escalates_on_a_breakdown(inst):
    """Stranded cargo is the clearest possible case for re-planning."""
    sol, _, _ = solve(inst, reads=40, sweeps=800, rounds=1)
    dis = random_disruption(inst, seed=7, kind="breakdown")
    verdict = assess(inst, sol, dis)
    assert verdict.replan and verdict.severity == "act"
    assert verdict.reasons


def test_monitor_names_the_shipments_at_risk(inst):
    """A reason a dispatcher can act on beats a percentage."""
    sol, _, _ = solve(inst, reads=40, sweeps=800, rounds=1)
    dis = Disruption(onset_h=0.0, traffic_factor=2.5, label="gridlock")
    verdict = assess(inst, sol, dis)
    if verdict.at_risk:
        assert any(str(verdict.at_risk[0]) in r for r in verdict.reasons)


def test_monitor_thresholds_are_adjustable(inst):
    """A depot that tolerates more should be alerted less."""
    sol, _, _ = solve(inst, reads=40, sweeps=800, rounds=1)
    dis = random_disruption(inst, seed=7, kind="traffic")
    strict = assess(inst, sol, dis, Thresholds(cost_pct=0.1, late_hours=0.01))
    lax = assess(inst, sol, dis, Thresholds(cost_pct=500.0, late_hours=500.0,
                                            spoilage_points=100.0, urgent_at_risk=99,
                                            horizon_overrun_h=100.0))
    assert len(strict.reasons) >= len(lax.reasons)


# --------------------------------------------------------------------------- #
# data loading
# --------------------------------------------------------------------------- #

def test_generated_instances_have_reachable_windows():
    """A window opening before the truck could possibly arrive is unsatisfiable."""
    for seed in range(5):
        inst = generate(n=15, kind="R", seed=seed)
        for i, c in enumerate(inst.customers, start=1):
            assert c.due > c.ready
            assert c.ready + 1e-9 >= inst.travel(0, i)
            assert c.due <= inst.horizon


def test_solomon_parser_reads_standard_format(tmp_path):
    text = """R101

VEHICLE
NUMBER     CAPACITY
  25         200

CUSTOMER
CUST NO.  XCOORD.   YCOORD.    DEMAND   READY TIME  DUE DATE   SERVICE TIME
    0      35.00     35.00      0.00      0.00     230.00       0.00
    1      41.00     49.00     10.00    161.00     171.00      10.00
    2      35.00     17.00      7.00     50.00      60.00      10.00
"""
    path = tmp_path / "R101.txt"
    path.write_text(text)
    inst = load(path)

    assert inst.name == "R101"
    assert inst.vehicles == 25 and inst.capacity == 200
    assert inst.n == 2 and inst.depot == (35.0, 35.0)
    # 230 abstract units rescale to a 10 hour day
    assert inst.horizon == pytest.approx(10.0)
    assert inst.customers[0].ready == pytest.approx(161.0 * 10.0 / 230.0)
