import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";
import { COLOR_THEMES } from "./themes";

const SRC = path.resolve(__dirname);
const INDEX_HTML = path.resolve(__dirname, "..", "index.html");

function sourceFiles() {
  const files = fs
    .readdirSync(SRC, { recursive: true })
    .filter((f) => /\.(jsx?|tsx?|css)$/.test(f) && !/\.test\./.test(f))
    .map((f) => path.join(SRC, f));
  return [...files, INDEX_HTML];
}

function hex(c) {
  let h = c.replace("#", "");
  if (h.length === 3) h = [...h].map((x) => x + x).join("");
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255);
}

function luminance(c) {
  const [r, g, b] = hex(c).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

describe("theme variables", () => {
  it("every --havn-* variable that is read is defined by every theme", () => {
    const themeVars = Object.values(COLOR_THEMES).map((t) => new Set(Object.keys(t.vars)));
    const everyTheme = (name) => themeVars.every((set) => set.has(name));
    // Variables a component sets on an element for its children to read.
    const local = new Set();
    const used = new Map();
    for (const file of sourceFiles()) {
      const text = fs.readFileSync(file, "utf8");
      for (const m of text.matchAll(/["'](--havn-[\w-]+)["']\s*:/g)) local.add(m[1]);
      for (const m of text.matchAll(/var\(\s*(--havn-[\w-]+)/g)) {
        if (!used.has(m[1])) used.set(m[1], path.relative(SRC, file));
      }
    }
    // The font themes define the font variables; every theme composes one.
    const fontVars = new Set(["--havn-font", "--havn-font-mono"]);
    const undefinedVars = [...used]
      .filter(([name]) => !everyTheme(name) && !fontVars.has(name) && !local.has(name))
      .map(([name, file]) => `${name} (first used in ${file})`);
    expect(undefinedVars).toEqual([]);
  });

  it("text on accent, green and red fills reaches WCAG AA in every theme", () => {
    const pairs = [
      ["--havn-on-accent", "--havn-accent"],
      ["--havn-on-green", "--havn-green"],
      ["--havn-on-red", "--havn-red"],
    ];
    const failing = [];
    for (const [id, theme] of Object.entries(COLOR_THEMES)) {
      for (const [ink, fill] of pairs) {
        const ratio = contrast(theme.vars[ink], theme.vars[fill]);
        if (ratio < 4.5) failing.push(`${id}: ${ink} on ${fill} is ${ratio.toFixed(2)}:1`);
      }
    }
    expect(failing).toEqual([]);
  });

  it("no source file puts white text on an accent, green or red fill", () => {
    const offenders = [];
    for (const file of sourceFiles()) {
      if (file.endsWith("index.html")) continue;
      const text = fs.readFileSync(file, "utf8");
      text.split(/\r?\n/).forEach((line, i) => {
        if (/color:\s*["']?(#fff\b|#ffffff\b|white\b)/i.test(line) && /--havn-(accent|green|red)\b/.test(line)) {
          offenders.push(`${path.relative(SRC, file)}:${i + 1}`);
        }
      });
    }
    expect(offenders).toEqual([]);
  });

  it("makes form controls inherit the theme font without resetting their size", () => {
    const html = fs.readFileSync(INDEX_HTML, "utf8");
    expect(html).toMatch(/button,\s*input,\s*select,\s*textarea\s*\{\s*font-family:\s*inherit;\s*\}/);
    // The font shorthand would reset sizes the components set themselves.
    expect(html).not.toMatch(/(button|input|select|textarea)[^{]*\{[^}]*font:\s*inherit/);
  });

  it("defines a default for each text-on-fill variable before the theme is applied", () => {
    const html = fs.readFileSync(INDEX_HTML, "utf8");
    for (const name of ["--havn-on-accent", "--havn-on-green", "--havn-on-red"]) {
      expect(html).toContain(`${name}:`);
    }
  });
});

describe("the shared page and paper", () => {
  it("have the colours of the light theme", () => {
    const css = fs.readFileSync(path.join(SRC, "simple", "simple.css"), "utf8");
    const light = COLOR_THEMES["havn-light"].vars;
    const blocks = [...css.matchAll(/\.sv-root\.sv-paper[^{]*\{([^}]*)\}/g)].map((m) => [...m[1].matchAll(/(--havn-[\w-]+): (#[0-9a-f]+) !important/g)]);
    expect(blocks.filter((b) => b.length)).toHaveLength(2);
    for (const [onPaper, block] of blocks.filter((b) => b.length).entries())
      // Paper is white, and what is light grey on the screen is only a tint there.
      for (const [, name, value] of block) if (!onPaper || !name.startsWith("--havn-bg")) expect(value, name).toBe(light[name].toLowerCase());
  });
});
