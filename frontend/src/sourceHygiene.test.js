import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";

const SRC = path.resolve(__dirname);
const sources = fs
  .readdirSync(SRC)
  .filter((f) => /\.jsx$/.test(f) && !/\.test\./.test(f))
  .map((f) => [f, fs.readFileSync(path.join(SRC, f), "utf8")]);

describe("source hygiene", () => {
  it("keeps NUL bytes out of the sources, so git can diff them", () => {
    const withNul = fs
      .readdirSync(SRC)
      .filter((f) => !f.endsWith(".png"))
      .filter((f) => fs.readFileSync(path.join(SRC, f)).includes(0));
    expect(withNul).toEqual([]);
  });

  it("gives every button whose only content is an icon or a symbol an accessible name", () => {
    // Matches the opening tag even when an attribute holds an arrow function.
    const button = /<button\b((?:[^>=]|=(?!>)|=>)*?)>([\s\S]*?)<\/button>/g;
    const symbolOnly = /^(\{?["']?(×|✕|x|\+|−|&times;|\u00D7|\u2715)["']?\}?|<svg[\s\S]*<\/svg>)$/;
    const unnamed = [];
    for (const [file, text] of sources) {
      for (const m of text.matchAll(button)) {
        const [, attrs, body] = m;
        if (!symbolOnly.test(body.trim())) continue;
        if (/\baria-label=|\btitle=|\baria-labelledby=/.test(attrs)) continue;
        unnamed.push(`${file}:${text.slice(0, m.index).split("\n").length}`);
      }
    }
    expect(unnamed).toEqual([]);
  });
});
