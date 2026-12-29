/** Numbers that name a row: 2026 invoices and invoice 2026 read differently. */
const NAMES = /(^|[_ ])(id|ids|no|nr|num|number|code|zip|zipcode|postal|postcode|sku|isbn|ean|gtin|imei|ssn|tin|cvr|orgnr|cprnr|phone|tlf)$|(nr|nummer|kode|number)$|^(konto|account)$/i;
const YEARS = /(^|[_ ])(year|yr|år|aar)$/i;
const SHARES = /%|(^|[_ ])(prosent|percent|pct)([_ ]|$)/i;

const isYear = (v: unknown) => v === null || v === undefined || (Number.isInteger(Number(v)) && Number(v) >= 1500 && Number(v) < 2500);

/** Whether the numbers of a column are codes or years, written without spaces and never added up. */
export const isCode = (name = "", values: unknown[] = []): boolean => NAMES.test(name) || (YEARS.test(name) && values.every(isYear));

/** Whether a name says that its numbers are percentages. */
export const isShare = (name: string): boolean => SHARES.test(name);

/** What a column of numbers adds up to; nothing for codes, years and percentages, which do not add up to anything. `how` is what somebody has asked for. */
export function totalOf(name: string, values: unknown[], how?: string): number | null {
  if (how ? how !== "sum" && how !== "avg" : SHARES.test(name) || isCode(name, values)) return null;
  let sum = 0;
  let any = 0;
  for (const v of values) {
    if (v === null || v === undefined || v === "" || Number.isNaN(Number(v))) continue;
    sum += Number(v);
    any++;
  }
  // 0.1 + 0.2 is 0.3 to the one who reads it.
  return any ? Number((how === "avg" ? sum / any : sum).toPrecision(15)) : null;
}
