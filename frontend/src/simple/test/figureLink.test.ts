import { describe, expect, it } from "vitest";
import { figureIn, figureOf } from "../figureLink";
import type { DrillParams } from "../types";

describe("a link to one figure", () => {
  it.each<{ params: DrillParams; of?: string }>([
    { params: { period: "2025-11-01 00:00:00", customer_name: "Berg & Sønn = 100 %" } },
    { params: { customer_name: null, account: "" }, of: "margin" },
    // A column can have the name of what the link itself uses.
    { params: { of: "x", null: "y" } },
  ])("comes back as it was: %j", (at) => expect(figureOf(figureIn(at))).toEqual(at));

  it("is something also for an answer of one number", () => {
    expect(figureIn({ params: {} })).toBe("all");
    expect(figureOf("all")).toEqual({ params: {} });
  });
});
