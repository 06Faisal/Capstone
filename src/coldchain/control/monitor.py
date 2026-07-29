"""Decides *when* the plan on the road is no longer worth following.

This is the missing half of "real-time decision support". Re-optimizing is cheap but
not free, and a dispatcher who re-plans on every traffic wobble loses the crews'
trust and the day's structure. So a disruption alone is not a trigger: the question
is whether the plan's *projected outcome* has degraded past a threshold that a
re-plan could plausibly recover.

Thresholds are stated in operational units a depot manager can argue with -- money,
percentage points of cargo, hours late -- not in solver quantities. Each returns a
sentence naming what breached, because an alert nobody understands gets ignored.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..data.disruption import NONE, Disruption
from ..data.instance import Instance, Solution
from ..evaluate.metrics import Evaluation, simulate
from ..predict.urgency import urgency_scores


@dataclass
class Thresholds:
    """When a plan stops being worth following."""

    spoilage_points: float = 1.0
    """Extra percentage points of cargo value at risk versus the dispatched plan."""

    cost_pct: float = 5.0
    """Percentage cost overrun versus the dispatched plan."""

    late_hours: float = 1.0
    """Additional accumulated lateness across all stops."""

    urgent_at_risk: int = 1
    """Number of high-urgency shipments newly projected to miss their window."""

    urgency_cutoff: float = 0.65
    """What counts as a high-urgency shipment, on the normalised 0-1 scale."""

    horizon_overrun_h: float = 0.25
    """Projected time past depot close, summed over vehicles."""


@dataclass
class Assessment:
    """The monitor's verdict on the plan currently being driven."""

    replan: bool
    reasons: list[str] = field(default_factory=list)
    severity: str = "none"
    """none | watch | act"""
    at_risk: list[int] = field(default_factory=list)
    """Urgent shipments now projected to miss their window."""
    projected: dict = field(default_factory=dict)
    baseline: dict = field(default_factory=dict)

    def summary(self) -> dict:
        return {
            "replan": self.replan,
            "severity": self.severity,
            "reasons": self.reasons,
            "at_risk": self.at_risk,
            "projected": self.projected,
            "baseline": self.baseline,
        }


def assess(
    instance: Instance,
    plan: Solution,
    disruption: Disruption = NONE,
    thresholds: Thresholds | None = None,
    dispatched: Evaluation | None = None,
) -> Assessment:
    """Compare the plan's projected outcome now against its outcome as dispatched.

    `dispatched` is the evaluation made when the plan was committed. Passing it keeps
    the comparison honest: the question is how far conditions have moved the plan
    from what was promised, not how the plan scores in the abstract.
    """
    t = thresholds or Thresholds()
    before = dispatched or simulate(instance, plan)
    after = simulate(instance, plan, disruption)

    reasons: list[str] = []

    spoil_delta = 100 * (after.spoilage_rate - before.spoilage_rate)
    if spoil_delta >= t.spoilage_points:
        reasons.append(
            f"projected spoilage up {spoil_delta:.1f} points "
            f"({100 * before.spoilage_rate:.1f}% to {100 * after.spoilage_rate:.1f}%)"
        )

    if before.total_cost > 0:
        cost_delta = 100 * (after.total_cost - before.total_cost) / before.total_cost
        if cost_delta >= t.cost_pct:
            reasons.append(f"projected cost up {cost_delta:.1f}%")

    late_delta = after.late_hours - before.late_hours
    if late_delta >= t.late_hours:
        reasons.append(f"{late_delta:.1f} more hours of lateness across the round")

    # Which urgent shipments have newly slipped. This is the reason a dispatcher
    # actually acts on -- "the pharma drop will miss its window" beats a percentage.
    urgency = urgency_scores(instance)
    was_late = {s.customer for s in before.stops if s.late_h > 1e-6}
    at_risk = sorted(
        s.customer
        for s in after.stops
        if s.late_h > 1e-6
        and s.customer not in was_late
        and urgency.get(s.customer, 0.0) >= t.urgency_cutoff
    )
    # cargo stranded by a breakdown is at risk in the most literal sense
    at_risk += [c for c in after.unserved if c not in before.unserved]
    at_risk = sorted(set(at_risk))

    if len(at_risk) >= t.urgent_at_risk:
        reasons.append(
            f"{len(at_risk)} urgent shipment{'s' if len(at_risk) != 1 else ''} "
            f"now projected to miss: {at_risk}"
        )

    overrun = sum(
        max(0.0, r.finish_h - instance.horizon) for r in after.routes
    ) - sum(max(0.0, r.finish_h - instance.horizon) for r in before.routes)
    if overrun >= t.horizon_overrun_h:
        reasons.append(f"{overrun:.1f} h past depot close across the fleet")

    if after.unserved and not before.unserved:
        n = len(after.unserved)
        reasons.append(f"{n} stop{'s' if n != 1 else ''} can no longer be reached")

    severity = "none"
    if reasons:
        severity = "act" if (at_risk or after.unserved or len(reasons) >= 2) else "watch"

    return Assessment(
        replan=severity == "act",
        reasons=reasons,
        severity=severity,
        at_risk=at_risk,
        projected=after.summary(),
        baseline=before.summary(),
    )
