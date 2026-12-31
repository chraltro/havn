import type { DrillParams } from "./types";

/** Which number of an answer a link is to: what picks its row, and the number's own name where the answer has several. */
export function figureIn({ params, of }: { params: DrillParams; of?: string }): string {
  const said = Object.entries(params).map(([k, v]) => (v === null ? ["null", k] : [`p.${k}`, v]));
  return new URLSearchParams([...said, ...(of ? [["of", of]] : [])]).toString() || "all";
}

export function figureOf(text: string): { params: DrillParams; of?: string } {
  const said = new URLSearchParams(text);
  const params: DrillParams = {};
  for (const [k, v] of said) if (k.startsWith("p.")) params[k.slice(2)] = v;
  for (const name of said.getAll("null")) params[name] = null;
  return { params, ...(said.get("of") ? { of: said.get("of")! } : {}) };
}
