import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Report from "../pages/Report";
import type { MovedBy, Report as ReportData } from "../types";
import { serve, show } from "./helpers";

vi.mock("../brought", () => ({ brought: () => ({}) }));

const NOV = { id: "month:2026-11", kind: "month", start: "2026-11-01", end: "2026-12-01" };
const costs = {
  slug: "costs", title: "Kostnader", comment: "", checks: [], checked_at: null, limited: false, problem: null,
  kind: "period", metric: "costs", value: 100, unit: null, changes: [], chart: null, table: null, loaded_at: null, built_at: null,
};
const report = (over: object): ReportData =>
  ({
    id: "m1", title: "Møterapport", company: "Fjord AS", period: NOV, summary: "", locale: "nb", sections: [costs],
    refresh_failed: null, prepared_at: "2026-12-10T06:00:00+00:00", prepared_by: "ed", state: "ready", digest: null,
    newer_data: true, schedule: null, links: [], sharing: { enabled: true, days: [7] }, can: { edit: true, schedule: true },
    versions: [{ version: 2, prepared_at: "2026-12-10T06:00:00+00:00", prepared_by: "ed" }], ...over,
  }) as unknown as ReportData;
const moved: MovedBy = {
  columns: [
    { name: "voucher_number", type: "VARCHAR", label: "Bilag" },
    { name: "account", type: "VARCHAR", label: "Konto" },
    { name: "voucher_date", type: "DATE", label: "Dato" },
    { name: "amount_before", type: "DECIMAL(18,2)", label: "Før", unit: "kr" },
    { name: "amount_now", type: "DECIMAL(18,2)", label: "Nå", unit: "kr" },
    { name: "amount_change", type: "DECIMAL(18,2)", label: "Endring", unit: "kr", adds: true },
  ],
  rows: [["3509", "6300 Leie", "2026-11-01", 45088.25, null, -45088.25]],
  row_count: 1, truncated: false, rest: 250, split: ["account"], leads: ["voucher_number"],
} as unknown as MovedBy;

function open(data: ReportData, sections: Record<string, MovedBy>) {
  const calls = serve((at) => {
    if (at.startsWith("GET /simple/reports/m1/vouchers")) return { body: { sections } };
    if (at.startsWith("GET /simple/reports/m1")) return { body: data };
    return { body: {} };
  });
  show(<Report id="m1" />);
  return { calls, user: userEvent.setup() };
}

beforeEach(() => {
  window.scrollTo = vi.fn() as any;
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

describe("what moved a figure", () => {
  it("lists the vouchers behind what is new since the report was prepared", async () => {
    const { calls, user } = open(report({}), { costs: moved });
    await user.click(await screen.findByRole("button", { name: "Se hva som er endret" }));
    const sheet = await screen.findByRole("dialog", { name: "Bilagene bak endringen" });
    expect(await within(sheet).findByText("6300 Leie")).toBeTruthy();
    expect(within(sheet).getByText(/I tillegg er 250,00.kr endret uten et bilagsnummer/)).toBeTruthy();
    expect(within(sheet).getByRole("button", { name: /3509/ })).toBeTruthy();
    expect(calls.some((c: any) => String(c.at ?? c).includes("since=2") && !String(c.at ?? c).includes("until"))).toBe(true);
    await user.click(within(sheet).getByRole("button", { name: "Lukk" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("says so when no voucher explains it, and offers nothing when nothing is new", async () => {
    const { user } = open(report({}), {});
    await user.click(await screen.findByRole("button", { name: "Se hva som er endret" }));
    expect(await screen.findByText(/Ingen enkeltbilag forklarer endringen/)).toBeTruthy();
    cleanup();
    open(report({ newer_data: false }), {});
    await screen.findByText("Fjord AS");
    expect(screen.queryByRole("button", { name: "Se hva som er endret" })).toBeNull();
  });
});

describe("a load that failed", () => {
  const failed = { label: "Tripletex", at: "2026-12-10T05:00:00+00:00", loaded_at: "2026-12-09T05:00:00+00:00" };
  it("keeps the draft from being prepared, and says why", async () => {
    const draft = { state: "draft", prepared_at: null, newer_data: false, digest: "d1", versions: [] };
    open(report({ ...draft, not_loaded: [failed] }), {});
    expect(await screen.findByText(/Tripletex ble ikke hentet/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Gå til datakildene" }).getAttribute("href")).toBe("/simple/sources");
    expect((screen.getByRole("button", { name: "Gjør klar" }) as HTMLButtonElement).disabled).toBe(true);
    cleanup();
    open(report({ ...draft, not_loaded: [] }), {});
    expect(((await screen.findByRole("button", { name: "Gjør klar" })) as HTMLButtonElement).disabled).toBe(false);
  });
});
