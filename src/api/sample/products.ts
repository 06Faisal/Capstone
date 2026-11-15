import type { Product } from "../types";

/** Sample product list. Shelf lives are example values, to be replaced with your calibrated ones. */
export const products: Product[] = [
  { name: "Milk and dairy", truckType: "chilled", shelfLifeDays: 10, keepApart: [{ product: "Fresh fish", reason: "the smell passes into dairy" }] },
  { name: "Fresh fish", truckType: "chilled", shelfLifeDays: 5, keepApart: [{ product: "Milk and dairy", reason: "the smell passes into dairy" }] },
  { name: "Leafy vegetables", truckType: "chilled", shelfLifeDays: 7, keepApart: [{ product: "Ripening fruit", reason: "fruit gas turns leaves yellow" }] },
  { name: "Ripening fruit", truckType: "chilled", shelfLifeDays: 6, keepApart: [{ product: "Leafy vegetables", reason: "fruit gas turns leaves yellow" }] },
  { name: "Curd and paneer", truckType: "chilled", shelfLifeDays: 8, keepApart: [{ product: "Fresh fish", reason: "the smell passes into dairy" }] },
  { name: "Frozen food", truckType: "frozen", shelfLifeDays: 180, keepApart: [] },
];
