import { useEffect, useRef, useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { when, whole } from "../format";
import ActionBar from "../parts/ActionBar";
import Button from "../parts/Button";
import FrontDashboard, { useFront } from "../parts/FrontDashboard";
import Heading from "../parts/Heading";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import Mark from "../parts/Mark";
import { Figure } from "../parts/ResultView";
import { navigate } from "../route";
import { checksLine, headlineSentence } from "../summary";
import type { AnswerCard, Home as HomeData, Source } from "../types";
import { seedSession } from "../useWizard";
import { useLoad } from "./useLoad";

// A session still on its first question holds no work worth coming back to.
const FIRST_STATE: Record<string, string> = { new_source: "choose_source", new_question: "goal", new_dashboard: "pick" };

function Plate({ answer, checking }: { answer: AnswerCard; checking: boolean }) {
  const { locale, t } = useCopy();
  const { headline, preview } = answer;
  const line = checksLine(locale, answer.checks, answer.status, checking);
  return (
    <li>
      <Link className="sv-plate" href={`/simple/a/${encodeURIComponent(answer.slug)}`}>
        <h2>{answer.title}</h2>
        {headline && headline.value !== null ? (
          <>
            <Figure headline={headline} />
            <p className="sv-cap">{headlineSentence(locale, headline, preview?.columns ?? [])}</p>
          </>
        ) : (
          <p className="sv-cap">{t(preview ? "home.no_figure" : "home.unreadable")}</p>
        )}
        {preview && (
          <p className="sv-line">
            <Mark tone={line.tone} />
            <span>{line.text}</span>
          </p>
        )}
        {answer.updated_at && <p className="sv-small">{t("home.built", { when: when(locale, answer.updated_at) })}</p>}
      </Link>
    </li>
  );
}

function SourceLine({ source }: { source: Source }) {
  const { locale, t } = useCopy();
  const id = { ok: "home.source", never: "home.source_never", failed: "home.source_failed" } as const;
  return (
    <p>
      <b>{source.label}</b>{" "}
      {t(id[source.status], {
        tables: source.tables.length,
        rows: whole(locale, source.rows),
        when: when(locale, source.last_sync_at),
      })}
    </p>
  );
}

export default function Home() {
  const { locale, t } = useCopy();
  const { data, setData, failure, reload } = useLoad<HomeData>(() => simple.home(locale), [locale]);
  const { front, reload: reloadFront } = useFront();
  const [checking, setChecking] = useState<string[]>([]);
  const [starting, setStarting] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const checked = useRef(new Set<string>());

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

  const start = async (kind: "new_source" | "new_question" | "new_dashboard") => {
    if (starting) return;
    setStarting(true);
    setProblem(null);
    try {
      const unused = data.open_sessions.filter((s) => s.state === FIRST_STATE[s.kind]);
      await Promise.all(unused.map((s) => simple.cancelUnused(s.id).catch(() => null)));
      const payload = await simple.create(kind, locale);
      seedSession(payload);
      navigate(`/simple/new/${encodeURIComponent(payload.session.id)}`);
    } catch (e) {
      setProblem((e as Error).message);
      setStarting(false);
    }
  };
  const discard = async (id: string) => {
    await simple.cancel(id).catch(() => null);
    reload();
  };

  const open = data.open_sessions.filter((s) => s.state !== FIRST_STATE[s.kind]);
  const empty = !data.sources.length && !data.answers.length;
  const canAsk = data.can_ask && !empty;
  return (
    <div className="sv-page">
      <Heading name={data.workspace.name} hidden={!empty}>
        {empty ? t("home.empty") : undefined}
      </Heading>
      {open.length > 0 && (
        <ul className="sv-rows sv-open">
          {open.map((s) => (
            <li key={s.id}>
              <span>
                {t(
                  s.kind === "new_source" ? "home.open_new_source" : s.kind === "new_dashboard" ? "home.open_new_dashboard" : "home.open_new_question",
                )}
                <span className="sv-small"> {when(locale, s.updated_at)}</span>
              </span>
              <Button kind="quiet" small onClick={() => discard(s.id)}>
                {t("action.discard")}
              </Button>
              <Button small onClick={() => navigate(`/simple/new/${encodeURIComponent(s.id)}`)}>
                {t("action.resume")}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {!empty && !data.answers.length && (
        <div className="sv-plate">
          <h2>{t("home.no_answers")}</h2>
          <p className="sv-cap">{t("home.no_answers_text")}</p>
        </div>
      )}
      {front?.dashboard && <FrontDashboard dashboard={front.dashboard} answers={data.answers} checking={checking} reload={reloadFront} />}
      {data.answers.length > 0 && front && !front.dashboard && (
        <ul className="sv-plates">
          {data.answers.map((a) => (
            <Plate key={a.slug} answer={a} checking={checking.includes(a.slug)} />
          ))}
        </ul>
      )}
      {data.sources.length > 0 && (
        <div className="sv-sourceline">
          {data.sources.map((s) => (
            <SourceLine key={s.name} source={s} />
          ))}
          <Link className="sv-textlink" href="/simple/sources">
            {t("home.sources_link")}
          </Link>
        </div>
      )}
      <ActionBar note={problem ?? undefined}>
        {data.can_connect && (
          <Button kind={canAsk ? "secondary" : "primary"} disabled={starting} onClick={() => start("new_source")}>
            {t("action.connect")}
          </Button>
        )}
        {canAsk && front?.build && !front.dashboard && (
          <Button disabled={starting} onClick={() => start("new_dashboard")}>
            {t("dash.make")}
          </Button>
        )}
        {canAsk && (
          <Button kind="primary" disabled={starting} onClick={() => start("new_question")}>
            {t("action.ask")}
          </Button>
        )}
      </ActionBar>
    </div>
  );
}
