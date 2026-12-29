import { describe, it, expect } from "vitest";
import { statementsIn, statementAt } from "./sqlText";

const texts = (sql) => statementsIn(sql).map((s) => s.text);

describe("statementsIn", () => {
  it("splits at semicolons and leaves out what is empty or only a comment", () => {
    expect(texts("SELECT 1; ;\nSELECT 2;\n-- the end;\n")).toEqual(["SELECT 1", "SELECT 2"]);
  });

  it("is not split by a semicolon in a text, a name or a comment", () => {
    for (const one of ["SELECT 'a;b''c;'", 'SELECT 1 AS "a;b"', "SELECT $$a;b$$", "SELECT $x$a;$$;b$x$", "SELECT 1 -- a;b\n+ 1", "SELECT /* ; */ 1", "SELECT E'it\\'s;'", "SELECT 'not closed; "]) {
      expect(texts(`${one}`)).toEqual([one.trim()]);
    }
  });

  it("finds the one the cursor is in", () => {
    const sql = "SELECT 1;\n\nSELECT 2;\nSELECT 3\n";
    const at = (cursor) => statementsIn(sql)[statementAt(statementsIn(sql), cursor)].text;
    expect([0, 8, 9].map(at)).toEqual(["SELECT 1", "SELECT 1", "SELECT 1"]);
    expect([10, 11, 20].map(at)).toEqual(["SELECT 2", "SELECT 2", "SELECT 2"]);
    expect(at(sql.length)).toBe("SELECT 3");
  });
});
