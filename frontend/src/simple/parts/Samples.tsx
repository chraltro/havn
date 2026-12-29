import { useCopy } from "../context";
import type { StringId } from "../strings";

type Say = (id: StringId, values?: Record<string, string | number>) => string;

/** "a, b og c". */
export function listed(t: Say, names: string[]): string {
  const last = names[names.length - 1] ?? "";
  return names.length < 2 ? last : t("list.and", { first: names.slice(0, -1).join(", "), last });
}

/** "Har med eksempeldata: Eksempelnettbutikk.", or nothing where every number is the company's own. */
export function samplesText(t: Say, names: string[] | undefined | null): string | null {
  if (!names?.length) return null;
  return t("samples.used", { names: listed(t, names) });
}

export default function Samples({ names }: { names: string[] | undefined | null }) {
  const { t } = useCopy();
  const said = samplesText(t, names);
  return said && <p className="sv-small sv-samples">{said}</p>;
}
