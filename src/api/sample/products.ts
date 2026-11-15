import type { Product } from "../types";

const days = (n: number) => n * 24;

/**
 * Sample product list, by specific product rather than generic type.
 * Storage ranges and shelf lives are typical values from general cold-storage guidance,
 * for demonstration only. Replace them with your own checked figures (or the backend's product table).
 */
export const products: Product[] = [
  // Dairy
  { name: "Toned milk (packet)", category: "dairy", storageMinC: 2, storageMaxC: 4, shelfLifeHours: days(3), defaultUnit: "litres" },
  { name: "Full cream milk (packet)", category: "dairy", storageMinC: 2, storageMaxC: 4, shelfLifeHours: days(3), defaultUnit: "litres" },
  { name: "Curd (dahi)", category: "dairy", storageMinC: 2, storageMaxC: 5, shelfLifeHours: days(7), defaultUnit: "kg" },
  { name: "Fresh paneer", category: "dairy", storageMinC: 2, storageMaxC: 4, shelfLifeHours: days(5), defaultUnit: "kg" },
  { name: "Butter", category: "dairy", storageMinC: 2, storageMaxC: 5, shelfLifeHours: days(60), defaultUnit: "packets" },
  { name: "Processed cheese", category: "dairy", storageMinC: 2, storageMaxC: 6, shelfLifeHours: days(90), defaultUnit: "packets" },
  // Fish and seafood
  { name: "Rohu fish", category: "fish and seafood", storageMinC: 0, storageMaxC: 2, shelfLifeHours: days(2), defaultUnit: "kg" },
  { name: "Pomfret", category: "fish and seafood", storageMinC: 0, storageMaxC: 2, shelfLifeHours: days(2), defaultUnit: "kg" },
  { name: "Prawns", category: "fish and seafood", storageMinC: 0, storageMaxC: 2, shelfLifeHours: days(2), defaultUnit: "kg" },
  // Meat and poultry
  { name: "Fresh chicken", category: "meat and poultry", storageMinC: 0, storageMaxC: 4, shelfLifeHours: days(2), defaultUnit: "kg" },
  { name: "Fresh mutton", category: "meat and poultry", storageMinC: 0, storageMaxC: 4, shelfLifeHours: days(3), defaultUnit: "kg" },
  // Eggs
  { name: "Eggs", category: "eggs", storageMinC: 4, storageMaxC: 8, shelfLifeHours: days(30), defaultUnit: "trays" },
  // Fruit that tolerates cold
  { name: "Shimla apples", category: "fruit (chill-safe)", storageMinC: 0, storageMaxC: 4, shelfLifeHours: days(60), defaultUnit: "crates", ethyleneProducer: true },
  { name: "Grapes", category: "fruit (chill-safe)", storageMinC: 0, storageMaxC: 2, shelfLifeHours: days(21), defaultUnit: "crates" },
  { name: "Strawberries", category: "fruit (chill-safe)", storageMinC: 0, storageMaxC: 2, shelfLifeHours: days(5), defaultUnit: "boxes" },
  { name: "Pears", category: "fruit (chill-safe)", storageMinC: 0, storageMaxC: 2, shelfLifeHours: days(30), defaultUnit: "crates", ethyleneProducer: true },
  // Fruit hurt by cold (chilling injury)
  { name: "Alphonso mango", category: "fruit (keep cool, not cold)", storageMinC: 12, storageMaxC: 14, shelfLifeHours: days(14), defaultUnit: "boxes", ethyleneProducer: true },
  { name: "Bananas", category: "fruit (keep cool, not cold)", storageMinC: 13, storageMaxC: 15, shelfLifeHours: days(10), defaultUnit: "kg", ethyleneProducer: true },
  { name: "Papaya", category: "fruit (keep cool, not cold)", storageMinC: 10, storageMaxC: 13, shelfLifeHours: days(10), defaultUnit: "kg", ethyleneProducer: true },
  // Vegetables and greens
  { name: "Spinach (palak)", category: "vegetables and greens", storageMinC: 0, storageMaxC: 2, shelfLifeHours: days(10), defaultUnit: "crates", ethyleneSensitive: true },
  { name: "Coriander leaves", category: "vegetables and greens", storageMinC: 0, storageMaxC: 2, shelfLifeHours: days(7), defaultUnit: "crates", ethyleneSensitive: true },
  { name: "Lettuce", category: "vegetables and greens", storageMinC: 0, storageMaxC: 2, shelfLifeHours: days(14), defaultUnit: "crates", ethyleneSensitive: true },
  { name: "Broccoli", category: "vegetables and greens", storageMinC: 0, storageMaxC: 2, shelfLifeHours: days(14), defaultUnit: "kg", ethyleneSensitive: true },
  { name: "Cabbage", category: "vegetables and greens", storageMinC: 0, storageMaxC: 2, shelfLifeHours: days(60), defaultUnit: "kg", ethyleneSensitive: true },
  // Frozen
  { name: "Frozen green peas", category: "frozen food", storageMinC: -25, storageMaxC: -18, shelfLifeHours: days(365), defaultUnit: "packets" },
  { name: "Ice cream", category: "frozen food", storageMinC: -25, storageMaxC: -18, shelfLifeHours: days(180), defaultUnit: "litres" },
  { name: "Frozen chicken", category: "frozen food", storageMinC: -25, storageMaxC: -18, shelfLifeHours: days(270), defaultUnit: "kg" },
  // Vaccines and medicines
  { name: "Covishield (COVID-19 vaccine)", category: "vaccines and medicines", storageMinC: 2, storageMaxC: 8, shelfLifeHours: days(180), defaultUnit: "vials" },
  { name: "Measles-Rubella vaccine", category: "vaccines and medicines", storageMinC: 2, storageMaxC: 8, shelfLifeHours: days(365), defaultUnit: "vials" },
  { name: "Insulin", category: "vaccines and medicines", storageMinC: 2, storageMaxC: 8, shelfLifeHours: days(365), defaultUnit: "pieces" },
];
