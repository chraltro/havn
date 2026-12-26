import { afterEach, beforeEach, describe, it, expect, vi } from "vitest";
import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import { stubPhone } from "./testPhone";

const TABLE = { name: "orders", full_name: "gold.orders", type: "table", columns: [{ name: "id", type: "INTEGER" }] };
vi.mock("./api", () => ({
  api: {
    listMaskingPolicies: () => Promise.resolve([]),
    getStructuredDocs: () => Promise.resolve({ schemas: [{ name: "gold", tables: [TABLE] }] }),
    describeTable: () => Promise.resolve({ columns: TABLE.columns }),
    runQuery: () => Promise.resolve({ columns: ["id"], column_types: ["INTEGER"], rows: [[1]] }),
    listWikiPages: () => Promise.resolve([{ slug: "index", title: "Start", category: "Docs" }, { slug: "macros", title: "Macros", category: "Docs" }]),
    getWikiPage: (slug) => Promise.resolve({ slug, content: `Text of ${slug}` }),
  },
}));
vi.mock("./HintSystem", () => ({ useHintTriggerFn: () => () => {} }));

const { default: DocsPanel } = await import("./DocsPanel");
const { default: TablesPanel } = await import("./TablesPanel");
const { default: OutputPanel } = await import("./OutputPanel");
const { default: WideTable } = await import("./WideTable");

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  stubPhone();
});
afterEach(() => vi.unstubAllGlobals());

describe("panels on a phone", () => {
  it("Docs shows the list first, then one table with a way back", async () => {
    render(<DocsPanel />);
    fireEvent.click(await screen.findByRole("button", { name: /orders/ }));
    expect(screen.getByText("gold.orders")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /orders/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "All tables" }));
    expect(screen.getByRole("button", { name: /orders/ })).toBeInTheDocument();
  });

  it("Tables has a way back to the list", async () => {
    const onShowAll = vi.fn();
    render(<TablesPanel selectedTable="gold.orders" tables={[]} onShowAll={onShowAll} />);
    fireEvent.click(await screen.findByRole("button", { name: "All tables" }));
    expect(onShowAll).toHaveBeenCalled();
  });

  it("the closed output is one line with the last message", () => {
    const output = [{ ts: "12:00", type: "info", message: "Building a" }, { ts: "12:01", type: "error", message: "Failed b" }];
    const { rerender } = render(<OutputPanel output={output} collapsed onClear={() => {}} onToggleCollapse={() => {}} />);
    expect(screen.getByText("Failed b")).toBeInTheDocument();
    expect(screen.queryByText("Building a")).toBeNull();
    rerender(<OutputPanel output={output} onClear={() => {}} onToggleCollapse={() => {}} />);
    expect(screen.getByText("2 entries")).toBeInTheDocument();
  });
});

describe("WideTable", () => {
  it("is a table with its props, in a box that can scroll", () => {
    render(<WideTable style={{ width: "100%" }} aria-label="Runs"><tbody><tr><td>1</td></tr></tbody></WideTable>);
    const table = screen.getByRole("table", { name: "Runs" });
    expect(table).toHaveStyle({ width: "100%" });
    expect(table.parentElement).toHaveClass("havn-table-scroll");
  });
});
