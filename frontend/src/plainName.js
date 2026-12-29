import { readable } from "./charts/columns";

const LETTERS = /\b(?:nok|eur|usd|sek|dkk|gbp|vat|id|kpi|sku)\b/gi;

/**
 * A column name as a person would write it: `gross_margin_pct` is "Gross margin, %".
 * A name somebody has written for people, with spaces or capitals, is left alone.
 */
export function plainName(name) {
  const text = String(name ?? "");
  if (!/^[a-z][a-z0-9_]*$/.test(text)) return text;
  return readable(text.replace(/_(?:pct|percent)$/, "")).replace(LETTERS, (w) => w.toUpperCase())
    + (/_(?:pct|percent)$/.test(text) ? ", %" : "");
}

const GRAIN = /(?:^|_)(year|quarter|month|week|day)(?:_start)?$/i;

/** The period a column holds one of, by its name: `invoice_month` holds months. */
export const grainOfName = (name) => GRAIN.exec(String(name ?? ""))?.[1].toLowerCase() ?? null;
