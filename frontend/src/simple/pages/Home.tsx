import { useEffect, useRef, useState } from "react";
import { brought } from "../brought";
import { dashboardPath } from "../../navigation";
import Waiting from "../../Waiting";
import { simple } from "../api";
import { useCopy, useEngineerLink } from "../context";
import { span, when } from "../format";
import ActionBar from "../parts/ActionBar";
import AskBox, { ReadyOnPhone, Waits } from "../parts/AskBox";
import Button, { ButtonLink } from "../parts/Button";
import Disclosure from "../parts/Disclosure";
import FirstNumber from "../parts/FirstNumber";
import FrontCards from "../parts/FrontCards";
import FrontDashboard, { useFront, type Done } from "../parts/FrontDashboard";
import Heading from "../parts/Heading";
import Late from "../parts/Late";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import { aboutOf } from "../../judge/cells";
import Mark from "../parts/Mark";
import Moved from "../parts/Moved";
import PageFoot from "../parts/PageFoot";
import Recent from "../parts/Recent";
import SourcesLine, { SourcesAmiss } from "../parts/SourcesLine";
import Working from "../parts/Working";
import { dashboards, type Tile } from "../dashboards";
import { readHome } from "../home";
import { isWaiting, takeBack as takeItBack } from "../later";
import { wasCancelled } from "../mine";
import { navigate } from "../route";
import type { AnswerCard, Home as HomeData } from "../types";
import { answerKey, homeKey, seen } from "../seen";
import { useYesterday } from "../useYesterday";
import { useBoards } from "../boards/context";
import JudgeField from "../boards/JudgeField";
import Outline from "../boards/Outline";
import Dashboard from "./Dashboard";
import { useAsking } from "./useAsking";
import { useLoad } from "./useLoad";
import { isUnused } from "./useStart";

const OPEN = {
  new_source: "home.open_new_source",
  new_question: "home.open_new_question",
  new_dashboard: "home.open_new_dashboard",
  new_report: "home.open_new_report",
  new_export: "home.open_new_export",
  remove_source: "home.open_remove_source",
  source_tables: "home.open_source_tables",
  load_source: "home.open_load_source",
} as const;

const NONE: Tile[] = [];

/** Answers that are listed for somebody who cannot ask. */
const NEWEST = 6;
/** Ready questions under the one number there is. */
const READY = 4;
/** Answers that are held against what the reader saw last. */
const MOVED = 8;
/** Answers that are read before anybody opens them, after the page itself is done. */
const AHEAD = 4;
const AHEAD_MS = 1500;
/** How long what was done to the front page is said, with a way to take it back. */
const SAID_MS = 9000;
const ANSWERED = ["proposal", "result", "swap", "findings"];
const WORKING = ["planning", "building", "telling"];
type Deleted = { deleted: string; title: string; whole: boolean };

/** The answers the reader has put on their front page, in the order they came there. */
const onFront = (data: HomeData | null | undefined) => (data?.answers ?? []).filter((a) => a.front).sort((a, b) => a.front!.localeCompare(b.front!));

/** The front page's answers after its dashboard: numbers on the light ground, lists on the page's own, or the first on the dark one where there is no dashboard. */
const toneAt = (answers: AnswerCard[], first: boolean) => (i: number) => (first && !i ? "hb-first hb-deep" : answers[i].headline ? "hb-pale" : "hb-white");

