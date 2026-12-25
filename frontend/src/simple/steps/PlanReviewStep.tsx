import { useCopy } from "../context";
import { Caveat } from "../parts/Basis";
import Disclosure from "../parts/Disclosure";
import Method from "../parts/Method";
import { columnLabel } from "../strings";
import StepShell, { type StepProps } from "./StepShell";

/** What the answer will be. How it is calculated is open from the start when a model wrote it, for the person to read before it runs. */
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
        <Disclosure label={t("plan.how")} open={origin !== "ready"}>
          <Method of={{ steps, assumptions, sources }} />
          <p className="sv-small sv-part">{t(origin === "ready" ? "plan.origin_ready" : "plan.origin_built")}</p>
        </Disclosure>
      </div>
    </StepShell>
  );
}
