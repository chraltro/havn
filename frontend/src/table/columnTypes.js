const CLR = {
  int: "var(--havn-accent)",
  float: "var(--havn-accent)",
  text: "var(--havn-green)",
  bool: "var(--havn-purple)",
  temporal: "var(--havn-yellow)",
  other: "var(--havn-text-dim)",
};

export function typeDisplay(dbType) {
  const t = dbType.toUpperCase().trim();
  if (/^(BIGINT|INT8)$/.test(t)) return { label: "123", color: CLR.int };
  if (/^(INTEGER|INT4|INT|SIGNED)$/.test(t)) return { label: "123", color: CLR.int };
  if (/^(SMALLINT|INT2|SHORT)$/.test(t)) return { label: "123", color: CLR.int };
  if (/^(TINYINT|INT1)$/.test(t)) return { label: "123", color: CLR.int };
  if (/^(UBIGINT)$/.test(t)) return { label: "123", color: CLR.int };
  if (/^(UINTEGER|UINT)$/.test(t)) return { label: "123", color: CLR.int };
  if (/^(USMALLINT)$/.test(t)) return { label: "123", color: CLR.int };
  if (/^(UTINYINT)$/.test(t)) return { label: "123", color: CLR.int };
  if (/^(HUGEINT|UHUGEINT)$/.test(t)) return { label: "123", color: CLR.int };
  if (/^(FLOAT|FLOAT4|REAL)$/.test(t)) return { label: "1.2", color: CLR.float };
  if (/^(DOUBLE|FLOAT8)$/.test(t)) return { label: "1.2", color: CLR.float };
  if (/^DECIMAL|^NUMERIC/.test(t)) return { label: "1.2", color: CLR.float };
  if (/^BOOL(EAN)?$/.test(t)) return { label: "T/F", color: CLR.bool };
  if (/^VARCHAR/.test(t)) return { label: "VARCHAR", color: CLR.text };
  if (/^TEXT$/.test(t)) return { label: "TEXT", color: CLR.text };
  if (/^CHAR/.test(t)) return { label: "CHAR", color: CLR.text };
  if (/^STRING$/.test(t)) return { label: "STRING", color: CLR.text };
  if (/^BLOB|^BYTEA$/.test(t)) return { label: "BLOB", color: CLR.text };
  if (/^UUID$/.test(t)) return { label: "UUID", color: CLR.text };
  if (/^ENUM/.test(t)) return { label: "ENUM", color: CLR.text };
  if (/^TIMESTAMP\s*WITH\s*TIME\s*ZONE|^TIMESTAMPTZ/.test(t)) return { label: "TIMESTAMPTZ", color: CLR.temporal };
  if (/^TIMESTAMP/.test(t)) return { label: "TIMESTAMP", color: CLR.temporal };
  if (/^DATETIME$/.test(t)) return { label: "DATETIME", color: CLR.temporal };
  if (/^DATE$/.test(t)) return { label: "DATE", color: CLR.temporal };
  if (/^TIME\s*WITH\s*TIME\s*ZONE|^TIMETZ/.test(t)) return { label: "TIMETZ", color: CLR.temporal };
  if (/^TIME$/.test(t)) return { label: "TIME", color: CLR.temporal };
  if (/^INTERVAL/.test(t)) return { label: "INTERVAL", color: CLR.temporal };
  if (/^JSON$/.test(t)) return { label: "JSON", color: CLR.other };
  if (/^STRUCT|^MAP/.test(t)) return { label: "{ }", color: CLR.other };
  if (/^LIST|^ARRAY|\[\]/.test(t)) return { label: "[ ]", color: CLR.other };
  if (/^UNION/.test(t)) return { label: "UNION", color: CLR.other };
  return { label: t.length > 10 ? t.slice(0, 10) : t, color: CLR.other };
}

