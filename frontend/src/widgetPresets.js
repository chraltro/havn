import { isSystemSchema, schemaWeight } from "./schemaOrder";

const IDENTIFIER = /(^|_)(id|uuid|guid|key|number|no|nr)$/i;
const NAMES = /(^|_)(name|navn|title|category|group|type|status|city|country|region)(_|$)/i;

/** The text column a quick start splits by: one that names things, before one that only tells rows apart. */
export function categoryColumn(columns, isText) {
  const texts = columns.filter(isText);
  return texts.find((c) => NAMES.test(c.name)) || texts.find((c) => !IDENTIFIER.test(c.name)) || texts[0] || null;
}

/** The number a quick start adds up: an amount before a number that only identifies a row. */
export function amountColumn(columns, isNumber) {
  const numbers = columns.filter(isNumber);
  return numbers.find((c) => !IDENTIFIER.test(c.name)) || numbers[0] || null;
}

const TOLD_APART = /((^|_)(id|uuid|guid|key|number|no|nr|code|kode|konto|account|year|aar|month|maaned|week|uke|day|zip|postnr|orgnr)|(number|nummer|nr))$/i;
const NOT_ADDED = /(^|_)(pct|percent|prosent|rate|share|andel|ratio|price|pris|margin_pct|average|avg|snitt)(_|$)/i;

/** What a number does when it is first chosen: added up, or an average where a sum says nothing. A number that only tells rows apart is left alone. */
export function usualAggregation(name) {
  if (TOLD_APART.test(name)) return "";
  return NOT_ADDED.test(name) ? "AVG" : "SUM";
}

const BOOKKEEPING = /(^_|load|sync|ingest|insert|updat|creat|modif|changed|deleted)/i;

/**
 * The date column a new widget reads the dashboard's period against: the one
 * date of the table that says when something happened. None when there are
 * several, or only a time a row was loaded or changed: a guess there would
 * move numbers without anyone having asked.
 */
export function periodColumn(columns, isDate) {
  const all = columns.filter((c) => isDate(c) && !BOOKKEEPING.test(c.name));
  // `invoice_month` beside `invoice_date` is the same date cut to its month.
  const cut = (c) => {
    const m = /^(.*)_(week|month|quarter|year)$/i.exec(c.name);
    return !!m && all.some((d) => d !== c && new RegExp(`^${m[1]}(_(date|day|at|on))?$`, "i").test(d.name));
  };
  const dates = all.filter((c) => !cut(c));
  return dates.length === 1 ? dates[0] : null;
}

/**
 * Tables by schema, in the order someone making a chart looks for them: what
 * the pipeline finished first, its raw material after, and havn's own
 * bookkeeping last and only on request.
 */
export function tablesBySchema(tables, { system = false } = {}) {
  const own = tables.filter((t) => !isSystemSchema(t.schema));
  const rest = tables.filter((t) => isSystemSchema(t.schema));
  const order = (a, b) => schemaWeight(b) - schemaWeight(a) || a.localeCompare(b);
  const known = (s) => schemaWeight(s) < 99;
  const names = (list) => [...new Set(list.map((t) => t.schema))];
  const schemas = [
    ...names(own).filter(known).sort(order),
    ...names(own).filter((s) => !known(s)).sort((a, b) => a.localeCompare(b)),
    ...(system ? names(rest).sort((a, b) => a.localeCompare(b)) : []),
  ];
  const groups = {};
  for (const s of schemas) groups[s] = tables.filter((t) => t.schema === s);
  return { groups, hidden: system ? 0 : rest.length };
}
