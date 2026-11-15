import { describe, expect, it } from "vitest";
import { products } from "@/api/sample/products";
import { conflictsBetween, conflictsWithin, findProduct, truckTypeFor } from "./compatibility";

const line = (name: string) => { const p = findProduct(name, products)!; return { ...p, product: p.name }; };

describe("which truck a product needs", () => {
  it("frozen food goes on the frozen truck", () => expect(truckTypeFor(-25, -18)).toBe("frozen"));
  it("mangoes need a cool truck, not a cold one", () => expect(truckTypeFor(12, 14)).toBe("cool"));
  it("vaccines at 2 to 8 °C go on a chilled truck", () => expect(truckTypeFor(2, 8)).toBe("chilled"));
});

describe("what may travel together", () => {
  it("finds products regardless of capital letters", () => expect(findProduct("rohu FISH", products)?.category).toBe("fish and seafood"));
  it("keeps fish away from milk", () => expect(conflictsBetween(line("Rohu fish"), line("Toned milk (packet)"))).toContain("fish smell passes into dairy"));
  it("keeps vaccines away from food", () => expect(conflictsBetween(line("Insulin"), line("Curd (dahi)"))).toContain("medicines travel separately from food"));
  it("keeps apples away from spinach", () => expect(conflictsBetween(line("Shimla apples"), line("Spinach (palak)"))).toContain("gas from ripening fruit spoils leafy produce"));
  it("flags mango with milk as a temperature clash", () => expect(conflictsBetween(line("Alphonso mango"), line("Toned milk (packet)"))[0]).toMatch(/different temperatures/));
  it("lets milk and paneer share a truck", () => expect(conflictsBetween(line("Toned milk (packet)"), line("Fresh paneer"))).toEqual([]));
  it("lists every clash in one delivery", () => expect(conflictsWithin([line("Rohu fish"), line("Fresh paneer"), line("Prawns")])).toHaveLength(2));
});
