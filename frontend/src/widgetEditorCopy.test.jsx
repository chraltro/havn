import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, act, within } from "@testing-library/react";
import editor from "./WidgetEditor.jsx?raw";
import stills from "./StillForm.jsx?raw";
import interactions from "./WidgetInteractions.jsx?raw";
import formats from "./NumberFormat.jsx?raw";
import totals from "./ColumnTotals.jsx?raw";
import figures from "./MetricPicker.jsx?raw";
import units from "./UnitNumber.jsx?raw";

const parts = Object.values(import.meta.glob("./widgetEditor/*.{js,jsx}", { query: "?raw", import: "default", eager: true })).join("\n");
const source = editor + parts + stills + interactions + formats + totals + figures + units;

vi.mock("./api", () => ({
  api: {
    getCurrency: () => Promise.resolve({ set: null, used: "NOK" }), listTables: vi.fn(), describeTable: vi.fn(), sampleTable: vi.fn(), runQuery: vi.fn() },
}));

const { api } = await import("./api");
const { default: DashboardContext } = await import("./DashboardContext");
const { default: WidgetEditor } = await import("./WidgetEditor");
const { AGG_OPTIONS, FILTER_OPS, DATE_GROUPING_OPTIONS } = await import("./widgetEditor/query");
const { MAP_LISTS } = await import("./widgetEditor/MapFields");
const { HOWS } = await import("./ColumnTotals");
const { CHART_TYPES } = await import("./charts/types");
const { LANGUAGE_KEY, chooseLanguage } = await import("./simple/language");
const { NB, translated } = await import("./widgetEditorCopy");

const SQL_CHART = {
  id: "w1", widget_type: "chart", chart_type: "bar", title: "Orders", sql_query: "SELECT 1",
  config: {}, position: { x: 1, y: 1, w: 8, h: 4 }, cache_ttl: 0,
};
const NEW_CHART = {
  widget_type: "chart", chart_type: "bar", title: "", sql_query: "", config: { page_id: "main" },
  position: { x: 1, y: 1, w: 6, h: 3 }, filters: [], cache_ttl: 0, sort_order: 0,
};

let ctx;

async function renderEditor(widget, props = {}) {
  const result = render(
    <DashboardContext.Provider value={ctx}>
      <WidgetEditor widget={widget} onClose={vi.fn()} onSave={vi.fn()} {...props} />
    </DashboardContext.Provider>,
  );
  await act(async () => {});
  return result;
}

beforeEach(() => {
  ctx = { dashboard: { id: "d1", settings: {} }, addWidget: vi.fn(), updateWidget: vi.fn(), refreshWidget: vi.fn() };
  api.listTables.mockImplementation(() => Promise.resolve([{ schema: "gold", name: "orders" }]));
  api.describeTable.mockImplementation(() => Promise.resolve({ columns: [
    { name: "category", type: "VARCHAR" }, { name: "amount", type: "DOUBLE" }, { name: "invoice_date", type: "DATE" },
  ] }));
  api.sampleTable.mockImplementation(() => Promise.resolve(null));
  api.runQuery.mockImplementation(() => Promise.resolve({ columns: [], rows: [] }));
});

afterEach(() => {
  localStorage.removeItem(LANGUAGE_KEY);
  vi.restoreAllMocks();
});

