import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { difference, percent } from "../../simple/format";
import Report from "../../simple/pages/Report";
import type { Report as ReportData, ReportPeriod, ReportSection } from "../../simple/types";
import { serve, show, type Handler } from "../../simple/test/helpers";

const NOV: ReportPeriod = { id: "month:2026-11", kind: "month", start: "2026-11-01", end: "2026-12-01" };
const OCT: ReportPeriod = { id: "month:2026-10", kind: "month", start: "2026-10-01", end: "2026-11-01" };

const revenue: ReportSection = {
  slug: "revenue",
  title: "Omsetning per måned",
  comment: "",
  checks: [{ id: "control_x", label: "Hovedboken", status: "pass", detail: "Begge gir 10,00" }],
  checked_at: "2026-12-10T05:00:00+00:00",
  limited: false,
  problem: null,
  kind: "period",
  metric: "monthly_revenue",
  value: 1230111.78,
  unit: null,
  changes: [{ kind: "previous", period: OCT, value: 1488151, difference: -258039.22, percent: -17.34 }],
  chart: { form: "columns", grain: "month", points: [["2026-08-01", 5], ["2026-09-01", null], ["2026-10-01", 1488151], ["2026-11-01", 1230111.78]] },
  table: {
    columns: [{ name: "customer_name", type: "VARCHAR" }, { name: "monthly_revenue", type: "DECIMAL(38,2)" }],
    rows: [["Aasen", 100]],
    row_count: 17,
    truncated: false,
  },
  loaded_at: "2026-12-10T05:00:00+00:00",
  built_at: "2026-12-10T05:00:00+00:00",
};
const owed: ReportSection = { ...revenue, slug: "owed", title: "Utestående", kind: "as_of", value: 42, changes: [], chart: null, table: null, checks: [], checked_at: null };

const draft = (over: Partial<ReportData> = {}): ReportData =>
  structuredClone({
    id: "m1",
    title: "Møterapport",
    company: "Fjord AS",
    period: NOV,
    summary: "",
    locale: "nb",
    sections: [revenue, owed],
    refresh_failed: null,
    prepared_at: null,
    prepared_by: null,
    state: "draft",
    digest: "d1",
    newer_data: false,
    schedule: null,
    links: [],
    sharing: { enabled: true, days: [7, 30, 90] },
    can: { edit: true, schedule: true },
    ...over,
  } as ReportData);
const ready = (over: Partial<ReportData> = {}) =>
  draft({ state: "ready", prepared_at: "2026-12-10T06:00:00+00:00", prepared_by: "ed", digest: null, ...over });

beforeEach(() => {
  window.scrollTo = vi.fn() as any;
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

/** The report page against a server that answers `GET` with `data`. */
function open(data: ReportData, more: Handler = () => ({ body: {} })) {
  const calls = serve((at, init) => (at.startsWith("GET /simple/reports/m1") ? { body: data } : more(at, init)));
  show(<Report id="m1" />);
  return { calls, user: userEvent.setup() };
}

describe("a report's links", () => {
  it("leads to where a link is made, and takes one back", async () => {
    const link = { id: "l1", token_hint: "wxyz", status: "active" as const, created_at: "", created_by: "ed", expires_at: "2027-01-09T06:00:00+00:00", view_count: 3, last_viewed_at: null };
    const { calls, user } = open(ready({ links: [link] }), () => ({ body: {} }));
    expect(await screen.findByRole("link", { name: "Lag en lenke" })).toHaveAttribute("href", "/simple/share?report=m1");
    expect(screen.getByText(/Virker til 9. jan. 2027/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Trekk tilbake lenken som slutter på wxyz" }));
    await waitFor(() => expect(calls.some((c) => c.at === "DELETE /simple/links/report/l1")).toBe(true));
  });
});
