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
  const names = open.slice(0, NAMED).map((x) => `${x.schema}.${x.name}`).join(", ");
  const tables = open.length > NAMED ? t("ask.and_more", { tables: names, more: open.length - NAMED }) : names;
  const only = open.length === 1 ? (open[0].source ?? `${open[0].schema}.${open[0].name}`) : null;
  return (
    <p className="sv-small sv-undecided" role="status">
      {t("ask.undecided", { tables })}
      {found!.can_decide && (
        <>
          {" "}
          <Link className="sv-textlink" href={only ? `/simple/sources?columns=${encodeURIComponent(only)}` : "/simple/sources"}>{t("sources.columns")}</Link>
        </>
      )}
    </p>
  );
}
