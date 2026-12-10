"""The day report, and filing each day in the history. Part of Service (see __init__.py)."""
import datetime as dt
import uuid


from .. import config, live, planner
from ..models import DeliveredLine, DaySummary, Problem, HistoryDay, HistoryDelivery, HistoryProblem, MissedDelivery, Reading, TruckLog, Signature, SummaryEvent, TruckLine
from ..planner import StoredPlan, hhmm

from .core import NotFound


class HistoryMixin:
    # ---------------- History
    def _archive(self, plan: StoredPlan, new_day: bool) -> None:
        """Files the day so far (or the finished day) in the history, with its signatures."""
        day = dt.date.fromisoformat(plan.date)
        hid = f"{plan.date}-{uuid.uuid4().hex[:6]}"
        label = f"{day:%a} {day.day} {day:%b} {day.year}" + ("" if new_day else f", until it was planned again at {hhmm(live.now_minute())}")
        self.store.put("history", hid, self._day_record(plan, hid, label, keep_signatures=True))
        if config.HISTORY_KEEP_DAYS > 0:  # days older than the keeping time go, with their signatures
            cutoff = (live.today() - dt.timedelta(days=config.HISTORY_KEEP_DAYS)).isoformat()
            self.store.delete_before("history", cutoff)
            self.store.delete_before("history-signatures", cutoff)

    def today_record(self) -> HistoryDay:
        """Today so far, in the same form as a filed day."""
        plan = self.stored_plan()
        day = dt.date.fromisoformat(plan.date)
        return self._day_record(plan, "today", f"Today, {day:%a} {day.day} {day:%b}, so far", keep_signatures=False)

    def _day_record(self, plan: StoredPlan, hid: str, label: str, keep_signatures: bool) -> HistoryDay:
        delivered = self.delivered()
        done = {(d.truck_id, d.order_id): d for d in delivered}
        rows, missing, missed = [], [], []
        for r in plan.routes:
            for s in r.stops:
                if s.kind != "drop":  # collections are part of their delivery
                    continue
                d = done.get((r.truck_id, s.key))
                if not d:
                    missing.append(f"{s.shop} ({', '.join(it.product for it in s.items)})")
                    missed.append(MissedDelivery(order_id=s.order_id, shop=s.shop, address=s.address, truck_id=r.truck_id, driver=r.driver,
                                                 window=f"{hhmm(s.window_from)} to {hhmm(s.window_until)}", products=[it.product for it in s.items]))
                    continue
                rec = d.record
                lines = [DeliveredLine.model_validate(x) for x in rec.get("delivered", [])]
                rows.append(HistoryDelivery(order_id=s.order_id, shop=s.shop, address=s.address, truck_id=r.truck_id, driver=r.driver, time=d.time,
                                            window=f"{hhmm(s.window_from)} to {hhmm(s.window_until)}", late=planner.minute_of(d.time) > s.window_until,
                                            lines=lines, received_by=rec.get("receivedBy", ""), damaged=bool(rec.get("damaged")), signed=bool(rec.get("signed"))))
                sig = self.store.get("signatures", f"{r.truck_id}:{s.order_id}", Signature) if keep_signatures else None
                if sig:
                    self.store.put("history-signatures", f"{hid}:{r.truck_id}:{s.order_id}", sig)
        problems = []
        for p in self.store.all("problems", Problem):
            chosen = next((o.name for o in p.options if o.id == p.chosen_option_id), None)
            problems.append(HistoryProblem(time=p.raised_at, title=p.title, outcome=f"Chose “{chosen}”" if chosen else "Noted" if not p.options else "No choice was made"))
        ambient, now = self.ambient(plan), live.now_minute()
        km = sum(planner.schedule(r, self.store, ambient, now, self._progress(r, delivered)).km for r in plan.routes)
        cost = sum(planner.expected_cost(r, self.store, ambient, self._progress(r, delivered)) for r in plan.routes) if planner.rates(self.store).priced else None
        logs = []
        for r in plan.routes:
            limit = planner.alarm_limit(r.truck_type, [it for s in r.stops if s.kind == "drop" for it in s.items])
            logs.append(TruckLog(truck_id=r.truck_id, driver=r.driver, set_temp=planner.route_set_point(r), max_temp=limit,
                                 readings=[Reading(time=hhmm(m), temp_c=c, too_warm=c > limit) for m, c in r.readings]))
        return HistoryDay(id=hid, date=plan.date, label=label, delivered=sorted(rows, key=lambda x: x.time), not_delivered=missing, missed=missed, temperatures=logs,
                          problems=sorted(problems, key=lambda x: x.time), km=round(km, 1), cost=round(cost) if cost is not None else None)

    def history(self, limit: int = 10, before: str | None = None, search: str | None = None, until: dt.date | None = None) -> list[HistoryDay]:
        """Filed days, newest first, a few at a time: only the days asked for are read, so the screen stays quick however
        long the history grows. `before`: the id of the last day already shown; `until`: the newest date wanted;
        `search`: only days that mention it (a shop, product, truck, driver or receiver)."""
        self.stored_plan()  # a new day files yesterday first
        cursor = before
        if until is not None:
            # Ids start with the date: everything on `until` sorts below the next day's date. (Not "date~": a database
            # sorting by language rules ignores punctuation, so only letters and digits may decide the order.)
            day_end = (until + dt.timedelta(days=1)).isoformat()
            cursor = min(cursor, day_end) if cursor else day_end
        return self.store.page("history", HistoryDay, limit, before=cursor, contains=(search or "").strip() or None)

    def history_signature(self, history_id: str, truck_id: str, order_id: str) -> Signature:
        sig = self.store.get("history-signatures", f"{history_id}:{truck_id}:{order_id}", Signature)
        if not sig:
            raise NotFound("No signature for this delivery")
        return sig

    # ---------------- The day
    def add_event(self, time: str, title: str, detail: str) -> None:
        self.store.put("events", uuid.uuid4().hex[:8], SummaryEvent(time=time, title=title, detail=detail))

    def summary(self) -> DaySummary:
        plan = self.stored_plan()
        ambient, now = self.ambient(plan), live.now_minute()
        all_done = self.delivered()
        delivered = {(d.truck_id, d.order_id): d for d in all_done}
        total = done = on_time = fresh = 0
        lines = []
        scheds = []
        for r in plan.routes:
            progress = self._progress(r, all_done)
            sched = planner.schedule(r, self.store, ambient, now, progress)
            scheds.append(planner.expected_schedule(r, self.store, ambient, progress))
            status = live.status_of(r, sched, {o for t, o in delivered if t == r.truck_id}, now)
            n_done = 0
            for s, qs in zip(r.stops, sched.qualities):
                if s.kind != "drop":
                    continue
                total += 1
                d = delivered.get((r.truck_id, s.key))
                if d:
                    n_done += 1
                    on_time += planner.minute_of(d.time) <= s.window_until
                    fresh += min(qs) >= config.OK_QUALITY
            done += n_done
            extra = {"Broken down": " · broke down", "Cooling failed": " · cooling failed"}.get(status, "")
            lines.append(TruckLine(id=r.truck_id, text=f"{n_done} of {sum(s.kind == 'drop' for s in r.stops)} delivered · {sched.km:.0f} km{extra}"))
        km, late, lost = sum(x.km for x in scheds), round(sum(x.late_minutes for x in scheds)), live.lost_pct(scheds)
        if planner.rates(self.store).priced:
            cost: float | None = round(sum(x.cost for x in scheds))
            diff = cost - plan.planned_cost
            note = "Running cost, lateness and lost freshness. " + ("Same as planned" if abs(diff) < 1 else f"₹{abs(round(diff)):,} {'more' if diff > 0 else 'less'} than planned")
        else:
            cost, note = None, f"{km:.0f} km · {late} min late in all · {lost:g}% freshness lost"
        events = sorted(self.store.all("events", SummaryEvent), key=lambda e: e.time)
        return DaySummary(delivered=f"{done} of {total}", on_time=f"{on_time} of {done}", fresh=f"{fresh} of {done}", cost=cost, cost_note=note,
                          km=round(km, 1), late_minutes=late, freshness_lost_pct=lost, events=events, trucks=lines)