export default function Home() {
  const boards = useBoards();
  const { locale, t, why } = useCopy();
  const { data, setData, failure, reload } = useLoad<HomeData>(() => readHome(locale), [locale], () => homeKey(locale));
  const { front, awaited, reload: reloadFront, choose } = useFront(!!boards);
  const [tiles, setTiles] = useState<Tile[] | null>(null);
  const engineer = useEngineerLink();
  const [allOpen, setAllOpen] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  /** The answer that was deleted just now, which can be had back. */
  const [gone, setGone] = useState(() => {
    const was = window.history.state as Deleted | null;
    // What only it used goes after a while, and then there is nothing to have back.
    return was?.deleted && (!was.whole || isWaiting(`rest ${was.deleted}`)) ? was : null;
  });
  useEffect(() => {
    if (!gone?.whole) return;
    const timer = setInterval(() => !isWaiting(`rest ${gone.deleted}`) && setGone(null), 1000);
    return () => clearInterval(timer);
  }, [gone]);
  const [followed, setFollowed] = useState(false);
  const [checking, setChecking] = useState<string[]>([]);
  const own = useAsking(data, !boards);
  const { start, starting, problem, waiting, takeBack, ask, recent, ready, empty, canAsk } = boards ? { ...own, ...boards.asking } : own;
  const tell = boards?.tell;
  useEffect(() => {
    if (data) tell?.(data);
  }, [data, tell]);
  const checked = useRef(new Set<string>());
  const [editing, setEditing] = useState(false);
  const [done, setDone] = useState<Done | null>(null);
  useEffect(() => {
    if (!done || editing) return;
    const timer = setTimeout(() => setDone(null), SAID_MS);
    return () => clearTimeout(timer);
  }, [done, editing]);

  const pending = !!data?.pending;
  // With only a dashboard on the page nothing here is missing them, and the server is busy with that.
  const unhurried = !!boards?.front && !tiles && !onFront(data).length;
  useEffect(() => {
    if (!pending || unhurried) return;
    let gone = false;
    simple.home(locale).then(
      (got) => !gone && setData(got),
      // The page stands without them; the next visit asks again.
      () => !gone && setData((now) => now && { ...now, pending: false }),
    );
    return () => {
      gone = true;
    };
  }, [pending, unhurried, locale, setData]);

  useYesterday(
    data?.late,
    () => setData((now) => now && { ...now, late: now.late && { ...now.late, loading: true } }),
    () => {
      reload();
      reloadFront();
    },
  );

  // The tiles of the dashboard that is here, which is known to have none where there is no dashboard.
  const drawn = boards ? (boards.front ? tiles : boards.front === null ? NONE : null) : front && (front.dashboard?.tiles ?? NONE);
  // An answer built since its last check shows a number nothing vouches for yet.
  useEffect(() => {
    if (!drawn) return;
    // The dashboard sees to the answers that are on it.
    const due = onFront(data)
      .filter((a) => a.status === "stale" && !checked.current.has(a.slug) && !drawn.some((x) => x.answer === a.slug))
      .map((a) => a.slug);
    if (!due.length) return;
    due.forEach((slug) => checked.current.add(slug));
    setChecking((now) => [...now, ...due]);
    (async () => {
      for (const slug of due) {
        const got = await simple.check(slug, locale).catch(() => null);
        setChecking((now) => now.filter((s) => s !== slug));
        if (!got) continue;
        const status = got.checks.some((c) => c.status === "fail") ? "failed" : "ok";
        setData((now) => now && { ...now, answers: now.answers.map((a) => (a.slug === slug ? { ...a, checks: got.checks, status } : a)) });
      }
    })();
  }, [data, drawn, locale, setData]);

  // The answers on this page open at once, also where there is no signal.
  const ahead = onFront(data).slice(0, AHEAD).map((a) => a.slug).join("\n");
  useEffect(() => {
    if (!ahead || pending) return;
    let gone = false;
    const later = setTimeout(async () => {
      for (const slug of ahead.split("\n")) {
        if (gone || seen.has(answerKey(slug, locale))) continue;
        const turn = seen.turn();
        const got = await simple.getAnswer(slug, locale).catch(() => null);
        if (!got) return;
        if (seen.turn() === turn) seen.put(answerKey(slug, locale), got);
      }
    }, AHEAD_MS);
    return () => {
      gone = true;
      clearTimeout(later);
    };
  }, [ahead, pending, locale]);

  if (!data) return <LoadState failure={failure} retry={reload} />;

  const discard = async (id: string) => {
    await simple.cancel(id).catch(() => null);
    reload();
  };
  const putBack = async (slug: string) => {
    takeItBack(`rest ${slug}`);
    try {
      await simple.putBack(slug);
      navigate(`/simple/a/${encodeURIComponent(slug)}`);
    } catch (e) {
      setNote(why(e));
      setGone(null);
      reload();
    }
  };

  const begun = data.open_sessions.filter((s) => !isUnused(s) && !wasCancelled(s.id)).sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at));
  // An answer that has been read is not work left undone. It is among what was asked before.
  const answeredOnes = begun.filter((s) => s.kind === "new_question" && ANSWERED.includes(s.state));
  const working = begun.filter((s) => s.kind === "new_question" && WORKING.includes(s.state));
  // A load that runs is told once: by the line about the day when it brings that, and else by one of its own.
  const loads = begun.filter((s) => s.kind === "load_source" && s.state === "loading");
  const open = begun.filter((s) => !answeredOnes.includes(s) && !working.includes(s) && !loads.includes(s));
  const board = front?.dashboard;
  // One that is a tile on the dashboard there is not shown twice.
  const chosen = onFront(data).filter((a) => !drawn?.some((x) => x.answer === a.slug));
  const moving = [...new Set([...(drawn ?? []).flatMap((x) => x.answer ?? []), ...chosen.map((a) => a.slug)])];
  // With nothing on it the front page is no wider than the question.
  const bare = !!drawn && !(boards ? boards.front : board) && !chosen.length;
  const mayAdd = data.can_connect || data.can_upload;
  const all = onFront(data).map((a) => a.slug);
  /** Shows the answers in this order, with those left out taken off, and keeps it. */
  const arrange = async (slugs: string[], said: string, undo: string[] | null, call: () => Promise<unknown>) => {
    const at = (a: AnswerCard) => (slugs.includes(a.slug) ? String(slugs.indexOf(a.slug)).padStart(4, "0") : null);
    setData((now) => now && { ...now, answers: now.answers.map((a) => (all.includes(a.slug) || slugs.includes(a.slug) ? { ...a, front: at(a) } : a)) });
    setDone({ said });
    try {
      await call();
      setDone({
        said,
        undo: undo
          ? () =>
              arrange(undo, t("dash.undone"), null, async () => {
                await Promise.all(undo.filter((s) => !slugs.includes(s)).map((s) => simple.onFront(s, true)));
                await simple.orderFront(undo);
              })
          : undefined,
      });
    } catch (e) {
      setDone({ said: t("dash.not_saved", { why: why(e) }) });
      reload();
    }
  };
  const reorder = (slug: string, order: string[]) => {
    // Those that are tiles on the dashboard keep their places among the others.
    const next = [...order];
    const slugs = all.map((s) => (order.includes(s) ? next.shift()! : s));
    return arrange(slugs, t("hold.moved", { title: chosen.find((a) => a.slug === slug)?.title ?? "" }), all, () => simple.orderFront(slugs));
  };
  const takeOff = (a: AnswerCard) =>
    arrange(all.filter((s) => s !== a.slug), t("tile.removed", { title: a.title }), all, () => simple.onFront(a.slug, false));
  const putBoard = async (id: string, on: boolean) => {
    try {
      await dashboards.onFront(id, on);
      setDone({ said: t(on ? "answer.on_front" : "answer.off_front"), undo: on ? undefined : () => putBoard(id, true) });
    } catch (e) {
      setDone({ said: why(e) });
    }
    choose();
  };
  const alert = (problem || note) && (
    <p className="sv-line sv-error" role="alert">
      <Mark tone="fail" />
      <span>{problem || note}</span>
    </p>
  );
  const answered = async (id: string) => {
    await simple.takeAwayAsked(id).catch(() => null);
    reload();
  };
  const asked = !!data.asked?.length && (
    <ul className="sv-rows sv-open">
      {data.asked.map((a) => (
        <li key={a.id}>
          <span>
            {t(a.share ? "asked.share" : "asked.row", { name: a.name, what: a.what })}
            <span className="sv-small"> {when(locale, a.at)}</span>
          </span>
          <Button kind="quiet" small aria-label={t("asked.done_named", { what: a.what })} onClick={() => answered(a.id)}>
            {t("asked.done")}
          </Button>
          {a.share ? (
            <ButtonLink small href={`/simple/share?${a.share.kind}=${encodeURIComponent(a.share.about)}`}>
              {t("action.share")}
            </ButtonLink>
          ) : (
            <Button small disabled={starting} onClick={() => start("new_source")}>
              {t("action.connect")}
            </Button>
          )}
        </li>
      ))}
    </ul>
  );
  if (empty)
    return (
      <div className="sv-page sv-first">
        {data.company && <p className="sv-first-of">{data.company}</p>}
        <Heading name={t(mayAdd ? "home.first" : "home.empty")} tab="havn" />
        <p className="sv-lead">{t(data.can_connect ? "home.first_text" : mayAdd ? "home.first_text_file" : "home.empty_text")}</p>
        {mayAdd && (
          <Button kind="primary" disabled={starting} onClick={() => start("new_source")}>
            {t("action.connect")}
          </Button>
        )}
        {alert}
        {asked}
        {!boards && <PageFoot />}
      </div>
    );
  const question = (
    <AskBox
      ready={ready}
      busy={starting}
      first={data.recent && !recent.length ? data.claude : undefined}
      waiting={waiting}
      onTakeBack={takeBack}
      lead={data.answers.length || data.first_number ? undefined : t("home.no_answers_text")}
      onAsk={(known) => ask({ ask: known })}
      asked={recent.length > 0}
    >
      {data.by_hand && (
        <Link className="sv-textlink" href="/simple/figure">
          {t("figure.make")}
        </Link>
      )}
    </AskBox>
  );
  const says = (
    <>
      {alert}
      {gone && (
        <p className="sv-line" role="status">
          <span>
            {t("answer.gone", { title: gone.title })}{" "}
            <button type="button" className="sv-textlink" onClick={() => putBack(gone.deleted)}>
              {t("tile.undo")}
            </button>
          </span>
        </p>
      )}
      <Working running={data.late?.loading ? working : [...working, ...loads]} reload={reload} />
      {data.given_password && (
        <p className="sv-line sv-given">
          {t("home.given_password")}{" "}
          <Link className="sv-textlink" href="/simple/settings">
            {t("home.choose_password")}
          </Link>
        </p>
      )}
      {data.late && <Late of={data.late} busy={starting} onLoad={data.can_load ? () => start("load_source") : undefined} />}
      {data.first_number && (boards ? boards.front === null : front && !board) && (
        <FirstNumber
          number={data.first_number}
          mayChange={canAsk}
          mail={data.can_mail}
          onFollowed={() => {
            setFollowed(true);
            reload();
          }}
        />
      )}
      {followed && !data.first_number && (
        <p className="sv-line" role="status">
          <Mark tone="pass" />
          <span>{t("first.followed")}</span>
        </p>
      )}
      {asked}
    </>
  );
  const review = !!data.review?.length && (
    <ul className="sv-rows sv-open">
      {data.review.map((r) => (
        <li key={r.id}>
          <span>
            {r.title}, {span(locale, r.period)}
            <span className="sv-small sv-below">{t(r.refresh_failed ? "reports.review_failed" : "reports.review")}</span>
          </span>
          <ButtonLink small href={`/simple/reports/${encodeURIComponent(r.id)}`}>
            {t("reports.open")}
          </ButtonLink>
        </li>
      ))}
    </ul>
  );
  const bar = (editing || done) && (
    <ActionBar left={<span role="status">{done?.said}</span>}>
      {done?.undo && (
        <Button key="undo" onClick={() => done.undo!()}>
          {t("tile.undo")}
        </Button>
      )}
      {editing && (
        <Button key="done" kind="primary" onClick={() => (setEditing(false), setDone(null))}>
          {t("dash.done")}
        </Button>
      )}
    </ActionBar>
  );
  const nothing = (
    <>
      {bare && !data.first_number && data.answers.length > 0 && <p className="sv-small sv-empty-front">{t("home.none_front")}</p>}
      {/* Whoever only reads has nothing to ask here, and would else see nothing of what the others have made. */}
      {!data.can_ask && bare && data.answers.length > 0 && (
        <section className="sv-section">
          <h2>{t("home.newest")}</h2>
          <ul className="sv-rows sv-recent">
            {data.answers.slice(0, NEWEST).map((a) => (
              <li key={a.slug}>
                <Link className="sv-textlink" href={`/simple/a/${encodeURIComponent(a.slug)}`}>
                  {a.title}
                </Link>
                {a.updated_at && <span className="sv-small">{t("answers.loaded", { when: when(locale, a.updated_at) })}</span>}
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
  const left = open.length > 0 && (
    <ul className="sv-rows sv-open">
      {open.slice(0, allOpen ? undefined : 1).map((s) => (
        <li key={s.id}>
          <span>
            {t(OPEN[s.kind as keyof typeof OPEN] ?? OPEN.new_question)}
            {s.about ? `: ${s.about}` : s.private ? ` ${t("home.open_private")}` : ""}
            <span className="sv-small sv-below">{when(locale, s.updated_at)}</span>
          </span>
          <Button kind="quiet" small onClick={() => discard(s.id)}>
            {t("action.discard")}
          </Button>
          <Button small onClick={() => navigate(`/simple/new/${encodeURIComponent(s.id)}`)}>
            {t("action.resume")}
          </Button>
        </li>
      ))}
      {open.length > 1 && (
        <li>
          <button type="button" className="sv-textlink sv-small" aria-expanded={allOpen} onClick={() => setAllOpen(!allOpen)}>
            {allOpen ? t("home.open_fewer") : t("home.open_more", { count: open.length - 1 })}
          </button>
        </li>
      )}
    </ul>
  );
  if (boards) {
    const cards = chosen.length > 0 && drawn && (
      <FrontCards answers={chosen} pending={pending} checking={checking} editing={editing} edit={() => setEditing(true)} order={reorder} remove={takeOff} tone={toneAt(chosen, !drawn.length)} />
    );
    const after = (
      <>
        {cards}
        {!!data.judge?.length && <JudgeField lists={data.judge} />}
      </>
    );
    return (
      <div className="sv-page sv-home hb-page">
        {!boards.front && <Heading name={t("nav.home")} tab="havn" hidden />}
        <div className="hb-pad hb-says">
          {bare && canAsk && !data.first_number ? question : waiting && <Waits onTakeBack={takeBack} />}
          {says}
          {review}
        </div>
        {boards.front ? (
          <Dashboard key={boards.front} id={boards.front} onTiles={setTiles}>
            {after}
          </Dashboard>
        ) : drawn ? (
          after
        ) : (
          <Outline />
        )}
        {bar}
        <div className="hb-pad hb-last">
          {nothing}
          {left}
          {/* The number comes first, and the field to ask in is in the bar. What can be asked is said here. */}
          {bare && canAsk && !!data.first_number && ready.length > 0 && (
            <section className="hb-ready">
              <h2>{t("ask.or_this")}</h2>
              <ul className="sv-ask-ready">
                {ready.slice(0, READY).map((r) => (
                  <li key={r.id}>
                    <button type="button" className="sv-textlink" disabled={starting || !!waiting} onClick={() => ask({ ask: r.ask ? { text: r.ask } : { ready: r.id } })}>
                      {r.text}
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          <SourcesAmiss sources={data.sources} />
          {data.sources.length > 0 && <SourcesLine sources={data.sources} />}
        </div>
      </div>
    );
  }
  return (
    <div className={`sv-page sv-home${bare ? "" : " sv-wide"}`}>
      {!canAsk && front && <Heading name={t("nav.home")} hidden />}
      {canAsk ? (
        question
      ) : (
        <Heading name={t("home.title")} hidden={!!data.answers.length} tab="havn">
          {data.answers.length ? undefined : t("home.no_answers_reader")}
        </Heading>
      )}
      {says}
      {!!data.judge?.length && (
        <ul className="sv-rows sv-open">
          {data.judge.map((j) => (
            <li key={j.model}>
              <span>
                {t("judge.front", { open: j.open })}
                {j.about && <span className="sv-small sv-below">{aboutOf(locale, j.about)}</span>}
              </span>
              <ButtonLink small href={`/simple/judge/${encodeURIComponent(j.model)}`}>
                {t("judge.open_list")}
              </ButtonLink>
            </li>
          ))}
        </ul>
      )}
      {review}
      {front && (board || chosen.length > 0) && (
        <div className="sv-front-edit sv-noprint">
          {editing ? (
            <>
              <p className="sv-small">{t("home.edit_how")}</p>
              {board?.can.change && (
                <button type="button" className="sv-textlink" onClick={() => navigate(`/simple/d/${encodeURIComponent(board.id)}`, { top: true, state: { edit: true } })}>
                  {t("home.edit_board", { title: board.title })}
                </button>
              )}
              {board && (
                <button type="button" className="sv-textlink" onClick={() => putBoard(board.id, false)}>
                  {t("home.board_off", { title: board.title })}
                </button>
              )}
            </>
          ) : (
            <Button kind="quiet" small onClick={() => setEditing(true)}>
              {t("home.edit")}
            </Button>
          )}
        </div>
      )}
      {front?.dashboard && <FrontDashboard dashboard={front.dashboard} reload={reloadFront} editing={editing} edit={() => setEditing(true)} tell={setDone} />}
      {front && !pending && moving.length > 0 && (
        <div className="sv-noprint sv-moved">
          <Moved brief answers={moving.slice(0, MOVED)} />
        </div>
      )}
      {!front && (awaited || chosen.length > 0) && <Waiting label={t("state.loading")} lines={6} />}
      {chosen.length > 0 && front && (
        <FrontCards answers={chosen} pending={pending} checking={checking} editing={editing} edit={() => setEditing(true)} order={reorder} remove={takeOff} />
      )}
      {bar}
      {nothing}
      {left}
      <SourcesAmiss sources={data.sources} />
      <div className="sv-folds sv-home-folds">
        {canAsk && recent.length > 0 && (
          <Disclosure label={t("recent.title")}>
            <Recent asked={recent} discard={discard} putBack={putBack} />
            <ReadyOnPhone ready={ready} busy={starting || !!waiting} onAsk={(known) => ask({ ask: known })} />
          </Disclosure>
        )}
        <PageFoot
          folded={!!board || data.answers.length > 0}
          setup={
            engineer &&
            board?.can.change && (
              <Link className="sv-textlink" href={dashboardPath(board.id, { edit: true })}>
                {t("foot.edit", { title: board.title })}
              </Link>
            )
          }
          groups={[
            {
              label: "foot.make",
              links: [
                mayAdd && (
                  <button key="source" type="button" className="sv-textlink" disabled={starting} onClick={() => start("new_source")}>
                    {t("action.connect")}
                  </button>
                ),
                canAsk && front?.build && (
                  <button key="dashboard" type="button" className="sv-textlink" disabled={starting} onClick={() => start("new_dashboard", { at_once: true })}>
                    {t("dash.make")}
                  </button>
                ),
                canAsk && (
                  <Link key="figure" className="sv-textlink" href="/simple/figure">
                    {t("figure.make")}
                  </Link>
                ),
              ],
            },
            {
              label: "foot.check",
              links: [
                data.sources.length > 0 && (
                  <Link key="matching" className="sv-textlink" href="/simple/matching">
                    {t("match.title")}
                  </Link>
                ),
                data.sources.length > 0 && (
                  <Link key="cash" className="sv-textlink" href="/simple/cash">
                    {t("cash.title")}
                  </Link>
                ),
              ],
            },
            {
              label: "foot.out",
              links: [
                // At the top of every page once there is one.
                canAsk && data.made?.dashboards === false && (
                  <Link key="dashboards" className="sv-textlink" href="/simple/d">
                    {t("nav.dashboards")}
                  </Link>
                ),
                canAsk && data.made?.reports === false && (
                  <Link key="reports" className="sv-textlink" href="/simple/reports">
                    {t("nav.reports")}
                  </Link>
                ),
                data.sources.length > 0 && (
                  <Link key="exports" className="sv-textlink" href="/simple/exports">
                    {t("exports.title")}
                  </Link>
                ),
                brought().pages?.connect && (
                  <Link key="connect" className="sv-textlink" href="/simple/connect">
                    {t(data.bi ? "connect.link" : "connect.link_excel")}
                  </Link>
                ),
              ],
            },
          ]}
        >
          {data.sources.length > 0 && <SourcesLine sources={data.sources} />}
        </PageFoot>
      </div>
    </div>
  );
}
