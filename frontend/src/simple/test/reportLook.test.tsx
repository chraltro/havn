import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import Report from "../pages/Report";
import ReportSetup from "../pages/ReportSetup";
import { matchRoute } from "../route";
import type { Report as ReportData, ReportPeriod, ReportSection, SectionChoice } from "../types";
import { serve, show, type Handler } from "./helpers";

const NOV: ReportPeriod = { id: "month:2026-11", kind: "month", start: "2026-11-01", end: "2026-12-01" };
const USUAL: SectionChoice = { title: null, about: null, figure: true, compared: true, paper_rows: true, without: [], ore: false, caveat: true, chart: true, table: null, all_rows: false, checks: true, new_page: false, lines: false };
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

  it("can leave out the figure, the comparison and a column, and write amounts in full", async () => {
    const can = { about: true, caveat: false, chart: true, table: true, all_rows: false, checks: false, lines: true, figure: true, compared: true, ore: true };
    const columns = [{ name: "cost", label: "Kostnad" }, { name: "was_previous", label: "Oktober 2026" }];
    const { calls, user } = open(report({ sections: [section("a", { can, columns })] }));
    await user.click(await screen.findByRole("button", { name: "Tilpass" }));
    for (const name of ["Tallet øverst", "Sammenligning med andre perioder og budsjett", "Beløp med øre", "Oktober 2026"]) await user.click(screen.getByRole("checkbox", { name }));
    await waitFor(() => expect(sent(calls).map((s) => s.choices.sections.a)).toEqual([{ figure: false }, { compared: false }, { ore: true }, { without: ["was_previous"] }]));
  });

  it("prints no table that was not chosen, and only the lines on the page where that is chosen", async () => {
    const names = Array.from({ length: 14 }, (_, i) => [`Kunde ${i}`, 100 - i, null]);
    const long = { ...table, rows: names, row_count: 14, ends: [10, 0] as [number, number] };
    const picture = { x: "account", form: "bars", grain: null, rows: names.slice(0, 10).map((r) => [r[0], r[1]]), series: [{ name: "cost", metric: "cost", unit: null, panel: 0, mark: "column", rest: false }] } as any;
    open(ready({ sections: [section("a", { table: long, picture, chart: null, show_table: false, numbers: null })] }));
    await screen.findByRole("button", { name: "Vis alle 14" });
    expect(screen.queryByRole("table", { name: /Kostnader a/ })).toBeNull();
    expect(document.querySelectorAll(".sv-printonly tbody tr")).toHaveLength(0);
    cleanup();
    open(ready({ sections: [section("a", { table: long, picture, chart: null, show_table: true, numbers: null })] }));
    await screen.findAllByText("Kunde 9");
    expect(document.querySelectorAll("tr.sv-printonly")).toHaveLength(4);
    cleanup();
    open(ready({ sections: [section("a", { table: long, picture, chart: null, show_table: true, numbers: null, paper_rows: false })] }));
    await screen.findAllByText("Kunde 9");
    expect(document.querySelectorAll("tr.sv-printonly")).toHaveLength(0);
    expect(screen.getByText(/^(Viser )?10 av 14/).closest(".sv-noprint")).toBeNull();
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
    const part = await screen.findByRole("region", { name: "Budsjett" });
    expect(within(part).getAllByRole("row").slice(1).map((r) => r.textContent)).toEqual(["Cost150", "Budsjett200", "Avvik−50", "Avvik i prosent−25\u00a0%"]);
    expect(screen.queryByText(/sammenlignet med et budsjett/)).toBeNull();
    cleanup();
    // The answer's own figure is the deviation: nothing is taken from it once more.
    open(ready({ sections: [section("a", { value: -50, budget: { value: 200, difference: -50, percent: -25, actual: 150, label: "Salg", deviates: true } })] }));
    const same = await screen.findByRole("region", { name: "Budsjett" });
    expect(within(same).getAllByRole("row").slice(1).map((r) => r.textContent)).toEqual(["Salg150", "Budsjett200", "Avvik−50", "Avvik i prosent−25\u00a0%"]);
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

  it("has key figures from a dashboard side by side, and says once what holds for all of them", async () => {
    const figure = (slug: string, over: Partial<ReportSection> = {}) =>
      section(slug, { kind: "tile", metric: undefined, value: null, chart: null, table: null, numbers: null, dated: false, tile: { id: slug, title: slug, source: "metric", form: "figure", value: 5, look: {}, points: [], trust: null, problem: null } as any, ...over });
    open(ready({ sections: [section("a"), figure("b"), figure("c"), figure("d", { new_page: true })] }));
    await screen.findByRole("heading", { level: 1 });
    const together = [...document.querySelectorAll(".sv-figures")];
    expect(together.map((x) => [...x.querySelectorAll("h2")].map((h) => h.textContent))).toEqual([["2. Kostnader b", "3. Kostnader c"]]);
    expect(within(together[0] as HTMLElement).getAllByText(/ikke perioden i rapporten/)).toHaveLength(1);
    expect(document.querySelectorAll(".sv-new-page h2")).toHaveLength(1);
  });

  it("says once on paper that the checks agree, and leaves out the rows with nothing in them", async () => {
    const pass = { id: "metric_a", label: "Sum", status: "pass", detail: "" } as any;
    const warn = { id: "metric_b", label: "Mangler", status: "warn", detail: "Noe mangler" } as any;
    const zeros = { ...table, rows: [...table.rows, ["A", 0, 0], ["B", 0, null], ["C", 0, 0]], row_count: 5 };
    open(ready({ sections: [section("a", { checks: [pass], table: zeros }), section("b", { checks: [pass, warn] })] }));
    await screen.findByRole("heading", { level: 1 });
    expect([...document.querySelectorAll(".sv-checked")].map((x) => x.classList.contains("sv-noprint"))).toEqual([true, false]);
    expect(document.querySelector(".sv-about-all .sv-printonly")).toHaveTextContent("Alle kontroller stemmer for del 1.");
    const rows = [...document.querySelectorAll("#sv-part-1 .sv-short tbody tr")];
    expect(rows.map((r) => r.classList.contains("sv-noprint"))).toEqual([false, false, true, true, true]);
    expect(screen.getByText("Ikke skrevet ut: 3 til med 0 i alle kolonner.")).toHaveClass("sv-printonly");
  });

  it("puts what it is at the bottom of every page while it is printed", async () => {
    open(ready({ title: 'A "b" </style>' }));
    await screen.findByRole("heading", { level: 1 });
    const added = () => [...document.querySelectorAll("style")].map((s) => s.textContent).find((s) => s?.includes("@bottom-left"));
    expect(added()).toBeUndefined();
    const append = vi.spyOn(document.head, "append").mockImplementation(() => {});
    // The heading can be there a moment before the page listens for a print.
    await vi.waitFor(() => {
      window.dispatchEvent(new Event("beforeprint"));
      const last = append.mock.lastCall?.[0] as HTMLElement | undefined;
      expect(last?.textContent).toContain('"Fjord AS. A \\22 b\\22  \\3c \\2f style\\3e , november 2026"');
    });
    append.mockRestore();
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

  it("opens the rows behind a number, also one from the month before", async () => {
    const drill = { params: ["account", "period"], opens: ["cost"], period: "2026-11-01", was: { was_previous: "2026-10-01" } };
    const rows = { columns: [{ name: "voucher", type: "VARCHAR" }, { name: "cost", type: "DOUBLE" }], rows: [["B1", 90]], row_count: 1, truncated: false, aggregate: "sum", measure_column: "cost", aggregate_value: 90, chain: [] };
    const { calls, user } = open(ready({ sections: [section("a", { drill })] }), (at) => (at.includes("/drill/") ? { body: { ...rows, repeated: "Ordre N1 har samme linje to ganger. Se på den." } } : { body: {} }));
    await user.click(await screen.findByRole("button", { name: /^90/ }));
    expect(await screen.findByText("B1")).toBeTruthy();
    expect(screen.getByText(/Ordre N1 har samme linje/)).toBeTruthy();
    const asked = new URLSearchParams(calls.find((x) => x.at.includes("/drill/a?"))!.at.split("?")[1]);
    expect([asked.get("account"), asked.get("period")]).toEqual(["Husleie", "2026-10-01"]);
    // The figure over the table has no account to ask for.
    expect(screen.queryByRole("button", { name: /^150/ })).toBeNull();
  });

  it("says so where the rows have the number worked out already", async () => {
    const drill = { params: ["account"], opens: ["cost"], period: null, was: {} };
    const rows = { columns: [{ name: "account", type: "VARCHAR" }, { name: "cost", type: "DOUBLE" }], rows: [["Husleie", 100]], row_count: 1, truncated: false, aggregate: "sum", measure_column: "cost", aggregate_value: 100, saved: true, chain: [] };
    const { user } = open(ready({ sections: [section("a", { drill })] }), (at) => (at.includes("/drill/") ? { body: rows } : { body: {} }));
    await user.click(await screen.findByRole("button", { name: /^100/ }));
    expect(await screen.findByText(/der tallet alt er regnet ut/)).toBeTruthy();
    expect(screen.queryByText(/det samme som tallet/)).toBeNull();
  });

  it("says when each part was checked where they were not checked at once", async () => {
    const at = (time: string) => `2026-12-29T${time}:00+00:00`;
    open(ready({ sections: [section("a", { checked_at: at("02:56") }), section("b", { checked_at: at("02:56") }), section("c", { checked_at: at("03:12") })] }));
    expect(await screen.findByText(/Kontrollene ble gjort .*\(del 1 og 2\) og .*\(del 3\)\. De sier/)).toBeTruthy();
  });

  it("says which version it is and what changed since the one before", async () => {
    const versions = [{ version: 2, prepared_at: "2026-12-12T06:00:00+00:00", prepared_by: "ed" }, { version: 1, prepared_at: "2026-12-10T06:00:00+00:00", prepared_by: "ed" }];
    const calls = serve((at) => ({ body: at.includes("version=1") ? ready({ sections: [section("a", { value: 140 })] }) : ready({ sections: [section("a")], versions, revised: { number: 2, first: versions[1].prepared_at } }) }));
    show(<Report id="m1" />);
    expect(await screen.findByText(/Klargjort .*\. Versjon 2$/)).toBeTruthy();
    expect(await screen.findByText("Kostnader a: 140 er blitt 150.")).toBeTruthy();
    expect(calls.filter((x) => x.at.includes("version=1"))).toHaveLength(1);
  });

  it("puts the rows in another order on the screen and not on the paper", async () => {
    const { user } = open(ready({ sections: [section("a")] }));
    const costs = () => screen.getByText("Husleie").closest("table")!;
    const first = () => costs().rows[1].textContent;
    await screen.findByText("Husleie");
    expect(first()).toContain("Husleie");
    await user.click(within(costs()).getByText("Oktober 2026"));
    await user.click(within(costs()).getByText("Oktober 2026"));
    expect(first()).toContain("Reklame");
    window.dispatchEvent(new Event("beforeprint"));
    await waitFor(() => expect(first()).toContain("Husleie"));
    window.dispatchEvent(new Event("afterprint"));
    await waitFor(() => expect(first()).toContain("Reklame"));
  });
});

describe("a tick in Customize", () => {
  it("shows at once, and the next one builds on it", async () => {
    const { calls, user } = open(report(), (at) => (at.startsWith("GET") ? new Promise<never>(() => {}) : { body: {} }));
    await user.click((await screen.findAllByText("Tilpass"))[0]);
    const box = (name: string) => screen.getAllByLabelText(name)[0] as HTMLInputElement;
    const before = box("Graf").checked;
    await user.click(box("Graf"));
    expect(box("Graf").checked).toBe(!before);
    await waitFor(() => expect(sent(calls).length).toBeGreaterThan(0));
  });
});

describe("the month of a report", () => {
  it("is said not to be locked where the report is prepared, and is locked there", async () => {
    const kept = { month: "2026-10", by: "ingrid", at: null, months: ["2026-10"] };
    const { calls, user } = open(report({ open_month: "2026-10" }), (at) => (at.startsWith("PUT /simple/settings/locked") ? { body: kept } : { body: {} }));
    expect(await screen.findByText(/^Oktober 2026 er ikke låst/)).toBeTruthy();
    await user.click(screen.getByText("Lås til og med oktober 2026"));
    expect(await screen.findByText(/^Oktober 2026 er låst/)).toBeTruthy();
    expect(calls.find((c) => c.at.includes("/settings/locked"))?.body).toEqual({ month: "2026-10" });
  });
});

describe("writing beside the lines", () => {
  it("goes to the line under on Enter, and keeps a number on one line on paper", async () => {
    const { user } = open(report({ summary: "Vi skylder 112 888 kr og 4,5 % rente fra 2026 312.", sections: [section("a", { notes: ["", ""], keys: ["k1", "k2"], choices: { ...USUAL, lines: true } })] }));
    const first = await screen.findByLabelText(/Husleie/);
    await user.type(first, "Som avtalt{Enter}");
    expect(screen.getByLabelText(/Reklame/)).toHaveFocus();
    await user.keyboard("{Shift>}{Enter}{/Shift}");
    expect(first).toHaveFocus();
    expect(document.querySelector(".sv-typed")!.textContent).toContain("112\u00a0888\u00a0kr og 4,5\u00a0%");
  });
});
