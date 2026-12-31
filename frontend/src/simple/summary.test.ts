import { expect, it } from "vitest";
import { beginsWith } from "./summary";
import type { Opening } from "./types";

const opening = { rows: ["A", "B"].map((label) => ({ label, value: 1, text: "1" })) } as unknown as Opening;

it("knows a table that begins with the names of the opening", () => {
  expect(beginsWith([["A", 3], ["B", 2], ["C", 1]], opening)).toBe(true);
  expect(beginsWith([["A", 3]], opening)).toBe(true);
  expect(beginsWith([["C", 1], ["B", 2], ["A", 3]], opening)).toBe(false);
  expect(beginsWith([], opening)).toBe(false);
});
