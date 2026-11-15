import { describe, expect, it } from "vitest";
import { clock, itemsLine, quantityLabel, rupees, shelfLifeText, spokenTime, temperature } from "./format";

describe("format helpers", () => {
  it("shows a door clock as mm:ss", () => { expect(clock(0)).toBe("00:00"); expect(clock(372)).toBe("06:12"); });
  it("says a duration in words", () => expect(spokenTime(372)).toBe("6 min 12 s"));
  it("formats rupees the Indian way", () => expect(rupees(18260)).toBe("₹18,260"));
  it("uses a proper minus sign for frozen cargo", () => expect(temperature(-18.4)).toBe("−18.4 °C"));
  it("summarises one or many items", () => {
    expect(itemsLine([{ name: "Fresh fish", quantity: 16, unit: "crates", whereInTruck: "" }])).toBe("Fresh fish · 16 crates");
    expect(itemsLine([{ name: "A", quantity: 12, unit: "crates", whereInTruck: "" }, { name: "B", quantity: 8, unit: "crates", whereInTruck: "" }])).toBe("2 items · 20 crates");
    expect(itemsLine([{ name: "A", quantity: 12, unit: "crates", whereInTruck: "" }, { name: "B", quantity: 80, unit: "litres", whereInTruck: "" }])).toBe("2 items");
  });
  it("never adds different units together", () => expect(quantityLabel([{ name: "A", quantity: 5, unit: "kg", whereInTruck: "" }, { name: "B", quantity: 9, unit: "vials", whereInTruck: "" }])).toBe("2 items"));
  it("states shelf life in hours or days", () => { expect(shelfLifeText(36)).toBe("36 hours"); expect(shelfLifeText(120)).toBe("5 days"); });
});
