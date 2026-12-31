import { useCallback } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import Noted, { Remember } from "../parts/Noted";
import OneName from "../parts/OneName";
import { WithTime } from "../parts/Over";
import Reply from "../parts/Reply";
import ResultView from "../parts/ResultView";
import type { DrillParams } from "../types";
import StepShell, { type StepProps } from "./StepShell";

export default function ResultStep(p: StepProps) {
  const { locale, t } = useCopy();
  const { answer, headline, explanation, table, chart, checks, against, drill, drill_params, opens, names, reply, time, writing } = p.step.props;
  const id = p.session.id;
  const loadDrill = useCallback((params: DrillParams, skip?: number, of?: string) => simple.sessionDrill(id, params, locale, skip, of), [id, locale]);
  return (
    <StepShell
      flat {...p} asks={{ action: "wrong", back: t("change.back_result") }}>
      {reply && <Reply to={reply} disabled={p.sending} change={() => p.send("wrong", () => ({ text: reply.asked, values: { change: true } }))} ask={() => p.send("wrong", () => ({ text: reply.asked, values: { look: true } }))} />}
      <Remember noted={p.step.props.noted} />
      <article className="sv-panel">
      <h2 className="sv-answer-title">
        <WithTime name={answer.title} time={time} disabled={p.sending} pick={(id) => p.send("wrong", () => ({ text: time.choices.find((c: { id: string }) => c.id === id)?.label, values: { time: id } }))} />
      </h2>
      <ResultView
        title={answer.title}
        headline={headline}
        explained={{ text: explanation, writing }}
        caveat={answer.caveat}
        table={table}
        chart={chart}
        checks={checks}
        against={against}
        time={time}
        method={answer}
        drillParams={drill ? (drill_params ?? []) : null}
        opens={opens}
        loadDrill={loadDrill}
        onCurrency={() => p.send("wrong", { redraw: true })}
      />
      <Noted noted={p.step.props.noted} />
      <OneName names={names} />
      </article>
    </StepShell>
  );
}
