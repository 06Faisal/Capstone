import { describe, expect, it } from "vitest";
import type { Product } from "@/api/types";
import { ordersFromCsv } from "./csvOrders";

const products: Product[] = [
  { name: "Pomfret", category: "fish and seafood", storageMinC: 0, storageMaxC: 2, halfLifeHours: 48, defaultUnit: "kg", strongOdour: false, absorbsOdour: false, ethyleneProducer: false, ethyleneSensitive: false, rawMeatOrFish: false, readyToEat: false, medicine: false, traitsSource: "list" },
  { name: "Grapes", category: "fruit (chill-safe)", storageMinC: 0, storageMaxC: 2, halfLifeHours: 336, defaultUnit: "crates", strongOdour: false, absorbsOdour: false, ethyleneProducer: false, ethyleneSensitive: false, rawMeatOrFish: false, readyToEat: false, medicine: false, traitsSource: "list" },
];

describe("ordersFromCsv", () => {
  it("groups rows into deliveries and fills details from the product list", () => {
    const csv = `shop,drop,product,quantity,unit,deliver_from,deliver_until\nSea Catch,"Magadi Road, Vijayanagar",pomfret,20,,07:00,09:00\nSea Catch,"Magadi Road, Vijayanagar",Grapes,5,crates,07:00,09:00\nFruit Bay,JP Nagar,Grapes,3,,09:00,12:00`;
    const { orders, problems } = ordersFromCsv(csv, products, "Peenya depot", "2026-11-16");
    expect(problems).toEqual([]);
    expect(orders).toHaveLength(2);
    expect(orders[0].drop).toBe("Magadi Road, Vijayanagar");
    expect(orders[0].items.map((i) => [i.product, i.quantity, i.unit])).toEqual([["Pomfret", 20, "kg"], ["Grapes", 5, "crates"]]);
    expect(orders[1].packedOn).toBe("2026-11-16");
  });

  it("explains rows it cannot use", () => {
    const csv = `shop,drop,product,quantity,deliver_from,deliver_until\nA,Hebbal,Mystery,2,08:00,09:00\nB,Hebbal,Grapes,0,08:00,09:00\nC,Hebbal,Grapes,2,10:00,09:00`;
    const { orders, problems } = ordersFromCsv(csv, products, "Depot", "2026-11-16");
    expect(orders).toEqual([]);
    expect(problems).toHaveLength(3);
    expect(ordersFromCsv("shop,product\nA,B", products, "D", "x").problems[0]).toContain("Missing");
  });

  it("reads an optional delivery day, and keeps the same shop on two days as two deliveries", () => {
    const csv = `shop,drop,product,quantity,deliver_from,deliver_until,deliver_on\nA,Hebbal,Grapes,2,08:00,09:00,2026-11-24\nA,Hebbal,Grapes,2,08:00,09:00,\nB,Hebbal,Grapes,1,08:00,09:00,24/11/2026`;
    const { orders, problems } = ordersFromCsv(csv, products, "Depot", "2026-11-16");
    expect(orders.map((o) => o.deliverOn)).toEqual(["2026-11-24", null]);
    expect(problems).toHaveLength(1);
    expect(problems[0]).toContain("deliver_on");
  });
});
