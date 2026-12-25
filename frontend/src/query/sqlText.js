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
