import { useCopy } from "../context";
import { Assumptions, Caveat } from "../parts/Basis";
import { columnLabel } from "../strings";
import StepShell, { type StepProps } from "./StepShell";

export default function PlanReviewStep(p: StepProps) {
  const { locale, t } = useCopy();
  const { summary, sources, steps, assumptions, result_columns, labels, origin, choices, caveat } = p.step.props;
  return (
    <StepShell {...p} asks={{ action: "change", back: t("change.back") }}>
      <p>{summary}</p>
      <Caveat text={caveat} />
      <section className="sv-section">
        <h2>{t("plan.steps")}</h2>
        <ol className="sv-rows sv-numbered">
          {steps.map((s: string, i: number) => (
            <li key={i}>{s}</li>
          ))}
        </ol>
      </section>
      <Assumptions lines={assumptions} />
      <dl className="sv-facts">
        {choices?.length > 0 && (
          <>
            <dt>{t("plan.choices")}</dt>
            <dd>{choices.join(". ")}</dd>
          </>
        )}
        <dt>{t("plan.columns")}</dt>
        <dd>{result_columns.map((c: string) => columnLabel(locale, c, labels?.[c.toLowerCase()])).join(", ")}</dd>
        <dt>{t("plan.sources")}</dt>
        <dd>{sources.join(", ")}</dd>
      </dl>
      <p className="sv-small">{t(origin === "ready" ? "plan.origin_ready" : "plan.origin_built")}</p>
    </StepShell>
  );
}
