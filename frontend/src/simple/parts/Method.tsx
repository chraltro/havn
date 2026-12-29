import type { ReactNode } from "react";
import { useCopy, useEngineerLink } from "../context";
import Link from "./Link";

export interface MethodOf {
  summary?: string | null;
  steps?: string[];
  assumptions?: string[];
  /** What the reader has answered and asked for along the way. */
  choices?: string[];
  /** What failed while the answer was made, and what was changed. */
  put_right?: string[];
  /** Whether the language model wrote the plan or it is a ready question. */
  origin?: "ready" | "built";
  /** The tables the number is read from. */
  sources?: string[];
  /** What each of them is, in words, in the same order. */
  read_from?: string[];
  /** The table the number is in for Excel, Power BI and Tableau, and the file behind it. */
  outside?: { table: string; file: string | null } | null;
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
  const engineer = useEngineerLink();
  return (
    <>
      {of.summary && <p>{of.summary}</p>}
      <Lines title={t("plan.steps")} lines={of.steps} numbered />
      <Lines title={t("answer.assumptions")} lines={of.assumptions} />
      <Lines title={t("plan.choices")} lines={of.choices} />
      <Lines title={t("answer.put_right")} lines={of.put_right} />
      {children}
      {!!of.sources?.length && (
        <section className="sv-part">
          <h3>{t("plan.sources")}</h3>
          {of.read_from && (
            <ul className="sv-rows">
              {[...new Set(of.read_from)].map((words) => (
                <li key={words}>{words}</li>
              ))}
            </ul>
          )}
          {(engineer || !of.read_from) && <p className="sv-tables">{of.sources.join(", ")}</p>}
        </section>
      )}
      {of.origin && <p className="sv-small">{t(of.origin === "ready" ? "plan.origin_ready" : "plan.origin_built")}</p>}
      {of.outside && (
        <section className="sv-part">
          <h3>{t("answer.outside")}</h3>
          <p className="sv-tables">{t("answer.outside_table", { table: of.outside.table })}</p>
          <p className="sv-inline">
            <Link className="sv-textlink" href="/simple/connect">
              {t("answer.outside_connect")}
            </Link>
            {engineer && of.outside.file && (
              <a className="sv-textlink" href={`/build?file=${encodeURIComponent(of.outside.file)}`}>
                {t("answer.outside_engineer")}
              </a>
            )}
          </p>
        </section>
      )}
    </>
  );
}
