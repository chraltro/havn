import { useCallback, useEffect } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { markRead } from "../mine";
import OneName from "../parts/OneName";
import Over from "../parts/Over";
import Reply from "../parts/Reply";
import ResultView from "../parts/ResultView";
import { useStart } from "../pages/useStart";
import type { DrillParams } from "../types";
import StepShell, { type StepProps } from "./StepShell";

export default function ResultStep(p: StepProps) {
  const { locale, t } = useCopy();
  const { answer, headline, explanation, table, chart, checks, against, drill, drill_params, opens, names, reply, time } = p.step.props;
  const id = p.session.id;
  const { start: ask, starting } = useStart(null);
  useEffect(() => markRead(id), [id]);
  const loadDrill = useCallback((params: DrillParams, skip?: number, of?: string) => simple.sessionDrill(id, params, locale, skip, of), [id, locale]);
  return (
    <StepShell
      flat {...p} asks={{ action: "wrong", back: t("change.back_result") }}>
      {reply && <Reply to={reply} disabled={p.sending || starting} change={() => p.send("wrong", () => ({ text: reply.asked, values: { change: true } }))} ask={() => ask("new_question", { ask: { text: reply.asked } })} />}
      <article className="sv-panel">
      <h2 className="sv-answer-title">{answer.title}</h2>
      {time && (
        <p className="sv-over-under">
          <Over time={time} disabled={p.sending} pick={(id) => p.send("wrong", () => ({ text: time.choices.find((c: { id: string }) => c.id === id)?.label, values: { time: id } }))} />
        </p>
      )}
      <ResultView
        title={answer.title}
        headline={headline}
        explained={{ text: explanation }}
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
      />
      <OneName names={names} />
      </article>
    </StepShell>
  );
}
