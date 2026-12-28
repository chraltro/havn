import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const css = (name) => readFileSync(new URL(name, import.meta.url), "utf8");

// jsdom lays nothing out, so the rules themselves are what can be checked: a
// container measured by its height has no height of its own, and a tile in the
// simple view gives it none. The lines were then printed over each other.
describe("a key figure made in the engineer view", () => {
  it("is measured by its height in charts.css, where the card has one", () => {
    expect(css("../../charts/charts.css")).toMatch(/\.hv-kpi\s*\{[^}]*container-type:\s*size/);
  });

  it("is measured by its width only in a tile of the simple view", () => {
    const rule = css("../simple.css").split("\n").find((l) => l.startsWith(".sv-tile") && l.includes(") .hv-kpi {"));
    expect(rule).toContain("container-type: inline-size");
    expect(rule).toContain("flex: none");
    expect(rule).toContain("overflow: visible");
  });
});
