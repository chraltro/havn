/*
 * The engineer view is written in English, right where the text stands. This
 * wraps each text in a lookup when the code is built, so that it can be shown
 * in another language (src/words.jsx) without a key for every sentence.
 *
 * Only text written in the code is looked up. What is read from the project,
 * such as names of tables and columns, SQL and messages from a script, never is.
 */
import { fileURLToPath } from "node:url";
import ts from "typescript";

const K = ts.SyntaxKind;
const PROPS = new Set("title placeholder label aria-label ariaLabel alt description desc hint help helpText message msg heading subtitle tooltip text confirmLabel confirmText cancelLabel emptyText empty emptyMessage note caption detail summary body intro action actionLabel buttonLabel okLabel question button reason blurb why what how tip sub unit".split(" "));
const SAYS = /^(set\w*(Error|Message|Msg|Note|Notice|Status|Problem|Warning|Info|Feedback|Result|Toast)|toast|notify|confirm|alert|prompt|ask|askConfirm|showToast|showError|addToast|Error|say|fail|announce|flash|clickable)$/;
/** Lists and tables of what things are called, by the name of the constant. */
const LISTS = /(LABELS?|NAMES?|TITLES?|_SHORT|^DAYS|^LASTS|^WAITS|_CHOICES)$/;
/** Those whose names are also what the code knows them by: looked up where they are shown. */
const KNOWN_BY = /^(VIEWS|(\w+_)?SUB_TABS)$/;
/** What the server calls how something went and what started it, and the groups of the search box. */
export const SERVER = "success error failed skipped running cancelled cancelling built warn pass fail added removed changed modified unchanged open merged closed active expired revoked sent passing failing waiting timeout reviewed".split(" ").concat("simple view", "Commands", "Files", "Models", "Tables");
/** Text in these is code. */
const CODE = new Set(["code", "pre", "kbd", "style", "script", "samp"]);
/** These take text alone, not pieces of it. */
const PLAIN = new Set(["option", "title", "textarea"]);
const ENDINGS = /^(s|es|y|ies)$/;
const letters = (s) => /[A-Za-z]{2}/.test(s.replace(/\{\d+\}/g, ""));
const words = (s) => letters(s) && !ENDINGS.test(s.trim());
/** A sentence or a phrase, wherever it stands: "Could not save", and not "utf-8" or "btn primary". */
const sentence = (s) => /^\W*[A-Z][\w'’]*[,:]? [^\n]*[a-z]{2}/.test(s) && !/^(SELECT|WITH|FROM|INSERT|CREATE|DELETE|UPDATE|DROP|COPY|PRAGMA|GET|POST|PUT|PATCH|Bearer|Content)\b/.test(s) && !/[{};]\s*$|=>|::|<\/?\w+>/.test(s);

/** A phrase that starts small: "just now", "3 ms", "built from the file as it is now". And not a rule of CSS, a command or a class. */
const phrase = (s) => /^[ ,·(–✓✗+~-]*(x[.:]? |[a-z]+,? |[(])/.test(s) && /[a-z]{2} |\b[a-z]{2,}$/.test(s) && / /.test(s.trim()) && !/^x [A-Z]|^(every|after) x|^(span|auto|underline)\b|^x \/ |[\n{}<>#=$;*_]|\w\(|\b\d*\.?\d+m?s\b|px\b|\b(ease|solid|linear|infinite|noopener|npm|havn (lint|run|serve)|tbody|tfoot|from \w+\.|select)\b|\.\w+ \w+$/.test(s);
/** The search words of a page or a command, and what the assistant is told about the pages. */
const UNSEEN = /^(words|keywords|ABOUT)$/;

const ENTITIES = { nbsp: "\u00a0", quot: '"', amp: "&", lt: "<", gt: ">", apos: "'", rarr: "→", larr: "←", middot: "·", bull: "•", hellip: "…", times: "×", rsquo: "’", lsquo: "‘", ldquo: "“", rdquo: "”", mdash: "—", ndash: "–", check: "✓", uarr: "↑", darr: "↓", copy: "©", laquo: "«", raquo: "»", rsaquo: "›", lsaquo: "‹", ge: "≥", le: "≤", ensp: "\u2002", minus: "−" };
const decoded = (s) =>
  s.replace(/&(?:#(\d+)|#x([\da-f]+)|(\w+));/gi, (all, d, h, name) => {
    if (d || h) return String.fromCodePoint(parseInt(d || h, d ? 10 : 16));
    if (!(name in ENTITIES)) throw new Error(`i18n/wrap.js does not know ${all}`);
    return ENTITIES[name];
  });

/** Text between tags as JSX reads it: lines are joined and the space around them goes. */
function read(raw) {
  const lines = raw.split(/\r\n|\n|\r/);
  const last = lines.length - 1;
  return decoded(
    lines
      .map((l, i) => {
        let s = l.replace(/\t/g, " ");
        if (i > 0) s = s.replace(/^ +/, "");
        if (i < last) s = s.replace(/ +$/, "");
        return s;
      })
      .filter(Boolean)
      .join(" "),
  );
}

/** `code` with its texts wrapped, and those texts. Null when there are none, or it has its own way to say them (useTr). */
export function wrap(code, file = "x.jsx") {
  if (/\buseTr\b/.test(code)) return null;
  const sf = ts.createSourceFile(file, code, ts.ScriptTarget.Latest, true, file.endsWith("x") ? (/\.tsx$/.test(file) ? ts.ScriptKind.TSX : ts.ScriptKind.JSX) : ts.ScriptKind.TS);
  const found = new Set();
  /** Texts the code compares with something: those must stay as they are. */
  const compared = new Set();
  let localised = false;
  (function look(n) {
    if (ts.isStringLiteralLike(n)) {
      const p = n.parent;
      if ((ts.isBinaryExpression(p) && /^[!=]==?$/.test(p.operatorToken.getText())) || ts.isCaseClause(p) || (ts.isPropertyAssignment(p) && p.name === n) || ts.isElementAccessExpression(p) || (ts.isCallExpression(p) && ts.isPropertyAccessExpression(p.expression) && p.arguments[0] === n && /^(includes|startsWith|endsWith|indexOf|split|has|get|replace|querySelector|getItem|test|match)$/.test(p.expression.name.text)))
        compared.add(n.text);
    }
    ts.forEachChild(n, look);
  })(sf);

  const key = (s) => (found.add(s), JSON.stringify(s));
  /** The source of `n`, with whatever `change` gives in the place of its children. */
  const keep = (n, change = visit) => {
    let out = "";
    let at = n.getStart(sf);
    ts.forEachChild(n, (c) => {
      const start = c.getStart(sf);
      out += code.slice(at, start) + change(c);
      at = c.end;
    });
    return out + code.slice(at, n.end);
  };
  const nameOf = (n) => (ts.isIdentifier(n) || ts.isStringLiteralLike(n) ? n.text : "");
  const tagOf = (n) => (ts.isJsxElement(n) ? n.openingElement.tagName.getText(sf) : "");

  /** `a + "b" + c` and `${a}b${c}` as one text with places, or null. */
  function template(n) {
    const [args, parts] = [[], []];
    const add = (e) => {
      if (ts.isStringLiteralLike(e)) parts.push(e.text);
      else if (ts.isTemplateExpression(e)) {
        parts.push(e.head.text);
        for (const s of e.templateSpans) {
          parts.push(`{${args.length}}`);
          args.push(text(s.expression));
          parts.push(s.literal.text);
        }
      } else if (ts.isParenthesizedExpression(e) && (ts.isStringLiteralLike(e.expression) || ts.isTemplateExpression(e.expression))) add(e.expression);
      else if (ts.isBinaryExpression(e) && e.operatorToken.kind === K.PlusToken && joins(e)) {
        add(e.left);
        add(e.right);
      } else {
        parts.push(`{${args.length}}`);
        args.push(text(e));
      }
    };
    add(n);
    const said = parts.join("");
    return words(said) ? `$f(${key(said)}, [${args.join(", ")}])` : null;
  }
  const joins = (e) => ts.isBinaryExpression(e) && e.operatorToken.kind === K.PlusToken && [e.left, e.right].some((x) => ts.isStringLiteralLike(x) || ts.isTemplateExpression(x) || joins(x));

  /** Everything written in a list or a table of names. */
  function all(n) {
    if (ts.isArrayLiteralExpression(n) || ts.isObjectLiteralExpression(n)) return keep(n, all);
    if (ts.isPropertyAssignment(n)) return keep(n, (c) => (c === n.initializer ? all(c) : c.getText(sf)));
    return ts.isFunctionLike(n) ? visit(n) : text(n);
  }

  /** An expression whose value is shown. */
  function text(n) {
    if (ts.isStringLiteralLike(n)) return words(n.text) && !compared.has(n.text) ? `$t(${key(n.text)})` : n.getText(sf);
    if (ts.isTemplateExpression(n) || joins(n)) return template(n) ?? keep(n);
    if (ts.isParenthesizedExpression(n)) return keep(n, text);
    if (ts.isConditionalExpression(n)) return keep(n, (c) => (c === n.whenTrue || c === n.whenFalse ? text(c) : visit(c)));
    if (ts.isBinaryExpression(n) && ["&&", "||", "??"].includes(n.operatorToken.getText(sf))) return keep(n, (c) => (c === n.right || (c === n.left && n.operatorToken.getText(sf) !== "&&") ? text(c) : visit(c)));
    if (ts.isArrayLiteralExpression(n)) return keep(n, text);
    // How something went, in the server's word for it: those are in SERVER.
    if (ts.isPropertyAccessExpression(n) && n.name.text === "status") return `$t(${n.getText(sf)})`;
    return visit(n);
  }

  function children(n) {
    const tag = tagOf(n);
    const kids = n.children.map((c) => (ts.isJsxText(c) ? { c, said: read(code.slice(c.pos, c.end)) } : { c }));
    const start = n.children.pos;
    const end = n.children.end;
    const real = kids.filter(({ c, said }) => (ts.isJsxText(c) ? said !== "" : !(ts.isJsxExpression(c) && !c.expression)));
    const whole = real.filter((k) => k.said !== undefined).map((k) => k.said).join(" ");
    if (CODE.has(tag) || !letters(whole)) {
      let out = "";
      let at = start;
      for (const { c } of kids) {
        const from = ts.isJsxText(c) ? c.pos : c.getStart(sf);
        out += code.slice(at, from) + (ts.isJsxText(c) ? code.slice(c.pos, c.end) : CODE.has(tag) ? visit(c) : ts.isJsxExpression(c) && c.expression && !c.dotDotDotToken ? keep(c, text) : visit(c));
        at = c.end;
      }
      return out + code.slice(at, end);
    }
    if (real.length === 1) return `{$t(${key(real[0].said)})}`;
    const args = [];
    const said = real
      .map(({ c, said: s }) => {
        if (s !== undefined) return s;
        args.push(ts.isJsxExpression(c) ? text(c.expression) : visit(c));
        return `{${args.length - 1}}`;
      })
      .join("");
    return `{${PLAIN.has(tag) ? "$f" : "$p"}(${key(said)}, [${args.join(", ")}])}`;
  }

  function visit(n) {
    if (ts.isImportDeclaration(n) || ts.isExportDeclaration(n) || ((ts.isPropertyAssignment(n) || ts.isVariableDeclaration(n)) && UNSEEN.test(nameOf(n.name)))) return n.getText(sf);
    if (ts.isJsxElement(n) || ts.isJsxFragment(n)) {
      const [open, close] = ts.isJsxElement(n) ? [n.openingElement, n.closingElement] : [n.openingFragment, n.closingFragment];
      return visit(open) + children(n) + close.getText(sf);
    }
    if (ts.isJsxAttribute(n)) {
      const name = n.name.getText(sf);
      const v = n.initializer;
      if (v && PROPS.has(name)) {
        if (ts.isStringLiteral(v)) return words(decoded(v.text)) ? `${name}={$t(${key(decoded(v.text))})}` : n.getText(sf);
        if (ts.isJsxExpression(v) && v.expression) return keep(n, (c) => (c === v ? keep(v, text) : c.getText(sf)));
      }
      if ((v && ts.isStringLiteral(v)) || name === "className") return n.getText(sf);
      return keep(n);
    }
    if (ts.isPropertyAssignment(n) && PROPS.has(nameOf(n.name))) return keep(n, (c) => (c === n.initializer ? text(c) : c.getText(sf)));
    if (ts.isVariableDeclaration(n) && n.initializer && LISTS.test(nameOf(n.name)) && !ts.isFunctionLike(n.initializer)) return keep(n, (c) => (c === n.initializer ? all(c) : c.getText(sf)));
    if (ts.isVariableDeclaration(n) && KNOWN_BY.test(nameOf(n.name))) return (n.initializer.elements.forEach((e) => key(e.text)), n.getText(sf));
    // ["Edit", () => ...]: what something is called, and what it is.
    if (ts.isArrayLiteralExpression(n) && n.elements.length > 1 && /^"[A-Z][a-z]|\? "[A-Z][a-z]/.test(n.elements[0].getText(sf)) && !ts.isStringLiteralLike(n.elements[1])) return keep(n, (c) => (c === n.elements[0] ? text(c) : visit(c)));
    if (ts.isCallExpression(n) || ts.isNewExpression(n)) {
      // A number or a date in the reader's own way of writing them goes with the language of the words.
      if (/\.toLocale\w*String$|^Intl\.(Number|DateTime)Format$/.test(n.expression.getText(sf)) && n.arguments && /^(undefined|\[\]|)$/.test(n.arguments[0]?.getText(sf) ?? "") && !/resolvedOptions/.test(n.parent.getText(sf))) {
        localised = true;
        return `${code.slice(n.getStart(sf), n.expression.getStart(sf))}${visit(n.expression)}(${["$own()", ...n.arguments.slice(1).map(visit)].join(", ")})`;
      }
      if (/^\$[tf]$/.test(nameOf(n.expression)) && ts.isStringLiteralLike(n.arguments[0])) return (key(n.arguments[0].text), keep(n, (c) => (c === n.arguments[0] ? c.getText(sf) : visit(c))));
      const from = ts.isPropertyAccessExpression(n.expression) && n.expression.name.text === "map" ? n.expression.expression : null;
      if (from && ts.isArrayLiteralExpression(from) && from.elements.length && from.elements.every((e) => /^["'\[.]/.test(e.getText(sf))) && from.elements.some((e) => /^\[?["'][A-Z][a-z]/.test(e.getText(sf)))) return all(from) + code.slice(from.end, n.expression.end) + code.slice(n.expression.end, n.arguments.pos) + n.arguments.map((a) => visit(a)).join(", ") + ")";
      if (ts.isPropertyAccessExpression(n.expression) && n.expression.name.text === "join" && n.arguments.length === 1) return keep(n, (c) => (c === n.arguments[0] ? text(c) : visit(c)));
      const callee = ts.isPropertyAccessExpression(n.expression) ? n.expression.name.text : nameOf(n.expression);
      if (SAYS.test(callee)) return keep(n, (c) => (n.arguments?.includes(c) ? text(c) : visit(c)));
    }
    if (ts.isStringLiteralLike(n) && (sentence(n.text) || phrase(n.text)) && !compared.has(n.text) && !ts.isPropertyAssignment(n.parent)) return `$t(${key(n.text)})`;
    if (ts.isPropertyAssignment(n) && ts.isStringLiteralLike(n.initializer) && (sentence(n.initializer.text) || phrase(n.initializer.text)) && !compared.has(n.initializer.text)) return keep(n, (c) => (c === n.initializer ? `$t(${key(c.text)})` : c.getText(sf)));
    const shape = ts.isTemplateExpression(n) ? n.head.text + n.templateSpans.map((s) => `x${s.literal.text}`).join("") : "";
    if (sentence(shape) || phrase(shape) || (joins(n) && ts.isStringLiteralLike(n.left) && sentence(n.left.text))) return template(n) ?? keep(n);
    if (n.kind === K.JsxText) return code.slice(n.pos, n.end);
    return keep(n);
  }

  const out = code.slice(0, sf.getStart(sf)) + keep(sf).replace(/\uFEFF/g, "") + code.slice(sf.end);
  return found.size || localised ? { code: out, texts: [...found] } : null;
}

const SRC = fileURLToPath(new URL("../src/", import.meta.url)).replace(/\\/g, "/");
/** The engineer view's own files, by their place in src: the simple view, the charts and a few more say things in both languages themselves, and what api.ts says is matched by its English. */
export const wrapped = (name) =>
  /^(?!(together\/)?simple\/|charts\/|looks\/|print\/|widgetEditor\/|test\/|table\/(differences|cellSum)|filters\/words|together\/(LoginPage|PublishedDashboard)|themes|main|api[./])[^?]*\.(jsx|js|ts|tsx)$/.test(name) && !/\.(test|spec)\.|\.d\.ts$|(^|\/)(words|serverSays|plural|test-setup|\w+Copy)\.\w+$/.test(name);

export default function i18n() {
  return {
    name: "havn-words",
    enforce: "pre",
    transform(code, id) {
      const path = id.replace(/\\/g, "/");
      const name = path.startsWith(SRC) ? path.slice(SRC.length) : null;
      if (!name || !wrapped(name)) return null;
      const made = wrap(code, path);
      if (!made) return null;
      const from = name.split("/").length - 1;
      const own = /^import \{[^}]*\} from ["'][./]+words["'];/gm;
      const lookups = ["$t", "$f", "$p", "$own"].filter((name) => !(code.match(own) ?? []).some((line) => new RegExp(`\\${name}\\b`).test(line)));
      return { code: `${made.code}\nimport { ${lookups.join(", ")} } from "${from ? "../".repeat(from) : "./"}words";\n`, map: null };
    },
  };
}
