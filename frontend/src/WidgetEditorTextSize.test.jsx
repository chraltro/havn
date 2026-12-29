import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import React from "react";
import { render, screen, fireEvent, act } from "@testing-library/react";

vi.mock("./api", () => ({
  api: {
    getCurrency: () => Promise.resolve({ set: null, used: "NOK" }),
    listTables: vi.fn(() => Promise.resolve([])),
    describeTable: vi.fn(() => Promise.resolve({ columns: [] })),
    sampleTable: vi.fn(() => Promise.resolve(null)),
    runQuery: vi.fn(() => Promise.resolve({ columns: [], rows: [] })),
  },
}));

const { default: DashboardContext } = await import("./DashboardContext");
const { default: WidgetEditor } = await import("./WidgetEditor");

const CHART = {
  id: "w1", widget_type: "chart", chart_type: "bar", title: "Orders", sql_query: "SELECT 1",
  config: { showDataLabels: true }, position: { x: 1, y: 1, w: 8, h: 4 }, cache_ttl: 0,
};

let ctx;

async function open(widget) {
  render(
    <DashboardContext.Provider value={ctx}>
      <WidgetEditor widget={widget} onClose={vi.fn()} onSave={vi.fn()} />
    </DashboardContext.Provider>,
  );
  await act(async () => {});
  fireEvent.click(screen.getByRole("button", { name: "Text size" }));
  return screen.getByRole("combobox", { name: "Text size" });
}

async function saved() {
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Save changes" })); });
  return ctx.updateWidget.mock.calls.at(-1)[1].config;
}

beforeEach(() => {
  ctx = { dashboard: { id: "d1", settings: {} }, addWidget: vi.fn(), updateWidget: vi.fn(() => Promise.resolve(null)), refreshWidget: vi.fn() };
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("the size of a chart's text in the widget editor", () => {
  it("is normal until one is chosen, and is saved with the widget", async () => {
    const select = await open(CHART);
    expect(select).toHaveValue("normal");
    expect([...select.options].map((o) => o.textContent)).toEqual(["Small", "Normal", "Large", "Very large", "In points"]);

    fireEvent.change(select, { target: { value: "large" } });
    expect(select).toHaveValue("large");
    expect(await saved()).toEqual({ showDataLabels: true, textSize: "large" });
  });

  it("shows the size a widget has, and takes it away with Normal", async () => {
    const select = await open({ ...CHART, config: { textSize: "small" } });
    expect(select).toHaveValue("small");

    fireEvent.change(select, { target: { value: "normal" } });
    expect(JSON.parse(JSON.stringify(await saved()))).toEqual({});
  });
});

it("shows an amount in the project's currency until another is written", async () => {
  await open({ ...CHART, config: { numberFormat: "currency" } });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Number Format" })); });
  const code = screen.getByRole("textbox", { name: "Currency code" });
  expect(code).toHaveValue("");
  expect(code).toHaveAttribute("placeholder", "NOK");
  fireEvent.change(code, { target: { value: "sek" } });
  expect(await saved()).toMatchObject({ numberFormat: "currency", currency: "SEK" });
});
