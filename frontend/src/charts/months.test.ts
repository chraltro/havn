import { expect, it } from "vitest";
import { tickText } from "./format";
import { under } from "./plot";

const months = (n: number, from = 11) => Array.from({ length: n }, (_, i) => new Date(Date.UTC(2025, from + i, 1)).toISOString().slice(0, 10));
function named(n: number, band: number) {
  const days = months(n);
  const a = { raw: days, full: days, ordered: true, tick: (i: number, before?: number) => tickText("nb", days[i], "month", before === undefined ? undefined : days[before]) };
  const { height, draw } = under(a, band, 12, 200);
  const texts = draw((i) => i * band + band / 2, 0, n * band) as { props: { children: string | { props: { children: string } }[] } }[];
  return { height, names: texts.map((t) => (typeof t.props.children === "string" ? t.props.children : t.props.children.map((p) => p.props.children).join("/"))) };
}

it("names every month where there is room, with the year under the first of each", () => {
  const { names, height } = named(12, 48);
  expect(names).toHaveLength(12);
  expect(names.slice(0, 3)).toEqual(["des./2025", "jan./2026", "feb"]);
  expect(height).toBeGreaterThan(named(12, 90).height);
  expect(named(12, 90).names[1]).toBe("jan. 2026");
});

it("names the first and the last when some have to go", () => {
  for (const [n, band] of [[12, 27], [13, 24], [24, 20], [24, 13], [36, 10]]) {
    const { names } = named(n, band);
    expect(names[0]).toMatch(/^des\..2025$/);
    expect(names.length).toBeLessThan(n + 1);
    expect(names[names.length - 1]).toMatch(new RegExp(`^${tickText("nb", months(n)[n - 1], "month", months(n)[n - 2])}`));
  }
});

it("leaves out the first day where its date would stand under the numbers of the axis, and never folds one", () => {
  const days = Array.from({ length: 18 }, (_, i) => new Date(Date.UTC(2026, 11, 10 + i)).toISOString().slice(0, 10));
  const a = { raw: days, full: days, ordered: true, tick: (i: number, before?: number) => tickText("nb", days[i], "day", before === undefined ? undefined : days[before]) };
  const { draw } = under(a, 16, 12, 200);
  const texts = draw((i) => i * 16 + 8, 0, 18 * 16) as { props: { x: number; children: unknown } }[];
  expect(texts.length).toBeGreaterThan(1);
  for (const { props } of texts) {
    expect(typeof props.children).toBe("string");
    expect(props.x - (String(props.children).length * 12 * 0.56) / 2).toBeGreaterThan(-32);
  }
});
