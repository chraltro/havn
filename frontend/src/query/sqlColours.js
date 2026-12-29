export const KEYWORDS = new Set(`add all alter and anti any array as asc asof at between both by case cast check cluster collate column copy create cross cube current
current_date current_time current_timestamp delete desc describe distinct drop else end escape except exclude exists explain false fetch filter first
following for from full function group grouping having if ilike in inner insert intersect interval into is join lambda last lateral left like limit
macro materialized natural not null nulls offset on only or order outer over partition pivot positional preceding primary qualify range recursive
references rename replace returning right rollup row rows sample select semi set sets similar some struct summarize table tablesample temp temporary then ties to
true try_cast unbounded union unique unpivot update using values view when where window with within`.split(/\s+/));

export const TYPES = new Set(`bigint blob bool boolean char date decimal double float hugeint int integer json numeric real smallint string text time
timestamp timestamptz tinyint ubigint uinteger usmallint utinyint uuid varchar`.split(/\s+/));

// Comment, text (also '..' that is not closed yet, and $$..$$), "a name", number, $parameter, word. In the order they are tried.
const PIECE = /(--[^\n]*|\/\*[\s\S]*?(?:\*\/|$))|(\$([A-Za-z_]\w*)?\$[\s\S]*?(?:\$\3\$|$)|\b[eE]'(?:[^'\\]|''|\\[\s\S])*(?:'|$)|'(?:[^']|'')*(?:'|$))|("(?:[^"]|"")*(?:"|$))|(\b\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?\b)|(\$\w+)|([\p{L}_][\p{L}\p{N}_]*)/gu;

function kindOf(m, sql) {
  if (m[1]) return "comment";
  if (m[2]) return "text";
  if (m[4]) return "";
  if (m[5]) return "figure";
  if (m[6]) return "param";
  const word = m[7].toLowerCase();
  // After a dot it is a column's or a table's name, whatever the word is.
  if (sql[m.index - 1] === ".") return "";
  if (KEYWORDS.has(word)) return "keyword";
  if (/^\s*\(/.test(sql.slice(m.index + word.length, m.index + word.length + 20))) return "call";
  return TYPES.has(word) ? "type" : "";
}

/** The lines of `sql`, each a list of [kind, text]. A kind of "" is drawn as it is. Every character is kept. */
export function linesOf(sql) {
  const lines = [[]];
  const add = (kind, text) => text.split("\n").forEach((part, i) => {
    if (i) lines.push([]);
    if (!part) return;
    const line = lines[lines.length - 1], last = line[line.length - 1];
    if (last && last[0] === kind) last[1] += part;
    else line.push([kind, part]);
  });
  let done = 0;
  for (const m of sql.matchAll(PIECE)) {
    if (m.index > done) add("", sql.slice(done, m.index));
    add(kindOf(m, sql), m[0]);
    done = m.index + m[0].length;
  }
  if (done < sql.length) add("", sql.slice(done));
  return lines;
}
