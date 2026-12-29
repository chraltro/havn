import { useCallback } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import OneName from "../parts/OneName";
import ResultView from "../parts/ResultView";
import type { DrillParams } from "../types";
import StepShell, { type StepProps } from "./StepShell";

export default function ResultStep(p: StepProps) {
  const { locale, t } = useCopy();
  const { answer, headline, explanation, table, chart, checks, against, drill, drill_params, opens, names } = p.step.props;
  const id = p.session.id;
  const loadDrill = useCallback((params: DrillParams, skip?: number, of?: string) => simple.sessionDrill(id, params, locale, skip, of), [id, locale]);
  return (
    <StepShell
      flat {...p} asks={{ action: "wrong", back: t("change.back_result") }}>
      <article className="sv-panel">
      <h2 className="sv-answer-title">{answer.title}</h2>
      <ResultView
        title={answer.title}
        headline={headline}
        explained={{ text: explanation }}
        caveat={answer.caveat}
        table={table}
        chart={chart}
        checks={checks}
        against={against}
        method={answer}
        drillParams={drill ? (drill_params ?? []) : null}
        opens={opens}
        loadDrill={loadDrill}
      />
      <OneName names={names} />
      </article>
    </StepShell>
  );
}
