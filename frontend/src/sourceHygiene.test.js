import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";

const SRC = path.resolve(__dirname);
const files = fs
  .readdirSync(SRC, { recursive: true, withFileTypes: true })
  .filter((f) => f.isFile())
  .map((f) => path.relative(SRC, path.join(f.parentPath, f.name)));
const sources = files
  .filter((f) => /\.[jt]sx$/.test(f) && !/\.test\./.test(f))
  .map((f) => [f, fs.readFileSync(path.join(SRC, f), "utf8")]);

describe("source hygiene", () => {
  it("keeps NUL bytes out of the sources, so git can diff them", () => {
    const withNul = files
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

  it("imports nothing from the pages for several people outside their own folder", () => {
    // havn is built without the folder too: parts.js and simple/brought.ts look whether it is there.
    const importing = files
      .filter((f) => /\.[jt]sx?$/.test(f) && !f.startsWith(`together${path.sep}`))
      .filter((f) => /(from|import|import\(|mock\()\s*["'][^"']*\/together\//.test(fs.readFileSync(path.join(SRC, f), "utf8")));
    expect(importing).toEqual([]);
  });

  it("does not reference Google Fonts", () => {
    // havn promises that nothing leaves the machine: fonts come from the
    // build (src/fonts.css), never from Google. The built index.html is
    // checked too when a build exists.
    const roots = [path.resolve(SRC, "..", "index.html"), path.resolve(SRC, "..", "dist", "index.html")];
    const files = [...roots.filter((f) => fs.existsSync(f))];
    const walk = (dir) => {
      for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) walk(full);
        else if (/\.(jsx?|tsx?|css|html)$/.test(entry.name) && entry.name !== "sourceHygiene.test.js") files.push(full);
      }
    };
    walk(SRC);
    const offenders = files.filter((f) => /fonts\.(googleapis|gstatic)\.com/.test(fs.readFileSync(f, "utf8")));
    expect(offenders).toEqual([]);
  });

  it("declares a font file for every family a font pairing names first", () => {
    const css = fs.readFileSync(path.join(SRC, "fonts.css"), "utf8");
    const declared = new Set([...css.matchAll(/font-family:\s*'([^']+)'/g)].map((m) => m[1]));
    const themes = fs.readFileSync(path.join(SRC, "themes.js"), "utf8");
    const named = new Set();
    for (const m of themes.matchAll(/"--havn-font(?:-mono)?":\s*"'([^']+)'/g)) named.add(m[1]);
    expect([...named].filter((n) => !declared.has(n))).toEqual([]);
    expect(named.size).toBeGreaterThan(5);
  });
});
