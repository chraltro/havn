import { useEffect, useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import Link from "../parts/Link";
import type { SourceTable } from "../types";

const NAMED = 3;

/** Under a question: the tables with columns the model is not told about because nobody has chosen. */
export default function Undecided() {
  const { t } = useCopy();
  const [found, setFound] = useState<{ tables: SourceTable[]; can_decide: boolean } | null>(null);
  useEffect(() => {
    let here = true;
    // Asking works without this, so a failure is not worth a message.
    simple.tables().then(
      (r) => here && setFound(r),
      () => {},
    );
    return () => {
      here = false;
    };
  }, []);
  const open = (found?.tables ?? []).filter((x) => x.undecided > 0);
  if (!open.length) return null;
  // A source once, however many of its tables it is.
  const about = new Map(open.map((x) => [x.source ?? `${x.schema}.${x.name}`, x.label]));
  const names = [...about.values()].slice(0, NAMED).join(", ");
  const tables = about.size > NAMED ? t("ask.and_more", { tables: names, more: about.size - NAMED }) : names;
  const only = about.size === 1 ? [...about.keys()][0] : null;
  return (
    <p className="sv-small sv-undecided" role="status">
      {t("ask.undecided", { tables })}
      {!found!.can_decide && ` ${t("ask.undecided_admin")}`}
      {found!.can_decide && (
        <>
          {" "}
          <Link className="sv-textlink" href={only ? `/simple/sources?columns=${encodeURIComponent(only)}` : "/simple/sources"}>{t("sources.columns")}</Link>
        </>
      )}
    </p>
  );
}
