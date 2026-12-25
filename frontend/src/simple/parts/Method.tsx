import type { ReactNode } from "react";
import { useCopy } from "../context";

export interface MethodOf {
  summary?: string | null;
  steps?: string[];
  assumptions?: string[];
  /** The tables the number is read from. */
  sources?: string[];
}

function Lines({ title, lines, numbered }: { title: string; lines?: string[]; numbered?: boolean }) {
  if (!lines?.length) return null;
  const items = lines.map((line, i) => <li key={i}>{line}</li>);
  return (
    <section className="sv-part">
      <h3>{title}</h3>
      {numbered ? <ol className="sv-rows sv-numbered">{items}</ol> : <ul className="sv-rows">{items}</ul>}
    </section>
  );
}

/** How a number comes about: in words, step by step, what it takes for granted and what it reads. */
export default function Method({ of, children }: { of: MethodOf; children?: ReactNode }) {
  const { t } = useCopy();
  return (
    <>
      {of.summary && <p>{of.summary}</p>}
      <Lines title={t("plan.steps")} lines={of.steps} numbered />
      <Lines title={t("answer.assumptions")} lines={of.assumptions} />
      {children}
      {!!of.sources?.length && (
        <section className="sv-part">
          <h3>{t("plan.sources")}</h3>
          <p className="sv-tables">{of.sources.join(", ")}</p>
        </section>
      )}
    </>
  );
}
