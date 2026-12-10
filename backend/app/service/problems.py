"""Problems on the road: reports, recovery options and the office's choice. Part of Service (see __init__.py)."""
import uuid
from typing import Optional


from .. import config, live, planner, replan
from ..models import Choice, Problem, ProblemKind
from ..planner import StoredPlan, hhmm

from .core import Conflict, NotFound, TruckGps


class ProblemsMixin:
    # ---------------- Problems
    def problems(self) -> list[Problem]:
        # Only reads: it never starts planning, so the screens that ask for problems alongside the plan do not each set
        # off the same (slow) re-plan. Problems belong to today's plan; an older day's are filed when today's is made.
        plan, _ = self._load_plan()
        if plan is None or plan.date != live.today().isoformat():
            return []
        return self.store.all("problems", Problem, newest_first=True)

    def report_problem(self, truck_id: str, kind: ProblemKind, note: str = "", at: Optional[float] = None) -> Problem:
        plan = self.stored_plan()
        route = self._route(plan, truck_id)
        minute = at if at is not None else live.now_minute()
        ambient = self.ambient(plan)
        delivered = self.delivered()
        done_ids = {d.order_id for d in delivered if d.truck_id == route.truck_id}
        sched = planner.schedule(route, self.store, ambient, minute, self._progress(route, delivered))
        _, position, _ = live.geometry(sched, minute, self.store)
        gps = self.store.get("positions", route.truck_id, TruckGps)
        if gps and 0 <= minute - gps.fix.minute <= config.GPS_FRESH_MINUTES:  # the phone knows better than the plan where the truck is
            position = gps.fix.position
        if not [s for s in route.stops if s.key not in done_ids] and kind in ("cooling", "traffic", "cannot-deliver"):
            raise Conflict("Every delivery on this truck is already made, so there is nothing on board to report about.")
        sit = replan.Situation(route, [s for s in route.stops if s.key in done_ids], [s for s in route.stops if s.key not in done_ids], position, minute)
        title, summary = replan.title(kind, route.truck_id, position, len(sit.left))
        if kind == "cannot-deliver" and sit.left:
            first = sit.left[0]
            summary = summary.replace("hand over the goods at the next stop", f"collect the goods for {first.shop} at {first.address}" if first.kind == "collect" else f"hand over the goods at {first.shop}")
        if note:
            summary += f" Driver's note: {note}"
        spares = replan.free_spares(plan, self.trucks(), route.truck_type)
        color = config.ROUTE_COLORS[len(plan.routes) % len(config.ROUTE_COLORS)]
        if sit.left:
            options, stored = replan.evaluate(plan, sit, replan.candidates(kind, sit, spares, plan.depot, color, self.store, ambient), self.store, ambient)
        else:  # everything is delivered: nothing to re-plan, the report is only recorded for the office
            options, stored = [], []
            summary += " All deliveries were already made, so there is nothing to re-plan."
        problem = Problem(id=uuid.uuid4().hex[:8], truck_id=route.truck_id, kind=kind, title=title, summary=summary, raised_at=hhmm(minute), options=options)
        if kind == "breakdown" and not spares and sit.left:
            problem.summary += " No spare truck of this type is free."
        if sit.left:  # saved first: if another change clashes with it, nothing of this report is saved and the driver can send it again
            self._mark_on_route(plan, route, kind, sit)
        self.store.put("problems", problem.id, problem)
        for o, s in zip(options, stored):
            s.based_on = replan.shape(route)
            self.store.put("options", f"{problem.id}:{o.id}", s)
        if not options:  # nothing to decide; it goes straight into the day's record
            self.add_event(problem.raised_at, title, summary)
        return problem

    def _mark_on_route(self, plan: StoredPlan, route, kind: ProblemKind, sit) -> None:
        """Until someone decides, the plan shows what is happening: a broken truck stands still, a warm truck keeps driving,
        and a shop that could not take its goods moves to the end of the list, so the driver can carry on."""
        if kind == "breakdown":
            route.stops = sit.done + sit.left
            route.hold_position, route.hold_from, route.hold_until, route.hold_after = sit.position, sit.minute, None, len(sit.done)
        elif kind == "cooling":
            route.cooling_failed_minute, route.cooling_restored_minute = sit.minute, None
        elif kind == "traffic":
            route.slowdown_from, route.slowdown = sit.minute, config.TRAFFIC_SLOWDOWN
        elif kind == "cannot-deliver":
            stuck, rest = replan.stuck_and_rest(sit)
            route.stops = sit.done + rest + stuck
            planner.set_etas(route, planner.schedule(route, self.store, self.ambient(plan)))
        else:
            return
        self._save_plan(plan)

    def choose(self, problem_id: str, choice: Choice) -> Problem:
        plan = self.stored_plan()
        problem = self.store.get("problems", problem_id, Problem)
        if not problem:
            raise NotFound(f"No problem {problem_id}")
        if problem.chosen_option_id:
            raise Conflict("A choice was already made for this problem")
        option = next((o for o in problem.options if o.id == choice.option_id), None)
        routes = self.store.get("options", f"{problem_id}:{choice.option_id}", replan.OptionRoutes)
        if not option or not routes:
            raise NotFound(f"No option {choice.option_id}")
        # The option was worked out for the truck as it was when the problem was reported. It is applied only if that still holds.
        current = live.find_route(plan, routes.replace)
        why = None
        if current is None:
            why = f"truck {routes.replace} is no longer in today's plan"
        elif routes.based_on and replan.shape(current) != routes.based_on:
            why = f"truck {current.truck_id}'s stops or situation changed after this report"
        else:
            taken = next((r.truck_id for r in routes.routes if r.truck_id != routes.replace and live.find_route(plan, r.truck_id)), None)
            if taken:
                why = f"truck {taken} is already out on another route"
        if why or current is None:
            problem.options = []
            problem.summary += f" These options no longer apply: {why}. If it still matters, the driver can report it again."
            self.store.put("problems", problem.id, problem)
            raise Conflict(f"These options no longer apply: {why}. The report is kept as a note.")
        ambient = self.ambient(plan)
        for r in routes.routes:
            if r.truck_id == current.truck_id:  # what the driver sent after the report still counts
                r.readings = current.readings
                if r.cooling_failed_minute is not None and current.cooling_restored_minute is not None and current.cooling_restored_minute >= r.cooling_failed_minute:
                    r.cooling_restored_minute = current.cooling_restored_minute
            planner.set_etas(r, planner.schedule(r, self.store, ambient))
        i = plan.routes.index(current)
        plan.routes[i:i + 1] = routes.routes
        self._save_plan(plan)
        problem.chosen_option_id = option.id
        self.store.put("problems", problem.id, problem)
        worst = replan.worst_cost(problem.options)
        saved = (f" This saved about ₹{round(worst - option.estimated_cost):,} compared with the costliest choice."
                 if worst and option.estimated_cost is not None and worst > option.estimated_cost else "")
        self.add_event(problem.raised_at, problem.title, f"You chose “{option.name}”.{saved}")
        return problem
