import { useCopy } from "../context";
import { Caveat } from "../parts/Basis";
import Disclosure from "../parts/Disclosure";
import Method from "../parts/Method";
import { columnLabel } from "../strings";
import StepShell, { type StepProps } from "./StepShell";

/** What the answer will be, in a few lines. How it is calculated opens with a press. */
export default function PlanReviewStep(p: StepProps) {
  const { locale, t } = useCopy();
  const { summary, sources, steps, assumptions, result_columns, labels, origin, choices, caveat } = p.step.props;
  const step = { ...p.step, title: p.step.body || p.step.title, body: null };
  return (
    <StepShell {...p} step={step} asks={{ action: "change", back: t("change.back") }}>
      <p className="sv-cap">{summary}</p>
      <Caveat text={caveat} />
      <dl className="sv-facts">
        <dt>{t("plan.columns")}</dt>
        <dd>{result_columns.map((c: string) => columnLabel(locale, c, labels?.[c.toLowerCase()])).join(", ")}</dd>
        {choices?.length > 0 && (
          <>
            <dt>{t("plan.choices")}</dt>
            <dd>{choices.join(". ")}</dd>
          </>
        )}
      </dl>
      <div className="sv-folds">
        <Disclosure label={t("plan.how")}>
          <Method of={{ steps, assumptions, sources }} />
        </Disclosure>
      </div>
      <p className="sv-small">{t(origin === "ready" ? "plan.origin_ready" : "plan.origin_built")}</p>
    </StepShell>
  );
}
