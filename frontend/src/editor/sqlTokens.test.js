import { expect, it } from "vitest";
import { SQL_TOKENS } from "./sqlTokens";

it("has one colour for the words of SQL", () => {
  for (const word of ["select", "from", "inner", "join", "and", "or", "not", "union", "qualify", "ilike", "is", "null"]) {
    expect(SQL_TOKENS.keywords).toContain(word);
  }
  expect(SQL_TOKENS.keywords.filter((w) => SQL_TOKENS.types.includes(w))).toEqual([]);
});
