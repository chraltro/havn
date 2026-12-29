import { useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import type { Source } from "../types";

const TIMES = ["daily", "weekly", "hourly", "manual"] as const;

/** When a source is loaded by itself, which is changed where it stands. */
export default function Often({ source, can, saved }: { source: Source; can: boolean; saved: () => void }) {
  const { t, why } = useCopy();
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ said: string; problem?: boolean } | null>(null);
  const often = source.often;
  if (!often) return null;
  const change = async (selected: string) => {
    setBusy(true);
    setNote(null);
    try {
      await simple.setOften(source.name, selected);
      if (often.with.length) setNote({ said: t("often.with", { sources: often.with.join(", ") }) });
      saved();
    } catch (e) {
      setNote({ said: why(e), problem: true });
    } finally {
      setBusy(false);
    }
  };
  // One an engineer has set is changed where it was set.
  if (!can || !often.selected) return <span className="sv-small">{t(often.selected ? `often.${often.selected}` : "often.other")}</span>;
  return (
    <span className="sv-small sv-source-often">
      <select aria-label={t("often.label", { source: source.label })} value={often.selected} disabled={busy} onChange={(e) => change(e.target.value)}>
        {TIMES.map((id) => (
          <option key={id} value={id}>
            {t(`often.${id}`)}
          </option>
        ))}
      </select>
      {note && <span role={note.problem ? "alert" : "status"}> {note.said}</span>}
    </span>
  );
}
