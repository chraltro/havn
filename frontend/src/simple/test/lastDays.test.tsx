import { cleanup, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { Headline, Table } from "../types";
import { show } from "./helpers";

const drawn = vi.fn();
vi.mock("../parts/Picture", async (original) => ({
  ...(await original<typeof import("../parts/Picture")>()),
  default: ({ picture }: { picture: { rows: unknown[][] } }) => (drawn(picture.rows), null),
}));
const { default: ResultChart } = await import("../parts/ResultChart");

afterEach(cleanup);

const day = (i: number) => new Date(Date.UTC(2026, 0, 1 + i)).toISOString().slice(0, 10);
const DAYS = Array.from({ length: 200 }, (_, i) => day(i));
const headline = {
  metric: "earned", grain: "day", period: DAYS[198], value: 1, unit: "kr", look: null, of: null,
  periods: [...DAYS].reverse().map((d) => [d, 1]),
  picture: { form: "line", grain: "day", split: null, series: [{ metric: "earned" }, { metric: "sales" }], rows: DAYS.map((d) => [d, 1, 2]) },
} as unknown as Headline;
const table: Table = { columns: [], rows: [], row_count: 0, truncated: false };

it("a chart of several numbers a day begins with the last month, up to the day the figure is of", async () => {
  show(<ResultChart headline={headline} table={table} chart={null} />);
  const rows = drawn.mock.lastCall![0];
  expect([rows.length, rows[0][0], rows[rows.length - 1][0]]).toEqual([31, DAYS[168], DAYS[198]]);
  await userEvent.click(screen.getByRole("button", { name: "Vis alle 200 dagene" }));
  expect(drawn.mock.lastCall![0]).toHaveLength(200);
  expect(screen.getByRole("button", { name: "Vis de siste 31 dagene" })).toBeInTheDocument();
});
