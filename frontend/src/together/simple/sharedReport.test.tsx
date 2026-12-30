import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { difference, percent } from "../../simple/format";
import Report from "../../simple/pages/Report";
import type { Report as ReportData, ReportPeriod, ReportSection } from "../../simple/types";
import { serve, show } from "../../simple/test/helpers";
import SharedReport from "./SharedReport";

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

describe("the shared page", () => {
  const shared = () => {
    const { title, company, period, summary, locale, sections, refresh_failed } = draft();
    return { kind: "report", starred: false, title, company, period, summary, locale, sections, refresh_failed, prepared_at: "2026-12-10T06:00:00+00:00", expires_at: "2027-01-09T06:00:00+00:00" };
  };

  it("asks without a login and names nothing until the key is accepted", async () => {
    localStorage.setItem("havn_token", "secret");
    document.title = "havn";
    let answer: (v: any) => void = () => {};
    serve(() => new Promise((r) => (answer = r)));
    show(<SharedReport shareKey="k/1" />);
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    const [url, init] = (fetch as any).mock.calls[0];
    expect(url).toBe("/api/simple/shared/k%2F1?locale=en");
    expect(JSON.stringify(init)).not.toMatch(/secret|Authorization/);
    expect(document.title).toBe("havn");
    answer({ body: shared() });
    expect(await screen.findByRole("heading", { level: 1, name: "Møterapport" })).toBeInTheDocument();
    expect(document.title).toBe("Møterapport, november 2026, Fjord AS");
    expect([...document.querySelectorAll("button:not(.sv-fold-line)")].map((b) => b.textContent)).toEqual(["Skriv ut eller lagre som PDF"]);
    expect(screen.getByRole("link", { name: "Last ned som Excel" })).toHaveAttribute("href", "/api/simple/shared/k%2F1/excel");
    expect(screen.getByText("Lenken virker til 9. jan. 2027.")).toBeInTheDocument();
    expect(document.documentElement).toHaveClass("sv-paper");
    localStorage.clear();
  });

  it.each([
    [404, /does not exist|finnes ikke/],
    [410, /no longer works|virker ikke lenger/],
    [403, /turned off|slått av/],
  ])("explains a %i in words", async (status, words) => {
    serve(() => ({ status, body: { detail: "x" } }));
    show(<SharedReport shareKey="k" />);
    expect(await screen.findByRole("heading", { name: words })).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("says who took a link back", async () => {
    serve(() => ({ status: 410, body: { detail: { said: "This link has been revoked", by: "Nordlys AS" } } }));
    show(<SharedReport shareKey="k" />);
    expect(await screen.findByText(/^Nordlys AS (took it back|har tatt den tilbake)/)).toBeInTheDocument();
  });

  it("offers another try when the server did not answer", async () => {
    let n = 0;
    serve(() => (n++ ? { body: shared() } : new Error("offline")));
    const user = userEvent.setup();
    show(<SharedReport shareKey="k" />);
    await user.click(await screen.findByRole("button"));
    expect(await screen.findByRole("heading", { name: "Møterapport" })).toBeInTheDocument();
  });

  it("opens by itself when the network is back", async () => {
    let down = true;
    serve(() => (down ? new Error("offline") : { body: shared() }));
    show(<SharedReport shareKey="k" />);
    await screen.findByRole("button");
    down = false;
    window.dispatchEvent(new Event("online"));
    expect(await screen.findByRole("heading", { name: "Møterapport" })).toBeInTheDocument();
  });
});
