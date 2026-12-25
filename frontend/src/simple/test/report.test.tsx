import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { difference, percent, span } from "../format";
import Report from "../pages/Report";
import Reports from "../pages/Reports";
import ReportSetup from "../pages/ReportSetup";
import { matchRoute } from "../route";
import SharedReport from "../SharedReport";
import type { Report as ReportData, ReportPeriod, ReportSection } from "../types";
import { serve, show, type Handler } from "./helpers";

const plain = (s: string) => s.replace(/[\u00a0\u202f]/g, " ");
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

describe("routes and words", () => {
  it("reads the report addresses", () => {
    expect(matchRoute("/simple/reports")).toEqual({ page: "reports" });
    expect(matchRoute("/simple/reports/new")).toEqual({ page: "report_setup", id: null });
    expect(matchRoute("/simple/reports/m1")).toEqual({ page: "report", id: "m1" });
    expect(matchRoute("/simple/reports/m1/edit")).toEqual({ page: "report_setup", id: "m1" });
    expect(matchRoute("/simple/reports/m1/other")).toEqual({ page: "missing" });
  });

  it("names every kind of period", () => {
    const ytd = (end: string): ReportPeriod => ({ id: "x", kind: "ytd", start: "2026-01-01", end });
    expect(span("nb", NOV)).toBe("november 2026");
    expect(span("nb", { ...NOV, kind: "quarter", start: "2026-10-01" })).toBe("4. kvartal 2026");
    expect(span("nb", ytd("2026-12-01"))).toBe("januar til november 2026");
    expect(span("en", ytd("2026-12-01"))).toBe("January to November 2026");
    expect(span("nb", ytd("2026-02-01"))).toBe("januar 2026");
    expect(span("nb", ytd("2027-01-01"))).toBe("2026");
  });

  it("writes differences with their sign", () => {
    expect(plain(difference("nb", -258039.22))).toBe("−258 039");
    expect(plain(difference("nb", 1.5))).toBe("+1,50");
    expect(difference("nb", 0)).toBe("0");
    expect(plain(percent("nb", -17.34))).toBe("−17,3 %");
    expect(percent("en", 12)).toBe("+12%");
  });
});