/* Infer column type category from data sample */
export const TYPE_NUMBER = "number";
export const TYPE_DATE = "date";
export const TYPE_BOOL = "boolean";
export const TYPE_TEXT = "text";

export function inferColumnType(rows, colIndex) {
  for (let i = 0; i < Math.min(rows.length, 20); i++) {
    const v = rows[i]?.[colIndex];
    if (v === null || v === undefined) continue;
    if (typeof v === "boolean" || v === "true" || v === "false") return TYPE_BOOL;
    const s = String(v).trim();
    if (s === "") continue;
    if (!isNaN(Number(s))) return TYPE_NUMBER;
    if (/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(s)) return TYPE_DATE;
    if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return TYPE_DATE;
    return TYPE_TEXT;
  }
  return TYPE_TEXT;
}

// Map a DB type string ("VARCHAR", "BIGINT", "TIMESTAMP", ...) to the
// formatting category. The DB type is authoritative when supplied — without
// this, a VARCHAR column of numeric-looking strings (IDs, phone numbers,
// ZIP codes) gets thousands-separator formatting because the data sample
// passes !isNaN(Number(s)).
export function dbTypeToCategory(dbType) {
  if (!dbType) return null;
  const t = String(dbType).toUpperCase().trim();
  if (/^(BIGINT|INT8|INTEGER|INT4|INT|SIGNED|SMALLINT|INT2|SHORT|TINYINT|INT1|UBIGINT|UINTEGER|UINT|USMALLINT|UTINYINT|HUGEINT|UHUGEINT|FLOAT|FLOAT4|REAL|DOUBLE|FLOAT8)$/.test(t))
    return TYPE_NUMBER;
  if (/^DECIMAL|^NUMERIC/.test(t)) return TYPE_NUMBER;
  if (/^BOOL(EAN)?$/.test(t)) return TYPE_BOOL;
  if (/^TIMESTAMP|^DATETIME$|^DATE$|^TIME/.test(t)) return TYPE_DATE;
  // Anything text-shaped (VARCHAR, TEXT, CHAR, STRING, UUID, ENUM) — and
  // anything we don't recognize — is treated as text so we don't apply
  // numeric formatting to it.
  return TYPE_TEXT;
}

// Columns whose values are numbers in the database but identifiers to a human:
// surrogate keys, postal codes, phone-like numbers, product codes. They
// should render as plain digits without thousand separators ("1234567" not
// "1,234,567"). Triggered purely by name; the underlying type stays numeric
// so sorting and aggregation still work.
const _ID_LIKE_NAME_RE =
  /(?:^|_)(id|ids|no|nr|num|number|code|zip|zipcode|postal|postcode|sku|isbn|ean|gtin|imei|ssn|tin|vat|cvr|orgnr|cprnr)(?:$|_)/i;

export function isIdentifierLikeName(name) {
  if (!name) return false;
  return _ID_LIKE_NAME_RE.test(String(name));
}

export function inferTypeDisplay(rows, colIndex) {
  for (let i = 0; i < Math.min(rows.length, 20); i++) {
    const v = rows[i]?.[colIndex];
    if (v === null || v === undefined) continue;
    if (typeof v === "boolean" || v === "true" || v === "false")
      return { label: "T/F", color: CLR.bool };
    const s = String(v).trim();
    if (s === "") continue;
    if (!isNaN(Number(s))) {
      return s.includes(".") ? { label: "1.2", color: CLR.float } : { label: "123", color: CLR.int };
    }
    if (/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(s))
      return { label: "TIMESTAMP", color: CLR.temporal };
    if (/^\d{4}-\d{2}-\d{2}$/.test(s))
      return { label: "DATE", color: CLR.temporal };
    if (/^\d{2}:\d{2}(:\d{2})?/.test(s))
      return { label: "TIME", color: CLR.temporal };
    return { label: "VARCHAR", color: CLR.text };
  }
  return { label: "VARCHAR", color: CLR.text };
}
