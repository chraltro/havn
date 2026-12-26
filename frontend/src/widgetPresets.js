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
