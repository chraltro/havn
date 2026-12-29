import { useEffect, useRef, useState } from "react";
import Waiting from "../../Waiting";
import { simple } from "../api";
import { useCopy } from "../context";
import { span, when } from "../format";
import AnswerTile from "../parts/AnswerTile";
import AskBox from "../parts/AskBox";
import Button, { ButtonLink } from "../parts/Button";
import FirstNumber from "../parts/FirstNumber";
import FrontDashboard, { useFront } from "../parts/FrontDashboard";
import Heading from "../parts/Heading";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import Mark from "../parts/Mark";
import PageFoot from "../parts/PageFoot";
import SourcesLine from "../parts/SourcesLine";
import { readHome } from "../home";
import { navigate } from "../route";
import type { Home as HomeData } from "../types";
import { homeKey } from "../seen";
import { useLoad } from "./useLoad";
import { isUnused, useStart } from "./useStart";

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

export default function Home() {
  const { locale, t } = useCopy();
  const { data, setData, failure, reload } = useLoad<HomeData>(() => readHome(locale), [locale], () => homeKey(locale));
  const { front, reload: reloadFront } = useFront();
  const [allOpen, setAllOpen] = useState(false);
  const [checking, setChecking] = useState<string[]>([]);
  const { start, starting, problem } = useStart(data);
  const checked = useRef(new Set<string>());

  const pending = !!data?.pending;
  useEffect(() => {
    if (!pending) return;
    let gone = false;
    simple.home(locale).then(
      (got) => !gone && setData(got),
      // The page stands without them; the next visit asks again.
      () => !gone && setData((now) => now && { ...now, pending: false }),
    );
    return () => {
      gone = true;
    };
  }, [pending, locale, setData]);

  // An answer built since its last check shows a number nothing vouches for yet.
  useEffect(() => {
    if (!front) return;
    // The dashboard sees to the answers that are on it.
    const tiles = front.dashboard?.tiles ?? [];
    const due = (data?.answers ?? [])
      .filter((a) => a.status === "stale" && !checked.current.has(a.slug) && !tiles.some((x) => x.answer === a.slug))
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
  }, [data, front, locale, setData]);

  if (!data) return <LoadState failure={failure} retry={reload} />;

  const discard = async (id: string) => {
    await simple.cancel(id).catch(() => null);
    reload();
  };

  const open = data.open_sessions.filter((s) => !isUnused(s)).sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at));
  const empty = !data.sources.length && !data.answers.length && !data.has_data;
  const canAsk = data.can_ask && !empty;
  const mayAdd = data.can_connect || data.can_upload;
  const alert = problem && (
    <p className="sv-line sv-error" role="alert">
      <Mark tone="fail" />
      <span>{problem}</span>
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
        <Heading name={t(mayAdd ? "home.first" : "home.empty")} tab="havn" />
        <p className="sv-lead">{t(data.can_connect ? "home.first_text" : mayAdd ? "home.first_text_file" : "home.empty_text")}</p>
        {mayAdd && (
          <Button kind="primary" disabled={starting} onClick={() => start("new_source")}>
            {t("action.connect")}
          </Button>
        )}
        {alert}
        {asked}
        <PageFoot />
      </div>
    );
  return (
    <div className="sv-page sv-wide sv-home">
      {canAsk ? (
        <AskBox
          ready={data.ready ?? []}
          busy={starting}
          lead={data.answers.length ? undefined : t("home.no_answers_text")}
          onAsk={(ask) => start("new_question", { ask })}
        >
          {data.by_hand && (
            <Link className="sv-textlink" href="/simple/figure">
              {t("figure.make")}
            </Link>
          )}
        </AskBox>
      ) : (
        <Heading name={t("home.title")} hidden={!!data.answers.length} tab="havn">
          {data.answers.length ? undefined : t("home.no_answers_reader")}
        </Heading>
      )}
      {alert}
      {data.given_password && (
        <p className="sv-line sv-given">
          {t("home.given_password")}{" "}
          <Link className="sv-textlink" href="/simple/settings">
            {t("home.choose_password")}
          </Link>
        </p>
      )}
      {data.first_number && front && !front.dashboard && <FirstNumber number={data.first_number} mayChange={canAsk} onFollowed={reload} />}
      {asked}
      {!!data.review?.length && (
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
      )}
      {open.length > 0 && (
        <ul className="sv-rows sv-open">
          {open.slice(0, allOpen ? undefined : 1).map((s, i) => (
            <li key={s.id}>
              <span>
                {t(OPEN[s.kind as keyof typeof OPEN] ?? OPEN.new_question)}
                {s.about ? `: ${s.about}` : s.private ? ` ${t("home.open_private")}` : ""}
                <span className="sv-small"> {when(locale, s.updated_at)}</span>
                {" "}
                <button type="button" className="sv-textlink sv-small" onClick={() => discard(s.id)}>
                  {t("action.discard")}
                </button>
              </span>
              {i === 0 && open.length > 1 && (
                <Button kind="quiet" small aria-expanded={allOpen} onClick={() => setAllOpen(!allOpen)}>
                  {allOpen ? t("home.open_fewer") : t("home.open_more", { count: open.length - 1 })}
                </Button>
              )}
              <Button small onClick={() => navigate(`/simple/new/${encodeURIComponent(s.id)}`)}>
                {t("action.resume")}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {front?.dashboard && <FrontDashboard dashboard={front.dashboard} answers={data.answers} pending={pending} checking={checking} reload={reloadFront} />}
      {!front && <Waiting label={t("state.loading")} lines={6} />}
      {data.answers.length > 0 && front && !front.dashboard && (
        <ul className="sv-cards">
          {data.answers.map((a) => (
            <AnswerTile key={a.slug} answer={a} pending={pending} checking={checking.includes(a.slug)} />
          ))}
        </ul>
      )}
      <PageFoot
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
                <button key="dashboard" type="button" className="sv-textlink" disabled={starting} onClick={() => start("new_dashboard")}>
                  {t("dash.make")}
                </button>
              ),
              canAsk && !data.by_hand && (
                <Link key="figure" className="sv-textlink" href="/simple/figure">
                  {t("figure.make")}
                </Link>
              ),
            ],
          },
          {
            label: "foot.out",
            links: [
              data.sources.length > 0 && (
                <Link key="exports" className="sv-textlink" href="/simple/exports">
                  {t("exports.title")}
                </Link>
              ),
              <Link key="connect" className="sv-textlink" href="/simple/connect">
                {t(data.bi ? "connect.link" : "connect.link_excel")}
              </Link>,
            ],
          },
        ]}
      >
        {data.sources.length > 0 && <SourcesLine sources={data.sources} />}
      </PageFoot>
    </div>
  );
}
