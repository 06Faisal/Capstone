import type { Plan } from "@/api/types";
import { StaleNotice } from "./StaleNotice";
import { LinkButton, Notice, PageHeader } from "./ui";

/** Shown instead of a plan when there is nothing to plan yet: what to do next, and why orders were left out. */
export function NoPlan({ title, plan, orders, trucks, onChanged }: { title: string; plan: Plan; orders?: number; trucks?: number; onChanged?: () => void }) {
  const needTrucks = trucks === 0;
  const needOrders = orders === 0;
  return (
    <>
      <PageHeader title={title} subtitle={`${plan.date}, ${plan.depotName}`} />
      <div className="stack" style={{ maxWidth: 640 }}>
        <Notice>
          <b>There is no plan yet.</b>{" "}
          {needTrucks || needOrders
            ? `Add ${[needTrucks && "your trucks", needOrders && "today's orders"].filter(Boolean).join(" and ")}. The routes are then planned automatically.`
            : "A plan appears as soon as there are orders and at least one available truck of the right type."}
        </Notice>
        {onChanged && <StaleNotice plan={plan} onChanged={onChanged} />}
        {plan.unplanned.length > 0 && <Notice tone="warn"><b>Not planned.</b> {plan.unplanned.join(" ")}</Notice>}
        <div className="row">
          <LinkButton to="/trucks" variant={needTrucks ? "primary" : "secondary"}>Add trucks</LinkButton>
          <LinkButton to="/orders" variant={needTrucks ? "secondary" : "primary"}>Add orders</LinkButton>
        </div>
      </div>
    </>
  );
}
