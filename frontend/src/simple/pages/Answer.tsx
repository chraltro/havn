import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { simple, StatusError } from "../api";
import { useCopy } from "../context";
import { when } from "../format";
import ActionBar from "../parts/ActionBar";
import AddToDashboard from "../parts/AddToDashboard";
import Button from "../parts/Button";
import Heading from "../parts/Heading";
import LoadState from "../parts/LoadState";
import ResultView from "../parts/ResultView";
import { navigate } from "../route";
import type { Answer as AnswerData, DrillParams } from "../types";
import { useLoad } from "./useLoad";

export const REFRESH_POLL_MS = 2000;

export default function Answer({ slug }: { slug: string }) {
  const { locale, t } = useCopy();
  const { data, setData, failure, reload } = useLoad<AnswerData>(() => simple.getAnswer(slug, locale), [slug, locale]);
  const [busy, setBusy] = useState<"check" | "refresh" | "delete" | null>(null);
  const [asking, setAsking] = useState(false);
  const [note, setNote] = useState<ReactNode>(null);
  const deleteLink = useRef<HTMLButtonElement>(null);
  const loadDrill = useCallback((params: DrillParams) => simple.drill(slug, params, locale), [slug, locale]);
  const running = !!data?.refresh.running;
  const runFailed = !!data?.refresh.failed;

  const check = useCallback(async () => {
    setBusy("check");
    setNote(null);
    try {
      const got = await simple.check(slug, locale);
      setData((now) => now && { ...now, checks: got.checks, against: got.against, checked_at: got.checked_at, stale: false });
    } catch (e) {
      setNote((e as Error).message);
    } finally {
      setBusy(null);
    }
  }, [slug, locale, setData]);

  useEffect(() => {
    if (!running) return;
    const timer = setInterval(reload, REFRESH_POLL_MS);
    return () => clearInterval(timer);
  }, [running, reload]);

  // The run ended. New numbers need new checks.
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && !running && data) {
      if (runFailed) setNote(t("answer.refresh_failed"));
      else check();
    }
    wasRunning.current = running;
  }, [running, data, runFailed, check, t]);

  // An answer updated since its last check shows a number nothing vouches for yet.
  const stale = !!data?.stale;
  const tried = useRef(false);
  useEffect(() => {
    if (!stale || running || tried.current) return;
    tried.current = true;
    check();
  }, [stale, running, check]);

  // The button that said "keep it" is gone, and the keyboard with it.
  const wasAsking = useRef(false);
  useEffect(() => {
    if (wasAsking.current && !asking) deleteLink.current?.focus();
    wasAsking.current = asking;
  }, [asking]);

  if (!data) return <LoadState failure={failure} retry={reload} />;

  const refresh = async () => {
    setBusy("refresh");
    setNote(null);
    try {
      await simple.refresh(slug);
      setData((now) => now && { ...now, refresh: { running: true, failed: false } });
    } catch (e) {
      setNote(e instanceof StatusError ? t("answer.busy") : (e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  const remove = async () => {
    setBusy("delete");
    try {
      await simple.remove(slug);
      navigate("/simple", { replace: true });
    } catch (e) {
      setNote((e as Error).message);
      setBusy(null);
    }
  };

  const { answer, can } = data;
  const off = busy !== null || running;
  return (
    <div className="sv-page">
      <Heading name={answer.title} />
      <article className="sv-panel">
        <ResultView
          title={answer.title}
          headline={data.headline}
          caveat={answer.caveat}
          table={data.table}
          chart={data.chart}
          checks={data.checks}
          against={data.against}
          checksState={busy === "check" ? "running" : stale ? "stale" : null}
          dated={
            <>
              <span>
                {t("answer.built", {
                  built: when(locale, data.freshness.last_built_at),
                  synced: when(locale, data.freshness.last_sync_at),
                })}
              </span>
              <button type="button" className="sv-textlink" disabled={off} onClick={check}>
                {t(busy === "check" ? "answer.fetching" : "answer.check")}
              </button>
              {can.refresh && (
                <button type="button" className="sv-textlink" disabled={off} onClick={refresh}>
                  {t("answer.refresh")}
                </button>
              )}
            </>
          }
          method={answer}
          last={
            can.delete &&
            !off &&
            !asking && (
              <button ref={deleteLink} type="button" className="sv-textlink sv-delete" onClick={() => setAsking(true)}>
                {t("answer.delete")}
              </button>
            )
          }
          drillParams={data.drill_params}
          loadDrill={loadDrill}
        />
      </article>
      {asking ? (
        <ActionBar note={note ?? undefined} left={<span role="alert">{t("answer.delete_ask")}</span>}>
          <Button key="keep" autoFocus disabled={busy !== null} onClick={() => setAsking(false)}>
            {t("action.keep")}
          </Button>
          <Button kind="danger" disabled={busy !== null} onClick={remove}>
            {t("answer.delete")}
          </Button>
        </ActionBar>
      ) : (
        <ActionBar
          note={note ?? undefined}
          left={<span role="status">{running && t("answer.refreshing")}</span>}
        >
          <AddToDashboard slug={slug} disabled={off} say={setNote} />
        </ActionBar>
      )}
    </div>
  );
}
