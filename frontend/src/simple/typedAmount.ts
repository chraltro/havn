/**
 * An amount as somebody types it: "250 000", "250.000,50", "250,000.50", "kr 1 200,-". Null when it is not one.
 * The last mark with one or two digits after it starts the decimals, and the others part the thousands.
 */
export function typedAmount(text: string): number | null {
  const kept = text.replace(/kr\.?|nok|[\s\u00a0\u202f']/gi, "").replace(/[.,]?[-–]$/, "");
  const found = /^(\d+|\d{1,3}(?:\.\d{3})+|\d{1,3}(?:,\d{3})+)(?:([.,])(\d{1,2}))?$/.exec(kept);
  if (!found) return null;
  const [, whole, mark, part = "0"] = found;
  // One mark cannot be for both.
  if (mark && whole.includes(mark)) return null;
  return Number(`${whole.replace(/[.,]/g, "")}.${part}`);
}
