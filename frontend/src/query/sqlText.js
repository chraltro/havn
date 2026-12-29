import { format as formatSQL } from "sql-formatter";

// DuckDB dialect: the generic "sql" dialect tokenises DuckDB operators
// character by character, so Format turned `->>` into `- > >`, a lambda's
// `->` into `- >`, `//` into `/ /` and `**` into `* *`, all of which then fail
// to parse. It also rejected `$name` parameters outright.
const FMT_OPTS = {
  language: "duckdb",
  keywordCase: "upper",
  indentStyle: "standard",
  paramTypes: { positional: true, numbered: ["$"], named: ["$"] },
};
export function fmt(sql) { try { return formatSQL(sql, FMT_OPTS); } catch { return sql; } }

export const DEFAULT_LIMIT = 1000;

// LIMIT inside a comment or string literal is not a LIMIT clause: a query like
// `SELECT * FROM big -- TODO limit` must still get the automatic row limit.
export function hasLimitClause(sql) {
  return /\bLIMIT\b/i.test(stripSqlLiterals(sql));
}

// A string, a quoted name, a dollar-quoted text or a comment: a semicolon in one ends nothing.
// An escape string (E'it\'s') takes a backslash before a quote.
const QUOTED = /\$([A-Za-z_]\w*)?\$[\s\S]*?(?:\$\1\$|$)|\b[eE]'(?:[^'\\]|''|\\[\s\S])*(?:'|$)|'(?:[^']|'')*(?:'|$)|"(?:[^"]|"")*(?:"|$)|--[^\n]*|\/\*[\s\S]*?(?:\*\/|$)|;/g;

// The statements of a text, each with where it starts and ends. One that is only comments is not a statement.
export function statementsIn(sql) {
  const found = [];
  let start = 0;
  const add = (end) => {
    const text = sql.slice(start, end);
    if (text.replace(QUOTED, (m) => (/^(--|\/\*)/.test(m) ? "" : m)).trim()) found.push({ start, end, text: text.trim() });
    start = end + 1;
  };
  for (const m of sql.matchAll(QUOTED)) if (m[0] === ";") add(m.index);
  add(sql.length);
  return found;
}

// The place in `statements` of the one the cursor is in. Right after its semicolon still counts.
export function statementAt(statements, cursor) {
  const at = statements.findIndex((s) => cursor <= s.end + 1);
  return at === -1 ? statements.length - 1 : at;
}

// Blank out strings/comments so param detection can't be fooled by $tokens inside them
function stripSqlLiterals(sql) {
  return sql
    .replace(/\$\$[\s\S]*?\$\$/g, "''")
    .replace(/'(?:[^']|'')*'/g, "''")
    .replace(/"[^"]*"/g, '""')
    .replace(/--[^\n]*/g, "")
    .replace(/\/\*[\s\S]*?\*\//g, "");
}

// Find named $param placeholders (DuckDB prepared-statement syntax).
export function detectParams(sql) {
  const names = [];
  const re = /\$([A-Za-z_]\w*)/g;
  let m;
  const stripped = stripSqlLiterals(sql);
  while ((m = re.exec(stripped)) !== null) {
    if (!names.includes(m[1])) names.push(m[1]);
  }
  return names;
}

// Numbers and true/false are sent typed; everything else stays a string (cast in SQL: $day::DATE)
export function coerceParamValue(raw) {
  const v = raw.trim();
  if (/^-?\d+$/.test(v) && Number.isSafeInteger(Number(v))) return Number(v);
  if (/^-?(\d+\.\d*|\.\d+)$/.test(v)) return Number(v);
  if (/^(true|false)$/i.test(v)) return v.toLowerCase() === "true";
  return raw;
}
