import { describe, it, expect, vi, beforeEach } from "vitest";

const formatSql = vi.fn();
vi.mock("../api", () => ({ api: { formatSql: (...a) => formatSql(...a) } }));
const { registerFixes } = await import("./fixProvider");
const { lintViolationsToMarkers } = await import("./diagnostics");

/** As much of Monaco as the light bulb uses: one model, its marks and its commands. */
function monacoWith(text, violations) {
  const marks = lintViolationsToMarkers(violations, 4);
  const model = {
    uri: "file:///a.sql", text, version: 1, undo: [],
    getValue() { return this.text; },
    getVersionId() { return this.version; },
    isDisposed: () => false,
    getFullModelRange: () => "all",
    pushStackElement() {},
    pushEditOperations(_before, [edit]) { this.undo.push(this.text); this.text = edit.text; this.version += 1; },
  };
  const out = { model, marks, commands: {} };
  registerFixes({
    editor: {
      registerCommand: (id, run) => { out.commands[id] = run; },
      getModel: () => model,
      getModelMarkers: () => marks,
    },
    languages: { registerCodeActionProvider: (_lang, p) => { out.actions = (m) => p.provideCodeActions(model, null, { markers: m }).actions; } },
  });
  out.press = (action) => out.commands[action.command.id](null, ...action.command.arguments);
  return out;
}

const CASE = { line: 1, col: 1, code: "CP01", description: "Keywords must be upper case.", fixable: true };
const QUOTES = { line: 2, col: 1, code: "RF06", description: "Unnecessary quotes.", fixable: true };
const NULLS = { line: 3, col: 1, code: "RF02", description: "Which table?", fixable: false };

describe("the light bulb on a mark", () => {
  beforeEach(() => formatSql.mockReset());

  it("fixes the rule that is marked, as an edit that can be undone", async () => {
    const m = monacoWith("select 1", [CASE, QUOTES, NULLS]);
    const found = m.actions([m.marks[0]]);
    expect(found.map((a) => a.title)).toEqual(["Fix every CP01", "Fix all marks"]);
    formatSql.mockResolvedValue({ formatted: "SELECT 1" });
    await m.press(found[0]);
    expect(formatSql).toHaveBeenCalledWith("select 1", ["CP01"]);
    expect(m.model.text).toBe("SELECT 1");
    expect(m.model.undo).toEqual(["select 1"]);
    await m.press(found[1]);
    expect(formatSql).toHaveBeenLastCalledWith("SELECT 1", ["CP01", "RF06"]);
  });

  it("offers nothing where havn cannot fix it", () => {
    const m = monacoWith("select 1", [NULLS]);
    expect(m.actions(m.marks)).toEqual([]);
  });

  it("leaves what was typed while the server worked", async () => {
    const m = monacoWith("select 1", [CASE]);
    formatSql.mockImplementation(async () => { m.model.text = "select 12"; m.model.version += 1; return { formatted: "SELECT 1" }; });
    await m.press(m.actions(m.marks)[0]);
    expect(m.model.text).toBe("select 12");
  });
});
