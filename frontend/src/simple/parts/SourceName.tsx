import { useEffect, useRef, useState, type ReactNode } from "react";
import { Kept } from "../../api";
import { simple } from "../api";
import { useCopy } from "../context";
import type { Source } from "../types";

/** What a source is called, with `children` beside it. `typing` makes it a field, and an empty name brings back its first. */
export default function SourceName({ source, typing, done, saved, children }: { source: Source; typing: boolean; done: () => void; saved: () => void; children?: ReactNode }) {
  const { locale, t, why } = useCopy();
  const [name, setName] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const dropped = useRef(false);
  useEffect(() => {
    dropped.current = false;
    setName(typing ? source.label : null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [typing]);
  const save = async () => {
    const next = name?.trim();
    setName(null);
    done();
    if (dropped.current || next === undefined || next === source.label) return;
    try {
      await simple.renameSource(source.name, next, source.label, locale);
      setProblem(null);
      saved();
    } catch (e) {
      if (e instanceof Kept) saved();
      else setProblem(why(e));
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
      {children}
      {problem && <span role="alert">{problem}</span>}
    </span>
  );
}