describe("a draft", () => {
  it("shows figure, comparison, chart, rows and checks, and says when nothing was checked", async () => {
    open(draft());
    expect(await screen.findByRole("heading", { level: 1, name: "Møterapport" })).toHaveFocus();
    expect(document.title).toBe("Møterapport, november 2026, Fjord AS");
    const row = screen.getByRole("row", { name: /Oktober 2026/ });
    expect(plain(row.textContent!)).toBe("Oktober 20261 488 151−258 039−17,3 %");
    const chart = screen.getByRole("img", { name: /august 2026 til november 2026/ });
    // September has no number and no column; only the report's month is in colour.
    expect(chart.querySelectorAll(".hv-mark")).toHaveLength(3);
    expect(chart.querySelectorAll(".hv-mark:not(.hv-quiet)")).toHaveLength(1);
    expect(screen.getByText("Viser 1 av 17 rader.")).toBeInTheDocument();
    expect(screen.getByText("Hovedboken")).toBeInTheDocument();
    expect(screen.getByText(/Kontrollene gjelder hele svaret/)).toBeInTheDocument();
    expect(screen.getByText("Ikke kontrollert.")).toBeInTheDocument();
    expect(screen.getByText(/per 10. des. 2026/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Lag en lenke" })).toBeNull();
  });

  it("saves words as they are typed, and only the ones that changed", async () => {
    const { calls, user } = open(draft());
    await user.type(await screen.findByLabelText("Kommentar til Utestående"), "Purr");
    await user.type(screen.getByLabelText("Oppsummering"), "Bra");
    await waitFor(() => expect(calls.filter((c) => c.at.startsWith("PATCH"))).toHaveLength(1));
    expect(calls.find((c) => c.at.startsWith("PATCH"))!.body).toEqual({ comments: { owed: "Purr" }, summary: "Bra" });
  });

  it("keeps what did not arrive and sends it again with what was typed since", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let down = true;
    const { calls } = open(draft(), () => (down ? { status: 500, body: { detail: "down" } } : { body: {} }));
    const box = await screen.findByLabelText("Oppsummering");
    fireEvent.change(box, { target: { value: "en" } });
    await act(() => vi.advanceTimersByTimeAsync(20000));
    expect(screen.getByRole("alert")).toHaveTextContent("er ikke lagret");
    expect(box).toHaveValue("en");
    down = false;
    fireEvent.change(screen.getByLabelText("Kommentar til Utestående"), { target: { value: "to" } });
    await act(() => vi.advanceTimersByTimeAsync(20000));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(calls.filter((c) => c.at.startsWith("PATCH")).pop()!.body).toEqual({ summary: "en", comments: { owed: "to" } });
  });

  it("saves the last words before it freezes the figures", async () => {
    const { calls, user } = open(draft(), (at) => ({ body: at.includes("/prepare") ? ready() : {} }));
    await user.type(await screen.findByLabelText("Oppsummering"), "Bra");
    await user.click(screen.getByRole("button", { name: "Gjør klar" }));
    expect(await screen.findByRole("button", { name: "Gjør klar på nytt" })).toBeInTheDocument();
    const sent = calls.filter((c) => !c.at.startsWith("GET"));
    expect(sent.map((c) => c.at.split("?")[0])).toEqual(["PATCH /simple/reports/m1", "POST /simple/reports/m1/prepare"]);
    expect(sent[1].body).toEqual({ digest: "d1" });
    expect(screen.queryByLabelText("Oppsummering")).toBeNull();
  });

  it("does not freeze figures nobody has seen", async () => {
    const { user } = open(draft(), () => ({ status: 409, body: { detail: "The figures have changed" } }));
    await user.click(await screen.findByRole("button", { name: "Gjør klar" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Tallene har endret seg");
    expect(screen.getByRole("button", { name: "Gjør klar" })).toBeEnabled();
  });

  it("says in words what is missing from it", async () => {
    const failed = { at: "2026-12-10T05:00:00+00:00", loaded_at: "2026-12-03T05:00:00+00:00" };
    const sections: ReportSection[] = [
      { ...revenue, slug: "a", title: "A", limited: true, data_until: "2026-10-01" },
      { ...revenue, slug: "b", title: "B", problem: "coarser", grain: "quarter", value: null },
      { ...revenue, slug: "c", title: "C", problem: "hidden", value: null, checks: [] },
      { ...revenue, slug: "d", title: "D", value: null, changes: [], chart: null, table: null },
    ];
    open(draft({ refresh_failed: failed, sections }));
    expect(await screen.findByText(/Nye data ble ikke hentet 10. des. 2026.*data fra 3. des. 2026/)).toBeInTheDocument();
    expect(screen.getByText(/begrenset tilgang/)).toBeInTheDocument();
    expect(screen.getByText("Dataene går til og med oktober 2026.")).toBeInTheDocument();
    expect(screen.getByText("Svaret har ett tall per kvartal, og ikke noe for november 2026.")).toBeInTheDocument();
    expect(screen.getByText("Tallet er skjult av en tilgangsregel.")).toBeInTheDocument();
    expect(screen.getByText("Ingen tall for november 2026.")).toBeInTheDocument();
  });

  it("writes a share as percentage points", async () => {
    const share = { ...revenue, unit: "%", value: 84.5, changes: [{ kind: "previous" as const, period: OCT, value: 80, difference: 4.5, percent: 5.6 }] };
    open(draft({ sections: [share] }));
    expect(plain((await screen.findByRole("row", { name: /Oktober 2026/ })).textContent!)).toBe("Oktober 202680 %+4,50 prosentpoeng");
  });
});

describe("a prepared report", () => {
  it("shows markup in a comment as text", async () => {
    const text = "<img src=x onerror=alert(1)>\n<b>fet</b>";
    open(ready({ sections: [{ ...revenue, comment: text }] }));
    expect((await screen.findByText(/onerror/)).textContent).toBe(text);
    expect(document.querySelector("img[src]")).toBeNull();
  });

  it("makes a link that is shown once, and takes one back", async () => {
    const link = { id: "l1", token_hint: "wxyz", status: "active" as const, created_at: "", created_by: "ed", expires_at: "2027-01-09T06:00:00+00:00", view_count: 3, last_viewed_at: null };
    const { calls, user } = open(ready({ links: [link] }), (at) => ({ body: at.startsWith("POST") ? { link, path: "/r/key-wxyz", url: null } : {} }));
    await user.selectOptions(await screen.findByLabelText("Lenken virker i"), "7");
    await user.click(screen.getByRole("button", { name: "Lag en lenke" }));
    expect(await screen.findByLabelText("Ny lenke")).toHaveValue(`${window.location.origin}/r/key-wxyz`);
    expect(calls.find((c) => c.at.startsWith("POST"))!.body).toEqual({ days: 7 });
    expect(screen.getByText("Virker til 9. jan. 2027. Antall åpninger: 3.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Trekk tilbake lenken som slutter på wxyz" }));
    await waitFor(() => expect(calls.some((c) => c.at === "DELETE /simple/reports/m1/links/l1")).toBe(true));
    await waitFor(() => expect(screen.queryByLabelText("Ny lenke")).toBeNull());
  });

  it("offers a reader print and nothing else", async () => {
    window.print = vi.fn();
    const { user } = open(ready({ can: { edit: false, schedule: false } }));
    await screen.findByRole("heading", { level: 1 });
    const buttons = screen.getAllByRole("button");
    expect(buttons.map((b) => b.textContent)).toEqual(["Skriv ut eller lagre som PDF"]);
    await user.click(buttons[0]);
    expect(window.print).toHaveBeenCalled();
  });

  it("asks before it deletes", async () => {
    const { calls, user } = open(ready());
    await user.click(await screen.findByRole("button", { name: "Slett rapporten" }));
    expect(calls.some((c) => c.at.startsWith("DELETE"))).toBe(false);
    await user.click(screen.getByRole("button", { name: "Slett rapporten" }));
    await waitFor(() => expect(window.location.pathname).toBe("/simple/reports"));
  });

  it("schedules the next one", async () => {
    const { calls, user } = open(ready());
    await user.selectOptions(await screen.findByLabelText("Dag i måneden"), "5");
    await user.click(screen.getByRole("button", { name: "Lag den automatisk" }));
    await waitFor(() => expect(calls.find((c) => c.at === "POST /simple/reports/m1/schedule")?.body).toEqual({ day: 5, hour: 6 }));
  });
});

describe("the list", () => {
  it("separates drafts to review from prepared reports", async () => {
    const card = { id: "m1", title: "Møterapport", company: "Fjord AS", period: NOV, state: "draft", prepared_at: null, review: true };
    const schedule = { id: "p1", title: "Møterapport", period_kind: "month", day: 10, hour: 6, next_run_at: "2027-01-10T05:00:00+00:00", scheduler_runs: false };
    serve(() => ({
      body: { reports: [card, { ...card, id: "m2", state: "ready", review: false, prepared_at: "2026-11-10T06:00:00+00:00", period: OCT }],
              schedules: [schedule], has_answers: true, can: { edit: true, schedule: true } },
    }));
    show(<Reports />);
    expect(await screen.findByRole("link", { name: /november 2026.*Klar til gjennomgang/ })).toHaveAttribute("href", "/simple/reports/m1");
    expect(screen.getByRole("link", { name: /oktober 2026.*Klargjort 10. nov. 2026/ })).toBeInTheDocument();
    expect(screen.getByText(/Den 10. hver måned kl. 06.00/)).toHaveTextContent("Serveren starter ingen jobber av seg selv");
  });
});

describe("setting up", () => {
  const choices = {
    title: "Møterapport",
    company: "Fjord AS",
    period: NOV.id,
    periods: [NOV, OCT, { id: "ytd:2026-11", kind: "ytd", start: "2026-01-01", end: "2026-12-01" }],
    answers: [
      { slug: "a", title: "Omsetning", kind: "period", split: false, failed: false, selected: true },
      { slug: "b", title: "Utestående", kind: "as_of", split: true, failed: false, selected: true },
      { slug: "c", title: "Margin", kind: "period", split: false, failed: true, selected: false },
    ],
  };

  it("starts from the last closed month and sends the answers in their new order", async () => {
    const calls = serve((at) => ({ body: at.startsWith("POST") ? { id: "m9" } : choices }));
    const user = userEvent.setup();
    show(<ReportSetup id={null} />);
    expect(await screen.findByLabelText("Periode")).toHaveValue("month:2026-11");
    const down = screen.getByRole("button", { name: "Flytt Omsetning ned" });
    await user.click(down);
    expect(down).toHaveFocus();
    expect(screen.getByRole("status")).toHaveTextContent("Omsetning er nummer 2 av 3");
    await user.selectOptions(screen.getByLabelText("Periode"), "ytd:2026-11");
    await user.click(screen.getByRole("button", { name: "Lag utkastet" }));
    await waitFor(() => expect(window.location.pathname).toBe("/simple/reports/m9"));
    expect(calls.find((c) => c.at.startsWith("POST"))!.body).toEqual({
      title: "Møterapport", company: "Fjord AS", period: "ytd:2026-11", answers: ["b", "a"],
    });
  });

  it("asks for at least one answer", async () => {
    const calls = serve(() => ({ body: { ...choices, answers: [{ ...choices.answers[0], selected: false }] } }));
    const user = userEvent.setup();
    show(<ReportSetup id={null} />);
    await user.click(await screen.findByRole("button", { name: "Lag utkastet" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Velg minst ett svar.");
    expect(calls.some((c) => c.at.startsWith("POST"))).toBe(false);
  });

  it("opens an existing report with its own choices first", async () => {
    serve((at) => ({ body: at.startsWith("GET /simple/reports/new") ? choices : draft({ sections: [{ ...owed, slug: "b", title: "Utestående" }], period: { id: "month:2020-01", kind: "month", start: "2020-01-01", end: "2020-02-01" } }) }));
    show(<ReportSetup id="m1" />);
    expect(await screen.findByLabelText("Periode")).toHaveValue("month:2020-01");
    const items = screen.getAllByRole("checkbox") as HTMLInputElement[];
    expect(items.map((x) => [x.closest("label")!.textContent!.slice(0, 5), x.checked])).toEqual([["Utest", true], ["Omset", false], ["Margi", false]]);
  });
});

describe("the shared page", () => {
  const shared = () => {
    const { title, company, period, summary, locale, sections, refresh_failed } = draft();
    return { title, company, period, summary, locale, sections, refresh_failed, prepared_at: "2026-12-10T06:00:00+00:00", expires_at: "2027-01-09T06:00:00+00:00" };
  };

  it("asks without a login and names nothing until the key is accepted", async () => {
    localStorage.setItem("havn_token", "secret");
    document.title = "havn";
    let answer: (v: any) => void = () => {};
    serve(() => new Promise((r) => (answer = r)));
    show(<SharedReport shareKey="k/1" />);
    await waitFor(() => expect(fetch).toHaveBeenCalled());
    const [url, init] = (fetch as any).mock.calls[0];
    expect(url).toBe("/api/simple/shared/k%2F1");
    expect(JSON.stringify(init)).not.toMatch(/secret|Authorization/);
    expect(document.title).toBe("havn");
    answer({ body: shared() });
    expect(await screen.findByRole("heading", { level: 1, name: "Møterapport" })).toBeInTheDocument();
    expect(document.title).toBe("Møterapport, november 2026, Fjord AS");
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Skriv ut eller lagre som PDF"]);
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

  it("offers another try when the server did not answer", async () => {
    let n = 0;
    serve(() => (n++ ? { body: shared() } : new Error("offline")));
    const user = userEvent.setup();
    show(<SharedReport shareKey="k" />);
    await user.click(await screen.findByRole("button"));
    expect(await screen.findByRole("heading", { name: "Møterapport" })).toBeInTheDocument();
  });
});
