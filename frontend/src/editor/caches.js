import { api, getMacros } from "../api";

// Cache for table schema lookups to avoid repeated API calls.
// Entries are { info, time }; `info` is null for a known miss (negative cache).
const COLUMNS_TTL_MS = 60_000;
const schemaCache = new Map();
// Cached table list for completions (populated on first completion request)
let tablesCache = null;
let tablesCacheTime = 0;
// Cached /api/models, for go-to-definition
let modelsCache = null;
let modelsCacheTime = 0;
const MODELS_TTL_MS = 60_000;

/**
 * Drop every cached schema. Called when a transform run completes: a rebuilt
 * model can add, drop or retype columns, and a stale cache would keep offering
 * the old ones for the rest of the session.
 */
export function invalidateSchemaCaches() {
  schemaCache.clear();
  tablesCache = null;
  tablesCacheTime = 0;
  modelsCache = null;
  modelsCacheTime = 0;
}

function readColumns(key) {
  const hit = schemaCache.get(key);
  if (!hit) return undefined;
  if (Date.now() - hit.time > COLUMNS_TTL_MS) {
    schemaCache.delete(key);
    return undefined;
  }
  return hit.info;
}

function writeColumns(key, info) {
  schemaCache.set(key, { info, time: Date.now() });
}

/** Split "schema.name" -- or "db.schema.name" -- at the last dot. */
export function splitRelationKey(key) {
  const text = String(key || "");
  const dot = text.lastIndexOf(".");
  if (dot < 0) return { schema: "", name: text };
  return { schema: text.slice(0, dot), name: text.slice(dot + 1) };
}

/**
 * Seed the column cache from a bind result, without overwriting a better one.
 *
 * The binder usually saw the upstream relations moments ago, but it can also
 * fall back to `_havn.model_columns`, which is only as new as the last build.
 * A live DESCRIBE that knows at least as many columns is therefore kept: it
 * is the one that has the column somebody just added, and replacing it would
 * stop completions offering a column that really exists. Entries that stay
 * keep their original TTL.
 */
export function seedColumnsFromBind(bind) {
  if (!bind || !bind.upstream) return;
  for (const [key, columns] of Object.entries(bind.upstream)) {
    if (!Array.isArray(columns)) continue;
    const cached = readColumns(key);
    // undefined is a miss or an expired entry; null is a known miss, which
    // the binder's answer beats.
    if (cached && Array.isArray(cached.columns) && cached.columns.length >= columns.length) continue;
    const { schema, name } = splitRelationKey(key);
    writeColumns(key, { schema, name, columns });
  }
}

export async function getTablesCache() {
  const now = Date.now();
  if (tablesCache && now - tablesCacheTime < 30_000) return tablesCache;
  try {
    tablesCache = await api.listTables();
    tablesCacheTime = now;
  } catch {
    tablesCache = tablesCache || [];
  }
  return tablesCache;
}

export async function getModelsCache() {
  const now = Date.now();
  if (modelsCache && now - modelsCacheTime < MODELS_TTL_MS) return modelsCache;
  try {
    modelsCache = await api.listModels();
    modelsCacheTime = now;
  } catch {
    modelsCache = modelsCache || [];
  }
  return modelsCache;
}

export async function getColumnsCache(schema, table) {
  const key = `${schema}.${table}`;
  const cached = readColumns(key);
  if (cached !== undefined) return cached;
  let info;
  try {
    info = await api.describeTable(schema, table);
  } catch {
    info = null;
  }
  writeColumns(key, info);
  return info;
}

// A finished transform run invalidates every cached schema. The bridge in
// App.jsx fires this event once the pipeline completes.
if (typeof window !== "undefined") {
  window.addEventListener("havn-data-changed", invalidateSchemaCaches);
}

// Last /api/sql/ctes response, so the code lens provider does not re-ask for
// a buffer it has already parsed.
let cteMemo = { content: null, result: null };

export async function getCtes(content, line) {
  if (line == null && cteMemo.content === content) return cteMemo.result;
  const result = await api.listCtes(content, line);
  if (line == null) cteMemo = { content, result };
  return result;
}


// Cache for macro metadata
let macrosCache = null;
let macrosCacheTime = 0;

export async function getMacrosCache() {
  const now = Date.now();
  if (macrosCache && now - macrosCacheTime < 5 * 60 * 1000) return macrosCache;
  try {
    macrosCache = await getMacros();
    macrosCacheTime = now;
  } catch {
    macrosCache = macrosCache || [];
  }
  return macrosCache;
}

export function buildMacroSignature(macro) {
  const paramStr = (macro.params || []).map((p) => `${p.name}: ${p.type}`).join(", ");
  if (macro.kind === "table") {
    return `${macro.name}(${paramStr}) -> TABLE`;
  }
  const ret = macro.return_type || "VARCHAR";
  return `${macro.name}(${paramStr}) -> ${ret}`;
}
