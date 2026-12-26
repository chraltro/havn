import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { simple, StatusError } from "../api";
import { useCopy } from "../context";
import { when } from "../format";
import ActionBar from "../parts/ActionBar";
import AddToDashboard from "../parts/AddToDashboard";
import Button from "../parts/Button";
import AnswerTitle from "../parts/AnswerTitle";
import { useWriting } from "../parts/Explanation";
import FollowUp from "../parts/FollowUp";
import LoadState from "../parts/LoadState";
import ResultView from "../parts/ResultView";
import { navigate } from "../route";
import type { Answer as AnswerData, DrillParams } from "../types";
import { answerKey } from "../seen";
import { useLoad } from "./useLoad";
import { useProgress } from "./useProgress";

export default function Answer({ slug }: { slug: string }) {
  const { locale, t } = useCopy();
  const { data, setData, failure, reload } = useLoad<AnswerData>(() => simple.getAnswer(slug, locale), [slug, locale], () => answerKey(slug, locale));
  const [busy, setBusy] = useState<"check" | "refresh" | "delete" | "form" | null>(null);
  const [asking, setAsking] = useState(false);
  const [note, setNote] = useState<ReactNode>(null);
  const deleteLink = useRef<HTMLButtonElement>(null);
  const text = useWriting(slug, reload);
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

  useProgress(running, () => simple.progress(slug), reload);

  // The run ended. New numbers need new checks, and a text about the old ones is written again.
  const wasRunning = useRef(false);
  const hadText = useRef(false);
  const { start: write } = text;
  useEffect(() => {
    if (data?.explanation) hadText.current = true;
    if (wasRunning.current && !running && data) {
      if (runFailed) setNote(t("answer.refresh_failed"));
      else {
        check();
        if (hadText.current && data.can.explain) write();
      }
    }
    wasRunning.current = running;
  }, [running, data, runFailed, check, write, t]);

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

  const rename = async (title: string) => {
    const named = (to: string) => setData((now) => now && { ...now, answer: { ...now.answer, title: to } });
    const before = data.answer.title;
    setNote(null);
    named(title);
    try {
      await simple.rename(slug, title, locale);
    } catch {
      named(before);
      setNote(t("answer.rename_failed"));
    }
  };

  const reform = async (form: string) => {
    setBusy("form");
    setNote(null);
    try {
      await simple.reform(slug, form, locale);
      await reload();
    } catch (e) {
      setNote((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const { answer, can } = data;
  const off = busy !== null || running;
  return (
    <div className="sv-page">
      <AnswerTitle title={answer.title} rename={can.rename ? rename : undefined} />
      <article className="sv-panel">
        <ResultView
          title={answer.title}
          headline={data.headline}
          explained={{ text: data.explanation, writing: text.writing, onWrite: can.explain && !running ? write : undefined }}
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
          shownAs={can.rename && data.form && data.forms ? { form: data.form, forms: data.forms, busy: off, change: reform } : undefined}
          drillParams={data.drill_params}
          loadDrill={loadDrill}
        />
      </article>
      {can.ask && <FollowUp slug={slug} disabled={busy === "delete"} />}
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
          note={note ?? (text.failed ? t("explain.failed") : undefined)}
          left={<span role="status">{running && t("answer.refreshing")}</span>}
        >
          <AddToDashboard slug={slug} disabled={off} say={setNote} />
        </ActionBar>
      )}
    </div>
  );
}
