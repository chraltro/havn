import type { ReactNode } from "react";
import { useCopy } from "../context";
import { moment, monthsIn } from "../format";
import type { ReportContent, ReportSection } from "../types";
import ChecksList from "./ChecksList";
import DataTable from "./DataTable";
import Disclosure from "./Disclosure";

interface Part {
  section: ReportSection;
  name: string;
}

/** On screen behind a line, on paper in full: nothing can be opened there. */
function Folded({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <div className="sv-noprint">
        <Disclosure label={label}>{children}</Disclosure>
      </div>
      <div className="sv-printonly" aria-hidden="true">
        <h3>{label}</h3>
        {children}
      </div>
    </>
  );
}

/** What the report says once about all of it: who stands behind it, when the numbers are from, and what a check is. */
function About({ report, ready }: { report: ReportContent; ready: boolean }) {
  const { locale, t } = useCopy();
  const { sections, author, wrote } = report;
  const times = (key: "loaded_at" | "built_at" | "checked_at") => sections.map((s) => s[key]).filter((x): x is string => !!x).sort();
  const [loaded, built, checked] = [times("loaded_at"), times("built_at"), times("checked_at")];
  const lines: string[] = [];
  // Older reports do not know whose words they are.
  if (ready && wrote) lines.push(author ? t(`report.wrote_${wrote}_by`, { who: author }) : wrote === "person" ? "" : t(`report.wrote_${wrote}`));
  if (loaded.length) {
    const [first, last] = [moment(locale, loaded[0]), moment(locale, loaded[loaded.length - 1])];
    lines.push(first === last ? t("report.loaded", { when: first }) : t("report.loaded_between", { first, last }));
  }
  if (!loaded.length && built.length) lines.push(t("report.built", { when: moment(locale, built[0]) }));
  if (checked.length) {
    // One time for all of them, or which part was checked when.
    const at = [...new Set(checked.map((x) => moment(locale, x)))];
    const parts = (when: string) => sections.flatMap((s, i) => (s.checked_at && moment(locale, s.checked_at) === when ? [String(i + 1)] : []));
    const and = (all: string[]) => (all.length < 2 ? all.join("") : t("list.and", { first: all.slice(0, -1).join(", "), last: all[all.length - 1] }));
    lines.push(t("report.checks_whole", { when: at.length === 1 ? at[0] : and(at.map((when) => t("report.checked_part", { when, parts: and(parts(when)) }))) }));
  }
  // Whether there is a budget is known for reports made since they have one.
  if (sections.some((s) => s.budget !== undefined) && !sections.some((s) => s.budget)) lines.push(t("report.no_budget"));
  if (ready && report.later) lines.push(t("report.later", { months: monthsIn(locale, report.later) }));
  const said = lines.filter(Boolean);
  if (!said.length) return null;
  return (
    <section className="sv-answer sv-together sv-about-all">
      <h2>{t("report.about_all")}</h2>
      {said.map((line) => (
        <p key={line} className="sv-small">
          {line}
        </p>
      ))}
    </section>
  );
}

/** The end of the report: the numbers behind the charts and the checks, where they are chosen, and what is true of all of it. */
export default function ReportEnd({ report, ready, nameOf }: { report: ReportContent; ready: boolean; nameOf: (s: ReportSection, i: number) => string }) {
  const { t } = useCopy();
  const all: Part[] = report.sections.map((section, i) => ({ section, name: nameOf(section, i) }));
  const numbers = all.filter((p) => p.section.numbers?.rows.length);
  const checks = report.appendix?.checks ? all.filter((p) => p.section.checks.length) : [];
  return (
    <>
      <About report={report} ready={ready} />
      {(numbers.length > 0 || checks.length > 0) && (
        <section className="sv-answer sv-appendix">
          <h2>{t("report.appendix")}</h2>
          {numbers.length > 0 && (
            <Folded label={t("report.numbers")}>
              <div className="sv-appendix-numbers">
                {numbers.map(({ section, name }) => (
                  <div key={section.slug} className="sv-appendix-part">
                    <h4>{name}</h4>
                    <DataTable still printed amounts={section.look?.amounts} table={section.numbers!} label={name} />
                  </div>
                ))}
              </div>
            </Folded>
          )}
          {checks.length > 0 && (
            <Folded label={t("report.checks")}>
              <div className="sv-appendix-checks">
                {checks.map(({ section, name }) => (
                  <div key={section.slug} className="sv-appendix-part">
                    <h4>{name}</h4>
                    <ChecksList checks={section.checks} />
                  </div>
                ))}
              </div>
            </Folded>
          )}
        </section>
      )}
    </>
  );
}
