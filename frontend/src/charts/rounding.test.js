import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { addsUp, places, rounded, sizeOf, unsaid } from "./rounding";

// The same cases as tests/test_rounding.py reads.
const cases = JSON.parse(readFileSync(resolve(__dirname, "../../../tests/rounding.json"), "utf-8"));

describe("one rule for rounding", () => {
  it.each(cases.rounded)("rounds %d to %d decimals once", (v, digits, expected) => {
    expect(rounded(v, digits)).toBe(expected);
  });
  it.each(cases.places)("gives %j in %s (%s) its decimals", (values, unit, how, expected) => {
    expect(places(values, unit, how)).toBe(expected);
  });
  it.each(cases.adds_up)("knows whether %j comes to %d at %d decimals", (parts, total, digits, expected, size) => {
    expect(addsUp(parts, total, digits, size)).toBe(expected);
  });
  it.each(cases.unsaid)("knows that %s is money when it is", (unit, expected) => {
    expect(unsaid(unit)).toBe(expected);
  });
  it.each(cases.size)("knows what one stands for in %s (%s)", (how, unit, expected) => {
    expect(sizeOf(how, unit)).toBe(expected);
  });
});