describe("the widget editor in Norwegian", () => {
  beforeEach(() => localStorage.setItem(LANGUAGE_KEY, "nb"));

  it("says its headings, buttons and choices in Norwegian", async () => {
    await renderEditor({ ...SQL_CHART, sql_query: " " });
    expect(screen.getByRole("heading", { name: "Rediger flis" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Lagre endringene" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Avbryt" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Lukk" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Kjør forhåndsvisning/ })).toBeInTheDocument();
    expect(screen.getByText("Forhåndsvisning")).toBeInTheDocument();
    expect(screen.getByText("Skriv en spørring og trykk Ctrl+Enter")).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Tittel" })).toHaveValue("Orders");
    expect(screen.getByRole("button", { name: /Diagram$/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Tabell$/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Nøkkeltall$/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stablede søyler" })).toHaveAttribute("title", "Søyler som viser hva hver sum består av.");
    for (const section of ["Bakgrunn", "Farger", "Akser", "Tekststørrelse", "Tallformat", "Datoformat", "Tall i diagrammet", "Referanselinjer", "Referanseområder"])
      expect(screen.getByRole("button", { name: section })).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByText("Save changes")).toBeNull();
    expect(screen.queryByText("Preview")).toBeNull();
  });

  it("says the dashboard's period in Norwegian, typed and chosen", async () => {
    await renderEditor({ ...SQL_CHART, config: { periodColumn: "invoice_date" } });
    expect(screen.getByText("Dashbordets periode")).toBeInTheDocument();
    expect(screen.getByLabelText("Datokolonnen som dashbordets periode leses mot")).toHaveValue("invoice_date");
    expect(screen.getByText("Viser radene med dato i perioden som er valgt for dashbordet, her og i den enkle visningen.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Datokolonnen som dashbordets periode leses mot"), { target: { value: "" } });
    expect(screen.getByText("Viser de samme radene uansett hvilken periode som er valgt for dashbordet.")).toBeInTheDocument();
  });

  it("builds a chart from a table in Norwegian", async () => {
    await renderEditor(NEW_CHART);
    expect(screen.getByRole("heading", { name: "Legg til flis" })).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Søk i tabeller ...")).toBeInTheDocument();
    expect(screen.getByText("Velg en tabell for å begynne")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /orders$/ }));
    await act(async () => {});
    for (const text of ["Kolonner", "Hurtigvalg:", "Sum per kategori", "Beregnede felt", "Filter", "Ingen filter er satt", "Sortering", "Antall rader", "Diagramtype", "Tekst på aksene"])
      expect(screen.getByText(text)).toBeInTheDocument();
    const period = screen.getByLabelText("Datokolonnen som dashbordets periode leses mot");
    expect(within(period).getAllByRole("option").map((o) => o.textContent)).toEqual(["Følger ikke perioden", "Følger perioden, etter invoice_date"]);
    expect(screen.getByRole("button", { name: "Legg til på dashbordet" })).toBeInTheDocument();
  });

  it("asks before edits are thrown away, in Norwegian", async () => {
    const showConfirm = vi.fn().mockResolvedValue(false);
    await renderEditor(SQL_CHART, { showConfirm });
    const title = screen.getByRole("textbox", { name: "Tittel" });
    fireEvent.change(title, { target: { value: "Renamed" } });
    await act(async () => { fireEvent.keyDown(title, { key: "Escape" }); });
    expect(showConfirm).toHaveBeenCalledWith("Forkast endringer", "Vil du forkaste endringene i denne flisen?", "Forkast", true);
  });

  it("follows the language when it is chosen while the editor is open", async () => {
    await renderEditor(SQL_CHART);
    await act(async () => chooseLanguage("en"));
    expect(screen.getByRole("heading", { name: "Edit Widget" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeInTheDocument();
  });
});

describe("the widget editor for everyone else", () => {
  it("is in English when no language was chosen, and when English was", async () => {
    const { unmount } = await renderEditor(SQL_CHART);
    expect(screen.getByRole("heading", { name: "Edit Widget" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Palette" })).toBeInTheDocument();
    unmount();
    localStorage.setItem(LANGUAGE_KEY, "en");
    await renderEditor(SQL_CHART);
    expect(screen.getByRole("button", { name: "Save changes" })).toBeInTheDocument();
  });

  it("gives the English text back as it stands", () => {
    for (const text of Object.keys(NB)) {
      expect(translated("en", text)).toBe(text);
      expect(translated(undefined, text)).toBe(text);
    }
    expect(translated("en", "Follows the period, by {col}", { col: "d" })).toBe("Follows the period, by d");
    expect(translated("nb", "Follows the period, by {col}", { col: "d" })).toBe("Følger perioden, etter d");
    expect(translated("nb", "invoice_date")).toBe("invoice_date");
    expect(translated("nb", "constructor")).toBe("constructor");
  });
});

/** Every text the editor hands to `tr`: those written out where they are shown, and those that come from a list. */
function used() {
  const written = (pattern) => [...source.matchAll(pattern)].map((m) => JSON.parse(`"${m[1]}"`));
  return new Set([
    ...written(/\btr\(\s*"((?:[^"\\]|\\.)*)"/g),
    ...written(/sectionHeader\("\w+", "((?:[^"\\]|\\.)*)"\)/g),
    // Shown through tr() from a name: the kinds of chart, the lists of options, and words made from a setting.
    ...CHART_TYPES.flatMap((type) => [type.label, type.desc, type.group]),
    ...[...AGG_OPTIONS, ...FILTER_OPS, ...DATE_GROUPING_OPTIONS].map((option) => option.label),
    ...DATE_GROUPING_OPTIONS.map((option) => option.value).filter(Boolean),
    ...["Chart", "KPI Card", "Table", "Text", "Color", "Size", "Solid", "Dashed", "Dotted", "Above", "Center", "Below", "answer", "metric"],
    ...["Plain", "Compact (K/M/B)", "Percentage", "Currency", "Thousands", "Millions", "Billions", "Share of the whole", "Total of a stack"],
    ...MAP_LISTS.flatMap(([, called, all]) => [called, ...all.map(([, name]) => name)]),
    ...written(/\btext\("\w+", "((?:[^"\\]|\\.)*)", "/g),
    ...written(/\btext\("\w+", "(?:[^"\\]|\\.)*", "((?:[^"\\]|\\.)*)"/g),
    ...HOWS.map(([, name]) => name),
  ]);
}

describe("the Norwegian texts", () => {
  it("are there for every text the editor shows", () => {
    const texts = used();
    expect(texts.size).toBeGreaterThan(200);
    expect([...texts].filter((text) => !NB[text])).toEqual([]);
  });

  it("are all in use, and none of them is empty", () => {
    const texts = used();
    expect(Object.keys(NB).filter((text) => !texts.has(text))).toEqual([]);
    for (const [text, nb] of Object.entries(NB)) expect(nb.trim(), text).not.toBe("");
  });

  it("fill in what the English fills in", () => {
    const blanks = (text) => (text.match(/\{\w+\}/g) || []).sort();
    for (const [text, nb] of Object.entries(NB)) expect(blanks(nb), text).toEqual(blanks(text));
  });

  it("are plain: no dash for a pause, no slanted type, none of the words that sell", () => {
    for (const nb of Object.values(NB).filter((text) => !text.includes("**"))) {
      expect(nb).not.toMatch(/[\u2014\u2013]|<i>|<em>|\*/);
      expect(nb.toLowerCase()).not.toMatch(/sømløs|banebrytende|skreddersydd|neste nivå/);
    }
  });
});
