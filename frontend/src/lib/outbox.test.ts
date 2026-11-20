// @vitest-environment happy-dom
import { beforeEach, describe, expect, it, vi } from "vitest";

/** A server that is unreachable until `online` is set, and counts what it received. */
function fakeServer() {
  const got: { key: string; body: Record<string, unknown> }[] = [];
  const server = { online: false, got, reply: (_body: Record<string, unknown>) => new Response(null, { status: 204 }) };
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init: RequestInit) => {
    if (!server.online) throw new TypeError("Failed to fetch");
    const body = JSON.parse(String(init.body)) as Record<string, unknown>;
    got.push({ key: (init.headers as Record<string, string>)["Idempotency-Key"], body });
    return server.reply(body);
  }));
  return server;
}

async function freshOutbox() {
  vi.resetModules();
  localStorage.clear();
  return import("./outbox");
}

describe("outbox", () => {
  beforeEach(() => vi.unstubAllGlobals());

  it("keeps changes without signal and sends them, in order, once there is", async () => {
    const server = fakeServer();
    const outbox = await freshOutbox();
    const first = await outbox.submit({ truck: "C-01", kind: "loading", label: "Loading", path: "/driver/C-01/loading", body: { doorSeconds: 60, stopsLoaded: 2 } });
    const second = await outbox.submit({ truck: "C-01", kind: "delivery", label: "Delivery to A", orderId: "o1", path: "/driver/C-01/deliveries", body: {} });
    expect(first.sent).toBe(false);
    expect(second.sent).toBe(false);
    expect(JSON.parse(localStorage.getItem("coldchain-outbox")!)).toHaveLength(2);  // survives closing the app
    server.online = true;
    await outbox.flush();
    expect(server.got.map((g) => g.body.doorSeconds ?? "delivery")).toEqual([60, "delivery"]);
    expect(server.got[0].body.at).toMatch(/^\d{2}:\d{2}$/);  // the time it happened on the phone
    expect(new Set(server.got.map((g) => g.key)).size).toBe(2);
    expect(JSON.parse(localStorage.getItem("coldchain-outbox")!)).toHaveLength(0);
  });

  it("gives the answer when sent at once, and reports a refusal", async () => {
    const server = fakeServer();
    server.online = true;
    server.reply = (body) => body.tempC === 99
      ? new Response(JSON.stringify({ detail: "Temperature must be at most 40." }), { status: 422 })
      : new Response(JSON.stringify({ tooWarm: false, problem: null }), { status: 200 });
    const outbox = await freshOutbox();
    const ok = await outbox.submit<{ tooWarm: boolean }>({ truck: "C-01", kind: "temperature", label: "t", path: "/x", body: { tempC: 3 } });
    expect(ok).toEqual({ sent: true, data: { tooWarm: false, problem: null } });
    await expect(outbox.submit({ truck: "C-01", kind: "temperature", label: "t", path: "/x", body: { tempC: 99 } })).rejects.toThrow("at most 40");
  });

  it("treats 'already delivered' after a lost answer as done", async () => {
    const server = fakeServer();
    server.online = true;
    server.reply = () => new Response(JSON.stringify({ detail: "Fresh Mart has already been delivered." }), { status: 409 });
    const outbox = await freshOutbox();
    expect((await outbox.submit({ truck: "C-01", kind: "delivery", label: "d", path: "/x", body: {} })).sent).toBe(true);
  });
});
