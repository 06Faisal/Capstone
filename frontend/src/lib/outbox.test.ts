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
    const second = await outbox.submit({ truck: "C-01", kind: "delivery", label: "Delivery to A", stopId: "o1", path: "/driver/C-01/deliveries", body: {} });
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

  it("still sends after a check with nothing waiting (the phone coming back online, the app shown again)", async () => {
    const server = fakeServer();
    server.online = true;
    const outbox = await freshOutbox();
    await outbox.flush();  // what the 'online' and 'visibilitychange' events do, here with an empty outbox
    const sent = await outbox.submit({ truck: "C-01", kind: "temperature", label: "t", path: "/x", body: { tempC: 3 } });
    expect(sent.sent).toBe(true);
    expect(server.got).toHaveLength(1);
  });

  it("keeps another truck's changes until that truck signs in again on the phone", async () => {
    const server = fakeServer();
    const outbox = await freshOutbox();
    outbox.setOutboxSender("C-01");
    await outbox.submit({ truck: "C-01", kind: "temperature", label: "t", path: "/driver/C-01/temperature", body: { tempC: 3 } });
    outbox.setOutboxSender("C-02");  // C-01's driver signed out without signal; C-02's driver signed in
    server.online = true;
    await outbox.submit({ truck: "C-02", kind: "temperature", label: "t", path: "/driver/C-02/temperature", body: { tempC: 4 } });
    expect(server.got.map((g) => g.body.tempC)).toEqual([4]);  // C-01's reading is not sent with C-02's sign-in
    expect(outbox.waitingFor("C-01")).toBe(1);
    outbox.setOutboxSender("C-01");
    await outbox.flush();
    expect(server.got.map((g) => g.body.tempC)).toEqual([4, 3]);
    expect(outbox.waitingFor("C-01")).toBe(0);
  });

  it("treats 'already delivered' after a lost answer as done", async () => {
    const server = fakeServer();
    server.online = true;
    server.reply = () => new Response(JSON.stringify({ detail: "Fresh Mart has already been delivered." }), { status: 409 });
    const outbox = await freshOutbox();
    expect((await outbox.submit({ truck: "C-01", kind: "delivery", label: "d", path: "/x", body: {} })).sent).toBe(true);
  });
});
