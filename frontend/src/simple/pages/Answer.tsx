import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Kept } from "../../api";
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
import { useBoards } from "../boards/context";
import Sheet from "../boards/Sheet";
import { useNarrow } from "../motion";
import LoadState from "../parts/LoadState";
import Mark from "../parts/Mark";
import Morning from "../parts/Morning";
import Moved from "../parts/Moved";
import { saidOnCard, type Opened } from "../parts/pressed";
import Reply from "../parts/Reply";
import { brought } from "../brought";
import Logo from "../parts/Logo";
import ResultView from "../parts/ResultView";
import { listed, samplesText } from "../parts/Samples";
import { doLater } from "../later";
import { navigate } from "../route";
import { useZoom } from "../textSize";
import type { Answer as AnswerData, AnswerUses, DrillParams, ReplyTo } from "../types";
import { answerKey } from "../seen";
import { useLoad } from "./useLoad";
import { useProgress } from "./useProgress";
import { useStart } from "./useStart";

export default function Answer({ slug }: { slug: string }) {
  const { ShowSomebody } = brought();
  useZoom();
  const { locale, t, why } = useCopy();
  // What an administrator asked to see is for this page only: it is not kept with what the page remembers.
  const [revealed, setRevealed] = useState<AnswerData | null>(null);
  useEffect(() => setRevealed(null), [slug, locale]);
  const { data: own, setData, failure, reload } = useLoad<AnswerData>(() => simple.getAnswer(slug, locale), [slug, locale], () => answerKey(slug, locale));
  /** The stretch of time the reader has picked, when it is not the answer's own. The address has it, for a reload and for the way back. */
  const [time, setTime] = useState(() => new URLSearchParams(window.location.search).get("time"));
  const [over, setOver] = useState<AnswerData | null>(null);
  const data = own && over && time ? { ...own, ...over, answer: { ...over.answer, title: own.answer.title }, checks: own.checks, checked_at: own.checked_at, stale: own.stale, against: own.against, refresh: own.refresh } : own;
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
  const [mailing, setMailing] = useState(false);
  /** Which dashboard it is to stand on is being chosen. */
  const [placing, setPlacing] = useState(false);
  /** The box to ask in stands under the title, where somebody pressed for it, and else under the answer. */
  const [asksAtTop, setAsksAtTop] = useState(false);
  const [reply, setReply] = useState<ReplyTo | null>(null);
  const { start: again, starting, problem: refused } = useStart(null);
  useEffect(() => {
    setReply(null);
    setAsksAtTop(false);
    setTime(new URLSearchParams(window.location.search).get("time"));
  }, [slug]);
  /** When somebody pressed for the checks here, which else look the same as before. */
  const [checkedAt, setCheckedAt] = useState<string | null>(null);
  /** The answer whose form was changed here just now. */
  const [formed, setFormed] = useState<string | null>(null);
  const deleteLink = useRef<HTMLButtonElement>(null);
  const text = useWriting(slug, reload);
  const loadDrill = useCallback((params: DrillParams, skip?: number, of?: string) => simple.drill(slug, params, locale, !!revealed, skip, of, time), [slug, locale, revealed, time]);
  /** The number a link was to. The address is the page's own from then on, until a number is opened. */
  const [figure] = useState(() => {
    const asked = new URLSearchParams(window.location.search);
    const found = asked.get("figure");
    if (!found) return null;
    asked.delete("figure");
    window.history.replaceState(window.history.state, "", window.location.pathname + (asked.size ? `?${asked}` : ""));
    return found;
  });
  const addressOf = useCallback((one: string) => `/simple/a/${encodeURIComponent(slug)}?${new URLSearchParams([...(time ? [["time", time]] : []), ["figure", one]])}`, [slug, time]);
  const loaded = own?.freshness.last_built_at;
  useEffect(() => {
    if (!time) return setOver(null);
    let gone = false;
    simple.getAnswer(slug, locale, false, time).then(
      (got) => !gone && setOver(got),
      (e) => {
        if (gone) return;
        setTime(null);
        setNote(why(e));
      },
    );
    return () => {
      gone = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug, locale, time, loaded]);
  const pickTime = (id: string) => {
    const to = id === own?.time?.id ? null : id;
    setNote(null);
    setRevealed(null);
    setTime(to);
    window.history.replaceState(window.history.state, "", window.location.pathname + (to ? `?time=${to}` : ""));
  };
  const [fill, setFill] = useState<{ text: string } | null>(null);
  // On a phone the question about the answer is in the bar at the bottom, where it is on every page, and not in a second box over it.
  const boards = useBoards();
  const setAbout = boards?.setAbout;
  const narrow = useNarrow();
  const inBar = !!setAbout && narrow && !!own?.can.ask && !(own.shut && !revealed);
  useEffect(() => {
    if (!inBar) return;
    setAbout({ label: t("follow.title"), ask: () => setAsksAtTop(true) });
    return () => setAbout(null);
  }, [inBar, setAbout, t]);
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
  }, [slug, locale, setData, why]);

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

  const toFront = async (on: boolean) => {
    setNote(null);
    try {
      await simple.onFront(slug, on);
      setData((now) => now && { ...now, front: on });
      setNote(t(on ? "answer.on_front" : "answer.off_front"));
    } catch (e) {
      setNote(why(e));
    }
  };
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
      if (all) doLater(`rest ${slug}`, () => void simple.removeRest(slug).catch(() => null));
      navigate("/simple", { replace: true, state: { deleted: slug, title: data.answer.title, whole: all } });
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
      await simple.rename(slug, title, before, locale);
    } catch (e) {
      if (e instanceof Kept) return void reload();
      named(before);
      setNote(t("answer.rename_failed"));
    }
  };

  const reword = async (words: string) => {
    setNote(null);
    try {
      await simple.rewrite(slug, words, data.explanation?.text ?? "", locale);
      await reload();
      setWording(false);
    } catch (e) {
      if (e instanceof Kept) {
        await reload();
        return setWording(false);
      }
      setNote(why(e));
    }
  };

  const reveal = async () => {
    setNote(null);
    try {
      setRevealed(await simple.getAnswer(slug, locale, true, time));
    } catch (e) {
      setNote(why(e));
    }
  };

  const reform = async (form: string) => {
    setBusy("form");
    setNote(null);
    try {
      await simple.reform(slug, form, data.form, locale);
      setFormed(slug);
      await reload();
    } catch (e) {
      if (e instanceof Kept) await reload();
      else setNote(why(e));
    } finally {
      setBusy(null);
    }
  };

  const { answer, can } = data;
  const together = can.ask && data.alike;
  const followUp = (
    <FollowUp
      slug={slug}
      disabled={busy === "delete"}
      onText={setTyping}
      fill={fill}
      autoFocus={asksAtTop}
      time={time}
      onReply={(got) => {
        setReply(got);
        if (got) {
          setAsksAtTop(false);
          window.scrollTo({ top: 0 });
        }
      }}
    />
  );
  const worn = from?.worn;
  const dressed = (h: AnswerData["headline"]) => (h && worn?.colours ? { ...h, look: { ...h.look, ...worn.colours } } : h);
  const off = busy !== null || running;
  const stars = !!data.hidden?.length && (
    <p className="sv-small">
      {revealed ? t("answer.revealed") : t("answer.stars", { columns: data.hidden.join(", ") })}{" "}
      {can.reveal && (
        <button type="button" className="sv-textlink" onClick={revealed ? () => setRevealed(null) : reveal}>
          {t(revealed ? "answer.unreveal" : "answer.reveal")}
        </button>
      )}
    </p>
  );
  /** Nothing here can be seen, so the page says so and offers only what can still be done with it. */
  const shut = !!data.shut && !revealed;
  return (
    <div className="sv-page sv-one-answer">
      <div className="sv-from sv-printonly">
        <Logo />
        {data.company && <p>{data.company}</p>}
      </div>
      <AnswerTitle
        title={answer.title}
        shown={worn?.title}
        time={shut ? undefined : data.time}
        onTime={pickTime}
        rename={can.rename ? rename : undefined}
        children={
          <>
            {!shut && can.share && ShowSomebody && !asking && !mailing && <ShowSomebody as="link" kind="answer" about={slug} title={answer.title} time={time} disabled={off} say={setNote} />}
            {can.ask && !shut && !asksAtTop && !inBar && (
              <button type="button" className="sv-textlink sv-small sv-noprint" onClick={() => setAsksAtTop(true)}>
                {t("follow.ask")}
              </button>
            )}
          </>
        }
        button={deleteLink}
        items={[...(shut ? [] : [can.rename && !!data.headline && !data.headline.impossible && { label: t("explain.edit"), onPick: () => setWording(true) }, can.share && ShowSomebody && { label: t("show.with"), onPick: () => navigate(`/simple/share?answer=${encodeURIComponent(slug)}${time ? `&time=${time}` : ""}`) }, can.mail && { label: t("morning.ask"), onPick: () => setMailing(true) }, can.share && can.rename && { label: t("dash.add_here"), off, onPick: () => (setNote(null), setPlacing(true)) }]), { label: t(data.front ? "dash.off_front" : "dash.front"), off, onPick: () => void toFront(!data.front) }, !shut && { label: t("report.print"), onPick: () => window.print() }, can.refresh && { label: t("answer.refresh"), off, onPick: refresh }, !shut && { label: t("answer.check"), off, onPick: () => void check().then((at) => setCheckedAt(at ?? null)) }, can.delete && !off && { label: t("answer.delete"), danger: true, onPick: () => setAsking(true) }]}
      />
      {asksAtTop &&
        can.ask &&
        !shut &&
        (inBar ? (
          <Sheet kind="ask" title={t("follow.title")} onClose={() => setAsksAtTop(false)}>
            {followUp}
          </Sheet>
        ) : (
          followUp
        ))}
      {reply && <Reply to={reply} change={can.ask ? () => again("new_question", { answer: slug, ask: { text: reply.asked } }) : undefined} ask={can.ask ? () => again("new_question", { answer: slug, look: true, ask: { text: reply.asked } }) : undefined} disabled={starting} />}
      {shut ? (
        <>
          <p className="sv-lead">{data.shut!.by ? t("answer.shut", { who: data.shut!.by }) : t("answer.shut_by_none")}</p>
          {stars}
        </>
      ) : (
      <article className="sv-panel">
        {data.unplaced && (
          <p className="sv-line">
            <Mark tone="warn" />
            <span>
              {t("answer.unplaced")}{" "}
              {can.ask && (
                <button type="button" className="sv-textlink sv-noprint" disabled={starting} onClick={() => again("place_accounts", { source: slug })}>
                  {t("answer.place")}
                </button>
              )}
            </span>
          </p>
        )}
        <ResultView
          title={answer.title}
          company={data.company}
          headline={dressed((revealed ?? data).headline)}
          explained={{ text: data.explanation, writing: text.writing, onWrite: can.explain && !running ? write : undefined, own: can.rename ? { open: wording, set: setWording, save: reword } : undefined }}
          caveat={answer.caveat}
          onCard={saidOnCard(from, slug, data.headline)}
          table={(revealed ?? data).table}
          fileTable={data.table}
          stars={<>
            {data.freshness.waits && !running && <p className="sv-small">{t("answer.waits")}{can.refresh && !off && <> <button type="button" className="sv-textlink" onClick={() => void refresh()}>{t("answer.refresh")}</button></>}</p>}
            {data.alike && (
              <p className="sv-small">
                {data.alike.text}{" "}
                {together && (
                  <button type="button" className="sv-textlink" onClick={() => (setFill({ text: together.ask }), inBar && setAsksAtTop(true))}>
                    {t("answer.together")}
                  </button>
                )}
              </p>
            )}
            {stars}
          </>}
          chart={data.chart}
          checks={data.checks}
          against={data.against}
          time={data.time}
          checksState={busy === "check" ? "running" : stale ? "stale" : null}
          dated={
            <>
              {!!data.samples?.length && <span>{samplesText(t, data.samples)}</span>}
              {data.freshness.last_built_at && (
                <span>
                  {t(data.freshness.last_sync_at ? "answer.built" : "answer.built_only", {
                    built: moment(locale, data.freshness.last_built_at),
                    synced: data.freshness.last_sync_at ? moment(locale, data.freshness.last_sync_at) : "",
                  })}
                </span>
              )}
              <span role="status">{busy === "check" ? t("answer.fetching") : checkedAt && t("answer.checked", { when: moment(locale, checkedAt) })}</span>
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
          addressOf={addressOf}
          figure={!time || over ? figure : null}
          onCurrency={reload}
        />
      </article>
      )}
      <div className="sv-noprint sv-moved">
        <Moved answers={[slug]} updates={updates} />
      </div>
      {can.ask && !shut && !asksAtTop && !inBar && followUp}
      {asking ? (
        <ActionBar note={note ?? undefined} left={
            <Deleting
              text={[t(uses?.tables.length ? "answer.delete_short" : "answer.delete_ask"), !!on.length && t("answer.delete_on", { names: listed(t, on) }), !!uses?.links && t("answer.delete_links", { links: uses.links, views: uses.views ?? 0 })].filter(Boolean).join(" ")}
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
      ) : mailing ? (
        <Morning
          slug={slug}
          close={(said) => {
            setMailing(false);
            setNote(said ?? null);
          }}
        />
      ) : (
        <ActionBar
          note={note ?? refused ?? (text.failed ? t("explain.failed") : undefined)}
          left={<span role="status">{running && t("answer.refreshing")}</span>}
        >
          {!shut && (placing || !can.share) && <AddToDashboard slug={slug} disabled={off} quiet={typing || can.share} say={setNote} chosen={placing ? () => setPlacing(false) : undefined} />}
        </ActionBar>
      )}
    </div>
  );
}
