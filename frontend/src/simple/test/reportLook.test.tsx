import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Report from "../pages/Report";
import ReportSetup from "../pages/ReportSetup";
import { matchRoute } from "../route";
import type { Report as ReportData, ReportPeriod, ReportSection, SectionChoice } from "../types";
import { serve, show, type Handler } from "./helpers";

const NOV: ReportPeriod = { id: "month:2026-11", kind: "month", start: "2026-11-01", end: "2026-12-01" };
const USUAL: SectionChoice = { title: null, about: null, caveat: true, chart: true, table: null, all_rows: false, checks: true, new_page: false, lines: false };
const table = {
  columns: [{ name: "account", type: "VARCHAR" }, { name: "cost", type: "DOUBLE" }, { name: "was_previous", type: "DOUBLE", label: "Oktober 2026" }],
  rows: [["Husleie", 100, 90], ["Reklame", 50, 27]],
  row_count: 2,
  truncated: false,
};
const points: [string, number][] = [["2026-10-01", 117], ["2026-11-01", 150]];

const section = (slug: string, over: Partial<ReportSection> = {}): ReportSection => ({
  slug, title: `Kostnader ${slug}`, comment: "", checks: [], limited: false, problem: null, kind: "period", metric: "cost", value: 150, changes: [], unit: null,
  chart: { form: "columns", grain: "month", points }, table, budget: null, about: "Alle kostnader på konto 4000 til 8999.",
  numbers: { columns: [{ name: "month", type: "DATE" }, { name: "cost", type: "DOUBLE" }], rows: points, row_count: 2, truncated: false },
  choices: USUAL, can: { about: true, caveat: false, chart: true, table: true, all_rows: false, checks: false, lines: true },
  usual: { title: `Kostnader ${slug}`, about: "Alle kostnader på konto 4000 til 8999." }, ...over,
});

const report = (over: Partial<ReportData> = {}): ReportData => ({
  id: "m1", title: "Møterapport", company: "Fjord AS", period: NOV, summary: "", locale: "nb", sections: [section("a"), section("b")], refresh_failed: null,
  prepared_at: null, prepared_by: null, state: "draft", digest: "d1", newer_data: false, schedule: null, links: [], sharing: { enabled: true, days: [30] },
  can: { edit: true, schedule: false }, appendix: { figures: true, checks: false }, author: "Ingrid Berg", wrote: null, versions: [], ...over,
});
const ready = (over: Partial<ReportData> = {}) => report({ state: "ready", prepared_at: "2026-12-10T06:00:00+00:00", digest: null, ...over });

function open(data: ReportData, more: Handler = () => ({ body: {} }), version?: number) {
  const calls = serve((at, init) => (at.startsWith("GET /simple/reports/m1?") ? { body: data } : more(at, init)));
  show(<Report id="m1" version={version} />);
  return { calls, user: userEvent.setup() };
}
const sent = (calls: { at: string; body?: any }[]) => calls.filter((c) => c.at.startsWith("PATCH")).map((c) => c.body);

