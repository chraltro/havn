import type { ReactNode } from "react";
import { brought } from "../brought";
import { useCopy, useEngineerLink } from "../context";
import Disclosure from "./Disclosure";
import Link from "./Link";

export interface MethodOf {
  summary?: string | null;
  steps?: string[];
  assumptions?: string[];
  /** What the reader has answered and asked for along the way. */
  choices?: string[];
  /** The number in one line of SQL. */
  sql?: string | null;
  /** What failed while the answer was made, and what was changed. */
  put_right?: string[];
  /** Whose plan it is: "built" or "model" for the language model's, "ready" or "playbook:…" for a ready question, "by_hand" for a person's own. */
  origin?: string | null;
  /** The tables the number is read from. */
  sources?: string[];
  /** What each of them is, in words, in the same order. */
  read_from?: string[];
  /** The table the number is in for Excel, Power BI and Tableau, and the file behind it. */
  outside?: { table: string; file: string | null } | null;
}

/** Whether the language model decided how it is calculated. */
export const byModel = (of: MethodOf) => of.origin === "built" || of.origin === "model";

/** What the model took for granted, on its own, and that another time it may choose otherwise. */
export function Assumed({ of }: { of: MethodOf }) {
  const { t } = useCopy();
  if (!byModel(of)) return null;
  return (
    <div>
      {!!of.assumptions?.length && (
        <Disclosure label={t("answer.assumptions")}>
          <ul className="sv-rows">
            {of.assumptions.map((line, i) => (
              <li key={i}>{line}</li>
            ))}
          </ul>
        </Disclosure>
      )}
      <p className="sv-small sv-dated">{t("answer.may_differ")}</p>
    </div>
  );
}

export function Lines({ title, lines, numbered }: { title: string; lines?: string[]; numbered?: boolean }) {
  if (!lines?.length) return null;
  const items = lines.map((line, i) => <li key={i}>{line}</li>);
  return (
    <section className="sv-part">
      {title && <h3>{title}</h3>}
      {numbered ? <ol className="sv-rows sv-numbered">{items}</ol> : <ul className="sv-rows">{items}</ul>}
    </section>
  );
}

/** How a number comes about: in words, step by step, what it takes for granted and what it reads. */
export default function Method({ of, children }: { of: MethodOf; children?: ReactNode }) {
  const { t } = useCopy();
  const engineer = useEngineerLink();
  // A table's name is for somebody who works with tables, or for whoever has no words for it.
  const tables = (engineer || !of.read_from) && of.sources?.join(", ");
  return (
    <>
      {/* One step is the whole method, and the summary is there for an answer without any. */}
      {of.steps?.length === 1 ? <p>{of.steps[0]}</p> : !of.steps?.length && of.summary && <p>{of.summary}</p>}
      {(of.steps?.length ?? 0) > 1 && <Lines title={t("plan.steps")} lines={of.steps} numbered />}
      {of.sql && /^count\(\*\)$/i.test(of.sql.trim()) ? <p>{t("plan.counts_rows")}</p> : of.sql && <pre className="sv-code" aria-label="SQL" tabIndex={0}>{of.sql}</pre>}
      <Lines title={t("answer.assumptions")} lines={of.assumptions} />
      <Lines title={t("plan.choices")} lines={of.choices} />
      <Lines title={t("answer.put_right")} lines={of.put_right} />
      {children}
      {!!of.read_from?.length && (
        <section className="sv-part">
          <h3>{t("plan.sources")}</h3>
          <ul className="sv-rows">
            {[...new Set(of.read_from)].map((words) => (
              <li key={words}>{words}</li>
            ))}
          </ul>
        </section>
      )}
      {(of.origin === "ready" || of.origin?.startsWith("playbook:")) && <p className="sv-small">{t("plan.origin_ready")}</p>}
      {(of.outside || tables) && (
        <Disclosure label={t(of.outside ? "answer.tables" : "plan.tables")}>
          {tables && <p className="sv-tables">{tables}</p>}
          {of.outside && (
            <>
              <p className="sv-tables">{t("answer.outside_table", { table: of.outside.table })}</p>
              <p className="sv-inline">
                {brought().pages?.connect && (
                  <Link className="sv-textlink" href="/simple/connect">
                    {t("answer.outside_connect")}
                  </Link>
                )}
                {engineer && of.outside.file && (
                  <a className="sv-textlink" href={`/build?file=${encodeURIComponent(of.outside.file)}`}>
                    {t("answer.outside_engineer")}
                  </a>
                )}
              </p>
            </>
          )}
        </Disclosure>
      )}
    </>
  );
}
