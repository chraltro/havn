import { cleanup, render } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { asText, contrast, TEXT } from "./contrast";
import SeriesChart from "./SeriesChart";

afterEach(cleanup);

it("writes a chosen colour so that it can be read on a light page and on a dark one", () => {
  for (const chosen of ["#ffee00", "#101040", "#7f7f7f"]) {
    const [, light, dark] = /^light-dark\((#\w{6}), (#\w{6})\)$/.exec(asText(chosen)!)!;
    expect(contrast(light, "#ffffff"), `${chosen} on white`).toBeGreaterThanOrEqual(TEXT);
    expect(contrast(dark, "#0c1014"), `${chosen} on black`).toBeGreaterThanOrEqual(TEXT);
  }
  expect(asText("var(--hv-1)")).toBe("var(--hv-1)");
});

it("keeps the month a page is about marked in a stack", () => {
  const rows = ["2026-08-01", "2026-09-01", "2026-10-01"].map((day, i): [string, number, number] => [day, 10 + i, 5]);
  const series = ["a", "b"].map((name) => ({ name, unit: null, panel: 0, mark: "stack" as const }));
  const { container } = render(<SeriesChart rows={rows} series={series} grain="month" marked={{ start: "2026-09-01", end: "2026-10-01" }} name="n" locale="nb" print={600} />);
  expect([...container.querySelectorAll(".hv-mark")].map((m) => m.classList.contains("hv-quiet"))).toEqual([true, true, false, false, true, true]);
});