beforeEach(() => {
  window.scrollTo = vi.fn() as any;
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

describe("what a part shows", () => {
  it("is chosen behind one line in the draft, and is not offered on a prepared report", async () => {
    const { calls, user } = open(report());
    const tune = (await screen.findAllByRole("button", { name: "Tilpass" }))[1];
    expect(screen.queryByLabelText("Overskrift")).toBeNull();
    await user.click(tune);
    await user.click(screen.getByRole("checkbox", { name: "Graf" }));
    await waitFor(() => expect(sent(calls)).toEqual([{ choices: { sections: { b: { chart: false } } } }]));
    const name = screen.getByLabelText("Overskrift");
    await user.clear(name);
    await user.type(name, "Husleie og reklame");
    expect(sent(calls)).toHaveLength(1);
    await user.tab();
    await waitFor(() => expect(sent(calls)[1]).toEqual({ choices: { sections: { b: { title: "Husleie og reklame" } } } }));
    cleanup();
    open(ready());
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByRole("button", { name: "Tilpass" })).toBeNull();
  });

  it("lets a comment be written beside a line", async () => {
    const lines = section("a", { choices: { ...USUAL, lines: true }, keys: ["k1", "k2"], notes: ["", "Kampanje"] });
    const { calls, user } = open(report({ sections: [lines] }));
    const field = await screen.findByLabelText("Kommentar til Husleie");
    expect(screen.getByLabelText("Kommentar til Reklame")).toHaveValue("Kampanje");
    await user.type(field, "Ny avtale");
    expect(field).toHaveValue("Ny avtale");
    await waitFor(() => expect(sent(calls)).toEqual([{ choices: { sections: { a: { notes: { k1: "Ny avtale" } } } } }]));
    cleanup();
    open(ready({ sections: [section("a", { notes: ["Ny avtale", ""] })] }));
    expect(within(await screen.findByRole("row", { name: /Husleie/ })).getByText("Ny avtale")).toBeInTheDocument();
  });

  it("shows the budget among what the figure is compared with", async () => {
    open(ready({ sections: [section("a", { budget: { value: 200, difference: -50, percent: -25 } })] }));
    expect((await screen.findByRole("row", { name: /Budsjett/ })).textContent).toMatch(/Budsjett200−50−25/);
    expect(screen.queryByText(/sammenlignet med et budsjett/)).toBeNull();
    cleanup();
    open(ready());
    expect(await screen.findByText("Ingen av tallene er sammenlignet med et budsjett.")).toBeInTheDocument();
  });
});

describe("the whole report", () => {
  it("says who stands behind it and whose words they are", async () => {
    open(ready({ wrote: "model" }));
    expect(await screen.findByText(/^Utarbeidet av Ingrid Berg. Klargjort/)).toBeInTheDocument();
    expect(screen.getByText("Kommentarene er skrevet av en språkmodell og godkjent av Ingrid Berg.")).toBeInTheDocument();
  });

  it("numbers its parts, and lists them from four", async () => {
    open(ready());
    expect(await screen.findByRole("heading", { name: "2. Kostnader b" })).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Innhold" })).toBeNull();
    cleanup();
    open(ready({ sections: ["a", "b", "c", "d"].map((s) => section(s)) }));
    const list = await screen.findByRole("navigation", { name: "Innhold" });
    expect(within(list).getAllByRole("link").map((a) => [a.textContent, document.querySelector(a.getAttribute("href")!)?.tagName])[3]).toEqual(["4. Kostnader d", "SECTION"]);
  });

  it("has the numbers behind each chart at its end, folded on screen and in full on paper", async () => {
    open(ready());
    await screen.findByRole("heading", { level: 1 });
    const end = document.querySelector(".sv-appendix")!;
    expect(end.querySelector(".sv-noprint table")).toBeNull();
    expect(end.querySelectorAll(".sv-printonly table")).toHaveLength(2);
    expect(end.querySelector(".sv-printonly")).toHaveTextContent(/oktober 2026/i);
  });

  it("puts what it is at the bottom of every page while it is printed", async () => {
    open(ready({ title: 'A "b" </style>' }));
    await screen.findByRole("heading", { level: 1 });
    const added = () => [...document.querySelectorAll("style")].map((s) => s.textContent).find((s) => s?.includes("@bottom-left"));
    expect(added()).toBeUndefined();
    vi.spyOn(document.head, "append").mockImplementationOnce((node: any) => {
      expect(node.textContent).toContain('"Fjord AS. A \\22 b\\22  \\3c \\2f style\\3e , november 2026"');
    });
    window.dispatchEvent(new Event("beforeprint"));
    expect(document.head.append).toHaveBeenCalled();
  });
});

describe("earlier versions", () => {
  const versions = [{ version: 2, prepared_at: "2026-12-10T06:00:00+00:00", prepared_by: "ed" }, { version: 1, prepared_at: "2026-12-09T06:00:00+00:00", prepared_by: "ed" }];

  it("are behind one line, and there is none when it was prepared once", async () => {
    const { user } = open(ready({ versions }));
    await user.click(await screen.findByRole("button", { name: "Tidligere versjoner (1)" }));
    expect(screen.getByRole("link", { name: /9. des/ })).toHaveAttribute("href", "/simple/reports/m1?version=1");
    cleanup();
    open(ready({ versions: versions.slice(0, 1) }));
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByText(/Tidligere versjoner/)).toBeNull();
  });

  it("open as they were, and can be printed but not changed", async () => {
    expect(matchRoute("/simple/reports/m1", "?version=1")).toEqual({ page: "report", id: "m1", version: 1 });
    const { calls } = open(ready({ versions, version: 1 }), undefined, 1);
    expect(await screen.findByText(/tidligere versjon, slik den var/)).toBeInTheDocument();
    expect(calls[0].at).toContain("version=1");
    expect(screen.queryByRole("button", { name: /Slett|Gjør klar/ })).toBeNull();
    expect(screen.getByRole("link", { name: "Til den nyeste" })).toHaveAttribute("href", "/simple/reports/m1");
  });
});

describe("a new report from a dashboard", () => {
  const choices = {
    title: "Ledelse", company: "Fjord AS", period: NOV.id, periods: [NOV], can_describe: true, author: "", boards: [{ id: "d1", title: "Ledelse" }],
    answers: [
      { slug: "@tile:d1/w1", title: "Min graf", kind: "tile", split: false, failed: false, selected: true },
      { slug: "a", title: "Kunder", kind: "period", split: false, failed: false, selected: true, named: true },
      { slug: "b", title: "Andre", kind: "period", split: false, failed: false, selected: false, named: true },
    ],
  };

  it("takes its name, period, order and names, and says what is not checked", async () => {
    expect(matchRoute("/simple/reports/new", "?board=d1&period=2026-11")).toEqual({ page: "report_setup", id: null, board: "d1", period: "2026-11" });
    const calls = serve((at) => ({ body: at.startsWith("GET /simple/reports/new") ? choices : { id: "m2" } }));
    const user = userEvent.setup();
    show(<ReportSetup id={null} board="d1" period="2026-11" />);
    expect(await screen.findByLabelText("Start fra")).toHaveValue("d1");
    expect(calls[0].at).toContain("board=d1&period=2026-11");
    expect(screen.queryByLabelText("Beskriv rapporten")).toBeNull();
    expect(screen.getByText("Fra dashbordet. Tallene er ikke kontrollert.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Tilpass" }));
    await user.type(screen.getByLabelText("Utarbeidet av"), "Jonas L");
    await user.click(screen.getByRole("checkbox", { name: "Alle kontrollene" }));
    await user.click(screen.getByRole("button", { name: "Lag utkastet" }));
    await waitFor(() => expect(window.location.pathname).toBe("/simple/reports/m2"));
    expect(calls.find((c) => c.at.startsWith("POST"))!.body).toEqual({
      title: "Ledelse", company: "Fjord AS", period: NOV.id, answers: ["@tile:d1/w1", "a"],
      choices: { author: "Jonas L", appendix: { figures: true, checks: true }, sections: { a: { title: "Kunder" } } },
    });
  });
});
