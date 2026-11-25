import { describe, expect, it } from "vitest";
import { amountAtLeast, cleanAmount, exceedsPercent, formatInr, isValidAmount, sumAmounts } from "./money";

describe("formatInr", () => {
  it("groups digits the Indian way", () => {
    expect(formatInr("0")).toBe("₹0.00");
    expect(formatInr("999.5")).toBe("₹999.50");
    expect(formatInr("1000")).toBe("₹1,000.00");
    expect(formatInr("100000")).toBe("₹1,00,000.00");
    expect(formatInr("4550000")).toBe("₹45,50,000.00");
    expect(formatInr("123456789.01")).toBe("₹12,34,56,789.01");
  });

  it("rounds half up to the paisa without floating point", () => {
    expect(formatInr("2.675", { symbol: false })).toBe("2.68");
    expect(formatInr("2.665", { symbol: false })).toBe("2.67");
    expect(formatInr("0.1", { symbol: false })).toBe("0.10");
  });

  it("handles negatives like the spec tables", () => {
    expect(formatInr("-300000")).toBe("-₹3,00,000.00");
    expect(formatInr("-300000", { symbol: false, negativeInBrackets: true })).toBe("(3,00,000.00)");
  });

  it("refuses text that is not an amount", () => {
    expect(() => formatInr("abc")).toThrow();
    expect(() => formatInr("")).toThrow();
  });
});

describe("exact helpers", () => {
  it("sums without floating point drift", () => {
    expect(sumAmounts(["0.10", "0.20"])).toBe("0.30");
    expect(sumAmounts(["100.50", null, undefined, "-0.75"])).toBe("99.75");
    expect(sumAmounts([])).toBe("0.00");
    expect(sumAmounts(["-5.00"])).toBe("-5.00");
  });
  it("validates what the backend accepts", () => {
    expect(isValidAmount("1,00,000.50")).toBe(true);
    expect(isValidAmount("12.345")).toBe(false);
    expect(isValidAmount("-5")).toBe(false);
    expect(isValidAmount("-5", { allowNegative: true })).toBe(true);
    expect(isValidAmount("")).toBe(false);
  });
  it("cleans typed commas", () => expect(cleanAmount(" 1,00,000.5 ")).toBe("100000.5"));
  it("compares exactly", () => {
    expect(amountAtLeast("10.00", "10.00")).toBe(true);
    expect(amountAtLeast("9.99", "10.00")).toBe(false);
  });
  it("tests residual against a percentage exactly", () => {
    expect(exceedsPercent("50000.01", "1000000.00", "5.0000")).toBe(true);
    expect(exceedsPercent("50000.00", "1000000.00", "5.0000")).toBe(false);
  });
});
