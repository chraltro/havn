import { describe, expect, it } from "vitest";
import { draftOf, namesShown } from "./widgetNames";
import { plainError } from "./widgetSource";

const linked = (tile) => ({ columns: ["city", "n"], rows: [["Oslo", 5]], tile: { counts: { names: 11, along: null, split: false }, adds: true, ...tile } });
const own = { columns: ["city", "n"], rows: [["Oslo", 5], ["Moss", 3], ["Voss", 1]] };

describe("the names there are to choose between", () => {
  it("come with the numbers of a linked widget", () => {
    expect(namesShown({ widgetType: "chart", chartType: "donut", config: {}, data: linked({ rest: "Other" }) })).toEqual({ total: 11, along: null, rest: "together" });
    expect(namesShown({ widgetType: "chart", chartType: "hbar", config: {}, data: linked({}) })).toEqual({ total: 11, along: null, rest: null });
    expect(namesShown({ widgetType: "chart", chartType: "donut", config: {}, data: linked({ counts: null }) })).toBeNull();
  });

  it("are counted in the rows of a widget with SQL", () => {
    expect(namesShown({ widgetType: "chart", chartType: "donut", config: { rows: 1 }, data: own })).toEqual({ total: 3, along: null, rest: "together" });
    expect(namesShown({ widgetType: "chart", chartType: "hbar", config: { rows: 1 }, data: own })).toEqual({ total: 3, along: null, rest: "out" });
    expect(namesShown({ widgetType: "table", config: {}, data: own })).toBeNull();
  });
});

describe("the preview of a linked widget", () => {
  const widget = { widget_type: "chart", chart_type: "donut", config: { rows: 3 } };

  it("is asked for again when anything is set, since the server decides how it is drawn", () => {
    expect(draftOf({ widget, widgetType: "chart", chartType: "donut", config: { rows: 3 } })).toBeNull();
    expect(draftOf({ widget, widgetType: "chart", chartType: "donut", config: { rows: 3, numberFormat: "#,##0," } })).toEqual({ widget_type: "chart", chart_type: "donut", config: { rows: 3, numberFormat: "#,##0," } });
    expect(draftOf({ widget, widgetType: "chart", chartType: "line", config: { rows: 3 } })).toMatchObject({ chart_type: "line" });
  });
});

it("says what went wrong without the SQL the database points at", () => {
  expect(plainError("Catalog Error: Table with name x does not exist!\n\nLINE 4: FROM x\n             ^")).toBe("Catalog Error: Table with name x does not exist!");
  expect(plainError(undefined)).toBe("");
});
