import { useCallback } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { Assumptions } from "../parts/Basis";
import ResultView from "../parts/ResultView";
import type { DrillParams } from "../types";
import StepShell, { type StepProps } from "./StepShell";

export default function ResultStep(p: StepProps) {
  const { locale, t } = useCopy();
  const { answer, headline, table, chart, checks, drill, drill_params } = p.step.props;
  const id = p.session.id;
  const loadDrill = useCallback((params: DrillParams) => simple.sessionDrill(id, params, locale), [id, locale]);
  return (
    <StepShell {...p} asks={{ action: "wrong", back: t("change.back_result") }}>
      <h2 className="sv-answer-title">{answer.title}</h2>
      <ResultView
        title={answer.title}
        headline={headline}
        caveat={answer.caveat}
        table={table}
        chart={chart}
        checks={checks}
        drillParams={drill ? (drill_params ?? []) : null}
        loadDrill={loadDrill}
      >
        <Assumptions lines={answer.assumptions} />
      </ResultView>
    </StepShell>
  );
}
