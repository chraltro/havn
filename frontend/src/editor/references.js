// ---------------------------------------------------------------------------
// Reference resolution shared by the completion, hover and definition providers
// ---------------------------------------------------------------------------

/** Extract every `schema.table` reference and its alias from SQL text. */
export function extractTableRefs(text) {
  const refs = [];
  const pattern = /\b(?:FROM|JOIN)\s+(\w+)\.(\w+)(?:\s+(?:AS\s+)?(\w+))?/gi;
  let m;
  while ((m = pattern.exec(text)) !== null) {
    refs.push({ schema: m[1], table: m[2], alias: m[3] || null });
  }
  return refs;
}

/**
 * The key the binder uses for an upstream relation.
 *
 * POST /api/bind keys its `upstream` map by the lower-cased model name, while
 * the buffer keeps whatever case the author typed and may quote either half.
 * `FROM Bronze."Customers" c` names the same relation as `bronze.customers`,
 * so both have to arrive at the same key.
 */
export function relationKey(schema, table) {
  const clean = (part) => String(part || "").replace(/["`\[\]]/g, "").toLowerCase();
  return `${clean(schema)}.${clean(table)}`;
}

/**
 * An upstream relation's columns from a bind result, and the key they are
 * filed under. Returns null when the binder reported no schema for it.
 */
export function upstreamSchema(bind, schema, table) {
  const upstream = (bind && bind.upstream) || {};
  const key = relationKey(schema, table);
  if (Array.isArray(upstream[key])) return { key, columns: upstream[key] };
  const match = Object.keys(upstream).find((k) => k.toLowerCase() === key);
  return match ? { key: match, columns: upstream[match] || [] } : null;
}

/**
 * Resolve a hovered token to a column type using a bind result.
 *
 * Two cases resolve: a bare word that is one of the model's own output
 * columns, and `alias.column` where the alias names an upstream relation the
 * binder reported a schema for. Anything else returns null and the hover
 * keeps its existing behaviour.
 */
export function resolveColumnType({ word, qualifier, bind, tableRefs = [] }) {
  if (!word || !bind) return null;
  const lower = word.toLowerCase();
  if (qualifier) {
    const q = qualifier.toLowerCase();
    const ref = tableRefs.find(
      (r) => (r.alias && r.alias.toLowerCase() === q) || (!r.alias && r.table.toLowerCase() === q),
    );
    if (!ref) return null;
    const upstream = upstreamSchema(bind, ref.schema, ref.table);
    if (!upstream) return null;
    const col = upstream.columns.find((c) => c.name.toLowerCase() === lower);
    return col ? { name: col.name, type: col.type, source: upstream.key } : null;
  }
  const col = (bind.columns || []).find((c) => c.name.toLowerCase() === lower);
  return col ? { name: col.name, type: col.type, source: bind.model || null } : null;
}

/**
 * Find the model a `schema.name` reference points at.
 *
 * Always resolves through the model's own `path`. The
 * transform/{schema}/{name}.sql layout is only a default: `@config schema=`
 * can point a model at another schema, and jumping to a file that does not
 * exist is worse than not jumping at all.
 */
export function findModelDefinition(models, schema, name) {
  if (!schema || !name) return null;
  const full = `${schema}.${name}`.toLowerCase();
  const hit = (models || []).find((m) => String(m.full_name || "").toLowerCase() === full);
  return hit && hit.path ? hit : null;
}

/** The `alias` in `alias.word`, or null when the word is unqualified. */
export function qualifierBefore(line, word) {
  if (!word) return null;
  const before = String(line || "").substring(0, word.startColumn - 1);
  const match = before.match(/(\w+)\.\s*$/);
  return match ? match[1] : null;
}

/**
 * Read a `schema.name` reference around the cursor, whichever half it sits on.
 * `line` is the line text, `word` the Monaco word at the position.
 */
export function qualifiedRefAt(line, word) {
  if (!word) return null;
  const before = line.substring(0, word.startColumn - 1);
  const dotBefore = before.match(/(\w+)\.\s*$/);
  if (dotBefore) return { schema: dotBefore[1], name: word.word };
  const after = line.substring(word.endColumn - 1);
  const dotAfter = after.match(/^\s*\.(\w+)/);
  if (dotAfter) return { schema: word.word, name: dotAfter[1] };
  return null;
}

// ---------------------------------------------------------------------------
// Column rename
// ---------------------------------------------------------------------------

/**
 * Every name a `WITH` block defines: the CTEs themselves and the columns
 * aliased inside them.
 *
 * A CTE's `price * qty AS amount` is local to the query. It is not a column
 * of any model, so a rename must not follow it out to an upstream that
 * happens to have a column of the same name.
 */
export function cteLocalNames(sql) {
  const text = String(sql || "");
  const names = new Set();
  const header = /(?:\bWITH\b|,)\s*(?:RECURSIVE\s+)?"?(\w+)"?\s+AS\s*(?:NOT\s+MATERIALIZED\s+|MATERIALIZED\s+)?\(/gi;
  let m;
  while ((m = header.exec(text)) !== null) {
    names.add(m[1].toLowerCase());
    // Walk the CTE body, so only aliases inside it count.
    let depth = 1;
    let i = header.lastIndex;
    for (; i < text.length && depth > 0; i++) {
      if (text[i] === "(") depth++;
      else if (text[i] === ")") depth--;
    }
    const body = text.slice(header.lastIndex, Math.max(header.lastIndex, i - 1));
    const alias = /\bAS\s+"?(\w+)"?/gi;
    let a;
    while ((a = alias.exec(body)) !== null) names.add(a[1].toLowerCase());
  }
  return names;
}

/**
 * Which model's column the cursor is on, if any.
 *
 * Two things are renameable: the current model's own output column, and
 * `alias.column` reaching into an upstream relation the binder reported a
 * schema for. Anything else (a function name, a table name, a column of a
 * relation nobody bound) returns null, and the editor says so rather than
 * renaming something it cannot see the extent of.
 *
 * `cteLocal` are the names the buffer's own `WITH` blocks define; a token
 * that is one of those is nobody's column and never resolves to an upstream.
 */
export function renameTargetAt({ word, qualifier, bind, tableRefs = [], cteLocal = null }) {
  if (!word || !bind) return null;
  const lower = word.toLowerCase();
  if (qualifier) {
    const q = qualifier.toLowerCase();
    const ref = tableRefs.find(
      (r) => (r.alias && r.alias.toLowerCase() === q) || (!r.alias && r.table.toLowerCase() === q),
    );
    if (!ref) return null;
    const upstream = upstreamSchema(bind, ref.schema, ref.table);
    if (!upstream) return null;
    const hit = upstream.columns.find((c) => c.name.toLowerCase() === lower);
    return hit ? { model: upstream.key, column: hit.name } : null;
  }
  const own = (bind.columns || []).find((c) => c.name.toLowerCase() === lower);
  if (own && bind.model) return { model: bind.model, column: own.name };
  // A name the query itself invents lives and dies in this buffer. Following
  // it to an upstream column of the same name would rename a model the
  // cursor was never on.
  if (cteLocal && (cteLocal.has ? cteLocal.has(lower) : [...cteLocal].includes(lower))) return null;
  // Unqualified, and not an output column: it may still be an upstream
  // column, but only when exactly one upstream has it. Two would be a guess.
  const matches = [];
  for (const [key, columns] of Object.entries(bind.upstream || {})) {
    const hit = (columns || []).find((c) => c.name.toLowerCase() === lower);
    if (hit) matches.push({ model: key, column: hit.name });
  }
  return matches.length === 1 ? matches[0] : null;
}

/**
 * The file's content after a rename, as the server computed it.
 *
 * The plan carries the new content of every file it touches, so the open
 * buffer can be replaced wholesale instead of being spliced: a whole-file
 * swap cannot land an offset in the wrong place, and it leaves the buffer
 * equal to what the API just wrote to disk.
 */
export function renamedContentFor(plan, path) {
  const hit = ((plan && plan.files) || []).find((f) => f.path === path);
  return hit && typeof hit.content === "string" ? hit.content : null;
}

/** One line per blocker for the confirmation dialog. */
export function blockerLines(blocked) {
  return (blocked || []).map((b) => `${b.path}: ${b.message}`);
}

/** Short right-hand label for a site row: "where clause in silver.customers". */
export function siteLabel(site) {
  if (!site) return "";
  if (site.kind === "yaml") return "named in YAML";
  const where = site.clause === "select" ? "projection" : `${site.clause} clause`;
  if (site.kind === "definition") return `defined here (${where})`;
  if (site.kind === "alias") return "re-aliased here, the name stops";
  return site.resolved ? where : `${where}, unresolved`;
}

/**
 * Pick the CTE to preview from a /api/sql/ctes response.
 *
 * The server flags the CTE containing the requested line as `active`. With
 * the cursor outside every CTE there is still a sensible answer: the last
 * one, which is what a `WITH` chain builds up to.
 */
export function pickActiveCte(result) {
  const ctes = (result && result.ctes) || [];
  if (ctes.length === 0) return null;
  const active = result.active;
  if (active != null && ctes[active]) return ctes[active];
  return ctes[ctes.length - 1];
}

/** The sentence the target confirmation asks: model, column and file count. */
export function targetPrompt(target) {
  const files = (target && target.files) || 0;
  return `Rename ${target.model}.${target.column} in ${files} file${files === 1 ? "" : "s"}?`;
}
