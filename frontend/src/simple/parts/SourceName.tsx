import { useRef, useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import type { Source } from "../types";

/** What a source is called, which an administrator can type over where it stands. An empty name brings back its first. */
export default function SourceName({ source, can, saved }: { source: Source; can: boolean; saved: () => void }) {
  const { locale, t, why } = useCopy();
  const [name, setName] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const dropped = useRef(false);
  const save = async () => {
    const next = name?.trim();
    setName(null);
    if (dropped.current || next === undefined || next === source.label) return;
    try {
      await simple.renameSource(source.name, next, locale);
      setProblem(null);
      saved();
    } catch (e) {
      setProblem(why(e));
    }
  };
  if (name !== null)
    return (
      <input
        className="sv-source-name"
        aria-label={t("sources.name")}
        value={name}
        maxLength={80}
        autoFocus
        onFocus={(e) => e.target.select()}
        onChange={(e) => setName(e.target.value)}
        onBlur={save}
        onKeyDown={(e) => {
          dropped.current = e.key === "Escape";
          if (e.key !== "Enter" && e.key !== "Escape") return;
          e.preventDefault();
          e.currentTarget.blur();
        }}
      />
    );
  return (
    <span className="sv-source-title">
      <span className="sv-col">{source.label}</span>
      {can && (
        <button type="button" className="sv-textlink" aria-label={t("sources.rename_named", { source: source.label })} onClick={() => setName(source.label)}>
          {t("sources.rename")}
        </button>
      )}
      {problem && <span role="alert">{problem}</span>}
    </span>
  );
}
