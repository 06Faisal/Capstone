import { describe, expect, it } from "vitest";
import { csvCell, toCsv } from "./csv";

describe("csv", () => {
  it("keeps formulas from running when the file is opened", () => {
    expect(csvCell("=HYPERLINK(\"http://x\")")).toBe("\"'=HYPERLINK(\"\"http://x\"\")\"");
    expect(csvCell("+91 80 1234")).toBe("'+91 80 1234");
    expect(csvCell("@sum")).toBe("'@sum");
    expect(csvCell(-18)).toBe("-18");  // a real negative number stays a number
  });
  it("quotes commas, quotes and line breaks", () => {
    expect(toCsv(["shop", "note"], [["Fresh Mart, Jayanagar", "said \"ok\""]])).toBe("shop,note\r\n\"Fresh Mart, Jayanagar\",\"said \"\"ok\"\"\"\r\n");
  });
});
