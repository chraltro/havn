/** Whether a title has the name in it already: "Omsetningen per by" says "Omsetning", and "summer" does not say "Sum". */
export function saidIn(title: string | null | undefined, name: string): boolean {
  if (!title || !name) return false;
  return new RegExp(`(?<![\\p{L}\\p{N}])${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(en|et|n|a|s|er|r)?(?![\\p{L}\\p{N}])`, "iu").test(title);
}

export interface Measured {
  /** What the numbers of the chart are: "Omsetning", "Letters in the name". */
  label?: string | null;
  /** What they are counted in: "kr", "days". */
  unit?: string | null;
  title?: string | null;
  /** The unit is written beside the chart, as after the figure above it. */
  unitSaid?: boolean;
}

/** What stands over a chart that would not say what its numbers are. Nothing where the title says it. */
export function measureOf({ label, unit, title, unitSaid }: Measured): string | undefined {
  const name = label?.trim();
  const counted = unit?.trim();
  if (!name) return undefined;
  const bare = (counted && name.endsWith(`(${counted})`) ? name.slice(0, -counted.length - 2).trim() : name) || name;
  const given = !counted || unitSaid || counted === "%" || saidIn(bare, counted) || saidIn(title, counted);
  if (saidIn(title, bare) && given) return undefined;
  return counted && !saidIn(bare, counted) ? `${bare} (${counted})` : bare;
}
