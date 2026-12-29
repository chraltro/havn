import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { simple, StatusError } from "../api";
import { useCopy } from "../context";
import { moment } from "../format";
import ActionBar from "../parts/ActionBar";
import AddToDashboard from "../parts/AddToDashboard";
import ChangedSince from "../parts/ChangedSince";
import { Apart } from "../parts/OneName";
import Button from "../parts/Button";
import Deleting from "../parts/Deleting";
import AnswerTitle from "../parts/AnswerTitle";
import { useWriting } from "../parts/Explanation";
import FollowUp from "../parts/FollowUp";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import Moved from "../parts/Moved";
import { saidOnCard, type Opened } from "../parts/pressed";
import ResultView from "../parts/ResultView";
import { listed, samplesText } from "../parts/Samples";
import { navigate } from "../route";
import { useZoom } from "../textSize";
import type { Answer as AnswerData, AnswerUses, DrillParams } from "../types";
import { answerKey } from "../seen";
import { useLoad } from "./useLoad";
import { useProgress } from "./useProgress";

export default function Answer({ slug }: { slug: string }) {
  useZoom();
  const { locale, t, why } = useCopy();
  // What an administrator asked to see is for this page only: it is not kept with what the page remembers.
  const [revealed, setRevealed] = useState<AnswerData | null>(null);
  useEffect(() => setRevealed(null), [slug, locale]);
  const { data, setData, failure, reload } = useLoad<AnswerData>(() => simple.getAnswer(slug, locale), [slug, locale], () => answerKey(slug, locale));
  const [busy, setBusy] = useState<"check" | "refresh" | "delete" | "form" | null>(null);
  // Kept from the start: a panel that opens puts a step of its own in the history.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const from = useMemo(() => window.history.state as Opened | null, [slug]);
  const [asking, setAsking] = useState(false);
  const [uses, setUses] = useState<AnswerUses | null>(null);
  const [all, setAll] = useState(false);
  const [typing, setTyping] = useState(false);
  const on = [...(uses?.dashboards ?? []), ...(uses?.reports ?? [])];
  useEffect(() => {
    if (!asking) return;
    setAll(false);
    simple.uses(slug).then(setUses, () => setUses(null));
  }, [asking, slug]);
  const [note, setNote] = useState<ReactNode>(null);
  const [wording, setWording] = useState(false);
  /** When somebody pressed for the checks here, which else look the same as before. */
  const [checkedAt, setCheckedAt] = useState<string | null>(null);
  /** The answer whose form was changed here just now. */
  const [formed, setFormed] = useState<string | null>(null);
  const deleteLink = useRef<HTMLButtonElement>(null);
  const text = useWriting(slug, reload);
  const loadDrill = useCallback((params: DrillParams, skip?: number, of?: string) => simple.drill(slug, params, locale, !!revealed, skip, of), [slug, locale, revealed]);
  const running = !!data?.refresh.running;
  const runFailed = !!data?.refresh.failed;

  const check = useCallback(async () => {
    setBusy("check");
    setNote(null);
    try {
      const got = await simple.check(slug, locale);
      setData((now) => now && { ...now, checks: got.checks, against: got.against, checked_at: got.checked_at, stale: false });
      return got.checked_at;
    } catch (e) {
      setNote(why(e));
    } finally {
      setBusy(null);
    }
  }, [slug, locale, setData]);

  useProgress(running, () => simple.progress(slug), reload);

  // The run ended. New numbers need new checks, and a text about the old ones is written again.
  const wasRunning = useRef(false);
  const [updates, setUpdates] = useState(0);
  const hadText = useRef(false);
  const { start: write } = text;
  useEffect(() => {
    // What a person wrote is not written over by a language model.
    if (data?.explanation) hadText.current = !data.explanation.own;
    if (wasRunning.current && !running && data) {
      if (runFailed) setNote(t("answer.refresh_failed"));
      else {
        setUpdates((n) => n + 1);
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
      setNote(e instanceof StatusError ? t("answer.busy") : why(e));
    } finally {
      setBusy(null);
    }
  };
  const remove = async () => {
    setBusy("delete");
    try {
      await simple.remove(slug, all);
      navigate("/simple", { replace: true });
    } catch (e) {
      setNote(why(e));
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

  const reword = async (words: string) => {
    setNote(null);
    try {
      await simple.rewrite(slug, words, locale);
      await reload();
      setWording(false);
    } catch (e) {
      setNote(why(e));
    }
  };

  const reveal = async () => {
    setNote(null);
    try {
      setRevealed(await simple.getAnswer(slug, locale, true));
    } catch (e) {
      setNote(why(e));
    }
  };

  const reform = async (form: string) => {
    setBusy("form");
    setNote(null);
    try {
      await simple.reform(slug, form, locale);
      setFormed(slug);
      await reload();
    } catch (e) {
      setNote(why(e));
    } finally {
      setBusy(null);
    }
  };

  const { answer, can } = data;
  const worn = from?.worn;
  const dressed = (h: AnswerData["headline"]) => (h && worn?.colours ? { ...h, look: { ...h.look, ...worn.colours } } : h);
  const off = busy !== null || running;
  return (
    <div className="sv-page">
      <AnswerTitle
        title={answer.title}
        shown={worn?.title}
        rename={can.rename ? rename : undefined}
        button={deleteLink}
        children={can.share && <Link className="sv-textlink sv-small sv-noprint" href={`/simple/share?answer=${encodeURIComponent(slug)}`}>{t("action.share")}</Link>}
        items={[can.rename && !!data.headline && !data.headline.impossible && { label: t("explain.edit"), onPick: () => setWording(true) }, { label: t("report.print"), onPick: () => window.print() }, can.delete && !off && { label: t("answer.delete"), danger: true, onPick: () => setAsking(true) }]}
      />
      <div className="sv-noprint">
        <Moved answers={[slug]} updates={updates} />
      </div>
      <article className="sv-panel">
        <ResultView
          title={answer.title}
          company={data.company}
          headline={dressed((revealed ?? data).headline)}
          explained={{ text: data.explanation, writing: text.writing, onWrite: can.explain && !running ? write : undefined, own: can.rename ? { open: wording, set: setWording, save: reword } : undefined }}
          caveat={answer.caveat}
          onCard={saidOnCard(from, slug, data.headline)}
          table={(revealed ?? data).table}
          fileTable={data.table}
          stars={
            data.hidden?.length ? (
              <p className="sv-small">
                {revealed ? t("answer.revealed") : t("answer.stars", { columns: data.hidden.join(", ") })}{" "}
                {can.reveal && (
                  <button type="button" className="sv-textlink" onClick={revealed ? () => setRevealed(null) : reveal}>
                    {t(revealed ? "answer.unreveal" : "answer.reveal")}
                  </button>
                )}
              </p>
            ) : undefined
          }
          chart={data.chart}
          checks={data.checks}
          against={data.against}
          checksState={busy === "check" ? "running" : stale ? "stale" : null}
          dated={
            <>
              {!!data.samples?.length && <span>{samplesText(t, data.samples)}</span>}
              <span>
                {t(data.freshness.last_sync_at ? "answer.built" : "answer.built_only", {
                  built: data.freshness.last_built_at ? moment(locale, data.freshness.last_built_at) : t("when.never"),
                  synced: data.freshness.last_sync_at ? moment(locale, data.freshness.last_sync_at) : t("when.never"),
                })}
              </span>
              <button type="button" className="sv-textlink" disabled={off} onClick={() => check().then((at) => setCheckedAt(at ?? null))}>
                {t(busy === "check" ? "answer.fetching" : "answer.check")}
              </button>
              <span role="status">{checkedAt && busy !== "check" && t("answer.checked", { when: moment(locale, checkedAt) })}</span>
              {can.refresh && (
                <button type="button" className="sv-textlink" disabled={off} onClick={refresh}>
                  {t("answer.refresh")}
                </button>
              )}
            </>
          }
          method={answer}
          before={data.changed && <ChangedSince slug={slug} changed={data.changed} can={!!can.ask} />}
          last={
            !!data.names?.length && (
              <section className="sv-part">
                <h3>{t("names.elsewhere")}</h3>
                {data.names.map((n) => (
                  <Apart key={n.name} name={n} own={slug} />
                ))}
              </section>
            )
          }
          shownAs={can.rename && data.form && data.forms ? { form: data.form, forms: data.forms, busy: off, saved: formed === slug, change: reform } : undefined}
          drillParams={data.drill_params}
          opens={data.opens}
          loadDrill={loadDrill}
        />
      </article>
      {can.ask && <FollowUp slug={slug} disabled={busy === "delete"} onText={setTyping} />}
      {asking ? (
        <ActionBar note={note ?? undefined} left={
            <Deleting
              text={[t(uses?.tables.length ? "answer.delete_short" : "answer.delete_ask"), !!on.length && t("answer.delete_on", { names: listed(t, on) })].filter(Boolean).join(" ")}
              more={!!uses?.tables.length && t(uses.jobs ? "answer.delete_all_jobs" : "answer.delete_all")}
              on={all}
              change={setAll}
            />
          }>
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
          <AddToDashboard slug={slug} disabled={off} quiet={typing} say={setNote} />
        </ActionBar>
      )}
    </div>
  );
}
