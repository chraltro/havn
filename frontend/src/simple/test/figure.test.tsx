import { describe, expect, it } from "vitest";
import { nameOf, worded } from "../pages/Figure";
import { matchRoute } from "../route";
import type { NumberChoice } from "../types";

const number = (over: Partial<NumberChoice>): NumberChoice => ({ metric: "revenue", label: null, description: null, used_in: null, splits: [], steps: [], ...over });

describe("the numbers a figure is put together from", () => {
  it("are called what an answer calls them, else what the page calls the column, else the name as words", () => {
    const got = worded(
      [
        number({ metric: "zeta_total" }),
        number({ metric: "monthly_revenue", splits: [{ name: "customer_name", label: null }] }),
        number({ metric: "profit", label: "Fortjeneste" }),
      ],
      "nb",
    );
    expect(got.map((n) => n.label)).toEqual(["Fortjeneste", "Omsetning", "Zeta total"]);
    expect(got[1].splits[0].label).toBe("Kunde");
  });

  it("are told apart by the answer they were last used in when two have the same word", () => {
    const got = worded(
      [number({ metric: "a", label: "Omsetning", used_in: "Omsetning per kunde" }), number({ metric: "b", label: "Omsetning", used_in: "Omsetning per måned" }), number({ metric: "c", label: "Kostnad", used_in: "Kostnader" })],
      "nb",
    );
    expect(got.map((n) => n.listed)).toEqual(["Kostnad", "Omsetning (Omsetning per kunde)", "Omsetning (Omsetning per måned)"]);
    // The answer it was used in tells two apart in the list, and is no part of the name of a new one.
    expect(got.map((n) => n.label)).toEqual(["Kostnad", "Omsetning", "Omsetning"]);
  });

  it("give the figure a name from what was chosen", () => {
    const n = number({ label: "Omsetning", splits: [{ name: "customer", label: "Kunde" }] });
    const per = (s: string) => `Per ${s}`;
    expect(nameOf(n, "", "", per)).toBe("Omsetning");
    expect(nameOf(n, "customer", "", per)).toBe("Omsetning per kunde");
    expect(nameOf(n, "customer", "måned", per)).toBe("Omsetning per kunde, per måned");
  });

  it("has a page of its own, with the dashboard it goes on", () => {
    expect(matchRoute("/simple/figure")).toEqual({ page: "figure", to: null });
    expect(matchRoute("/simple/figure", "?to=d1")).toEqual({ page: "figure", to: "d1" });
  });
});
