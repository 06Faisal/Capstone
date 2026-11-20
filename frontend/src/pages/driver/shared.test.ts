// @vitest-environment happy-dom
import { describe, expect, it } from "vitest";
import type { Route } from "@/api/types";
import type { Job } from "@/lib/outbox";
import { withPending } from "./shared";

const stop = (stopId: string, status: "done" | "next" | "later") => ({ number: 0, stopId, orderId: stopId, kind: "drop", shop: stopId, status, deliveredAt: null }) as unknown as Route["stops"][number];
const route = { truckId: "C-01", loadedAt: null, stops: [stop("a", "next"), stop("b", "later"), stop("c", "later")] } as unknown as Route;

describe("withPending", () => {
  it("counts a delivery still on the phone as done and moves on to the next stop", () => {
    const jobs: Job[] = [
      { id: "1", truck: "C-01", kind: "loading", label: "", path: "", body: { at: "06:10" } },
      { id: "2", truck: "C-01", kind: "delivery", label: "", path: "", stopId: "a", body: { at: "07:05" } },
    ];
    const r = withPending(route, jobs);
    expect(r.stops.map((s) => s.status)).toEqual(["done", "next", "later"]);
    expect(r.stops[0].deliveredAt).toBe("07:05");
    expect(r.loadedAt).toBe("06:10");
  });

  it("ignores other trucks' changes", () => {
    expect(withPending(route, [{ id: "1", truck: "C-02", kind: "delivery", label: "", path: "", stopId: "a", body: {} }])).toBe(route);
  });
});
