const NUMERIC_TYPES = /^(INTEGER|BIGINT|SMALLINT|TINYINT|HUGEINT|FLOAT|DOUBLE|DECIMAL|NUMERIC|REAL)/i;

const TEMPORAL_TYPES = /^(DATE|TIMESTAMP|TIME|INTERVAL)/i;

export function isNumeric(type) { return NUMERIC_TYPES.test(type); }

export function isTemporal(type) { return TEMPORAL_TYPES.test(type); }

export function typeIcon(type) {
  if (isNumeric(type)) return "#";
  if (isTemporal(type)) return "⏱";
  if (/^BOOLEAN/i.test(type)) return "◉";
  return "Aa";
}

export function typeColor(type) {
  if (isNumeric(type)) return "var(--havn-accent)";
  if (isTemporal(type)) return "var(--havn-yellow)";
  if (/^BOOLEAN/i.test(type)) return "var(--havn-purple)";
  return "var(--havn-green)";
}
