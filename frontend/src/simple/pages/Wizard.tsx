import { useEffect, useRef, useState } from "react";
import { useCopy } from "../context";
import { choosePeriod } from "../dashboards";
import { PENDING_AFTER_MS } from "../motion";
import Button from "../parts/Button";
import Waiting from "../../Waiting";
import Notice from "../parts/Notice";
import StepFrame from "../parts/StepFrame";
import { navigate } from "../route";
import { STEPS } from "../steps";
import type { Payload } from "../types";
import Undecided from "./Undecided";
import { useTellWhenReady } from "../tellWhenReady";
import { seedSession, useWizard } from "../useWizard";

/**
 * The step to show now. A pending step is held back for a moment while the old
 * one stays, so work that is already done never flashes a progress screen.
 */
function useSettled(view: Payload | null) {
  const [shown, setShown] = useState<Payload | null>(view?.step.pending ? null : view);
  const latest = useRef(view);
  latest.current = view;
  const id = view?.step.id;
  const wait = !!view?.step.pending && shown?.step.id !== id;
  useEffect(() => {
    if (!id) return;
    if (!wait) {
      setShown(latest.current);
      return;
    }
    const timer = setTimeout(() => setShown(latest.current), PENDING_AFTER_MS);
    return () => clearTimeout(timer);
  }, [id, wait]);
  return { settled: wait ? shown : view, waiting: wait };
}

export default function Wizard({ id }: { id: string }) {
  const { t } = useCopy();
  const w = useWizard(id);
  const { settled, waiting } = useSettled(w.view);
  const tell = useTellWhenReady(w.view);
  const now = w.view?.session.id;

  // "Connect another" and "ask" answer with a new session's first step.
  useEffect(() => {
    if (!w.view || !now || now === id || w.sending) return;
    seedSession(w.view);
    navigate(`/simple/new/${encodeURIComponent(now)}`, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [now, w.sending]);

  // A conversation with nothing left to say leads on by itself.
  const forward = w.view?.step.props?.forward as string | undefined;
  const period = w.view?.step.props?.period as { dashboard: string; id: string } | undefined;
  useEffect(() => {
    if (period) choosePeriod(period.dashboard, period.id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [period?.dashboard, period?.id]);
  useEffect(() => {
    if (forward) navigate(forward, { replace: true });
  }, [forward]);

  if (w.undo)
    return (
      <Notice title={t("state.left_title")} undo={w.undo}>
        {w.view?.session.asked && <span className="sv-asked">{w.view.session.asked}</span>}
      </Notice>
    );
  if (w.left)
    return (
      <Notice title={t("state.left_title")}>
        {t("state.left_text")}
        {w.view?.session.asked && <span className="sv-asked sv-below">{w.view.session.asked}</span>}
      </Notice>
    );
  if (w.gone) return <Notice title={t("state.missing_title")}>{t("state.gone_text")}</Notice>;
  if (!settled) {
    if (w.offline)
      return (
        <Notice title={t("nav.home")} retry={w.retry}>
          {t("state.load_failed")}
        </Notice>
      );
    return (
      <div className="sv-page">
        <Waiting label={t("state.loading")} lines={4} />
      </div>
    );
  }

  const { step, session } = settled;
  const Step = STEPS[step.component];
  if (!Step)
    return <Notice title={t("state.unknown_title")}>{t("state.unknown_text", { component: step.component })}</Notice>;

  const note = w.offline ? (
    <>
      <span>{t(step.pending ? "state.offline_work" : "state.offline")}</span>
      <Button small onClick={w.retry}>
        {t("action.retry")}
      </Button>
    </>
  ) : w.refused ? (
    <span>{w.refused}</span>
  ) : undefined;

  // One job after another is one wait: the list of what is done grows where it stands.
  const page = step.component === "progress" ? `working-${session.id}` : step.id;
  return (
    <StepFrame id={page}>
      <Step
        key={page}
        step={step}
        session={session}
        sending={w.sending || waiting}
        offline={w.offline}
        fieldErrors={w.fieldErrors}
        send={w.send}
        cancel={w.cancel}
        note={note}
        tell={tell}
        after={session.kind === "new_question" && step.state === "goal" && <Undecided />}
      />
    </StepFrame>
  );
}
