import { describe, it, expect } from "vitest";
import { changedPart, diffRows, sideBySide } from "./lineDiff";

const PATCH = "@@ -3,3 +3,4 @@ WITH x\n SELECT\n-  gross,\n+  net,\n+  tax,\n FROM a\n\\ No newline at end of file\n@@ -20 +21,0 @@\n--- a comment\n";

describe("diffRows", () => {
  it("numbers the lines of both versions", () => {
    expect(diffRows(PATCH).map((r) => [r.kind, r.old, r.now, r.text])).toEqual([
      ["hunk", 3, 3, "WITH x"],
      ["same", 3, 3, "SELECT"], ["del", 4, null, "  gross,"], ["add", null, 4, "  net,"], ["add", null, 5, "  tax,"], ["same", 5, 6, "FROM a"],
      ["hunk", 20, 21, ""],
      ["del", 20, null, "-- a comment"],
    ]);
    expect(diffRows("")).toEqual([]);
  });

  it("puts what came beside what it replaced", () => {
    const pairs = sideBySide(diffRows(PATCH));
    expect(pairs.map((p) => (p.hunk ? "hunk" : [p.left?.text ?? null, p.right?.text ?? null]))).toEqual([
      "hunk", ["SELECT", "SELECT"], ["  gross,", "  net,"], [null, "  tax,"], ["FROM a", "FROM a"], "hunk", ["-- a comment", null],
    ]);
  });
});

describe("changedPart", () => {
  it("marks only what differs, and nothing when little is alike", () => {
    expect(changedPart("sum(gross) AS n", "sum(net) AS n")).toEqual([4, 6]);
    expect(changedPart("aa", "aaa")).toEqual([2, 0]);
    expect(changedPart("SELECT 1", "FROM x")).toBeNull();
  });
});
