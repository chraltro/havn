import { useLayoutEffect, useRef, useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { sentence, span } from "../format";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import Field from "../parts/Field";
import Heading from "../parts/Heading";
import LoadState from "../parts/LoadState";
import { navigate } from "../route";
import type { ReportChoices } from "../types";
import { useLoad } from "./useLoad";

type Choice = ReportChoices["answers"][number];

/** The choices for a report: a new one's defaults, or what the existing one holds. */
async function load(id: string | null, locale: "nb" | "en"): Promise<ReportChoices> {
  const [choices, report] = await Promise.all([simple.reportChoices(locale), id ? simple.report(id, locale) : null]);
  if (!report) return choices;
  const used = report.sections.map((s) => {
    const known = choices.answers.find((a) => a.slug === s.slug);
    return { ...(known ?? { slug: s.slug, title: s.title, kind: "period" as const, split: false, failed: false }), selected: true };
  });
  const rest = choices.answers.filter((a) => !used.some((u) => u.slug === a.slug)).map((a) => ({ ...a, selected: false }));
  const offered = choices.periods.some((p) => p.id === report.period.id);
  return {
    title: report.title,
    company: report.company,
    period: report.period.id,
    periods: offered ? choices.periods : [report.period, ...choices.periods],
    answers: [...used, ...rest],
  };
}

function Order({ answers, onChange }: { answers: Choice[]; onChange: (a: Choice[]) => void }) {
  const { t } = useCopy();
  const list = useRef<HTMLUListElement>(null);
  const moved = useRef<{ slug: string; up: boolean } | null>(null);
  const [said, setSaid] = useState("");

  // Moving a row takes the keyboard off its button. It goes back, or to the other button at the end of the list.
  useLayoutEffect(() => {
    if (!moved.current) return;
    const row = list.current?.querySelector(`[data-slug=${JSON.stringify(moved.current.slug)}]`);
    const [up, down] = row?.querySelectorAll<HTMLButtonElement>("button") ?? [];
    const first = moved.current.up ? up : down;
    (first?.disabled ? (moved.current.up ? down : up) : first)?.focus();
    moved.current = null;
  }, [answers]);

  const move = (from: number, up: boolean) => {
    const to = up ? from - 1 : from + 1;
    const next = [...answers];
    [next[from], next[to]] = [next[to], next[from]];
    moved.current = { slug: answers[from].slug, up };
    setSaid(t("setup.moved", { title: answers[from].title, at: to + 1, total: next.length }));
    onChange(next);
  };
  return (
    <>
      <ul className="sv-rows sv-order" ref={list}>
        {answers.map((a, i) => (
          <li key={a.slug} data-slug={a.slug}>
            <label className="sv-option">
              <input
                type="checkbox"
                checked={a.selected}
                onChange={(e) => onChange(answers.map((x) => (x === a ? { ...x, selected: e.target.checked } : x)))}
              />
              <span className="sv-option-name">{a.title}</span>
              {a.kind === "as_of" && <span className="sv-option-text">{t("setup.as_of")}</span>}
              {a.failed && <span className="sv-option-text">{t("setup.failed")}</span>}
            </label>
            <Button small disabled={i === 0} aria-label={t("setup.up_named", { title: a.title })} onClick={() => move(i, true)}>
              {t("setup.up")}
            </Button>
            <Button small disabled={i === answers.length - 1} aria-label={t("setup.down_named", { title: a.title })} onClick={() => move(i, false)}>
              {t("setup.down")}
            </Button>
          </li>
        ))}
      </ul>
      <p className="sv-sr" role="status">
        {said}
      </p>
    </>
  );
}

const GROUPS = [
  { kind: "month", label: "setup.months" },
  { kind: "quarter", label: "setup.quarters" },
  { kind: "ytd", label: "setup.years" },
] as const;

function Form({ id, first }: { id: string | null; first: ReportChoices }) {
  const { locale, t } = useCopy();
  const [title, setTitle] = useState(first.title);
  const [company, setCompany] = useState(first.company);
  const [period, setPeriod] = useState(first.period);
  const [answers, setAnswers] = useState<Choice[]>(first.answers);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const save = async () => {
    const chosen = answers.filter((a) => a.selected).map((a) => a.slug);
    if (!chosen.length) return setNote(t("setup.pick_one"));
    setBusy(true);
    setNote(null);
    const data = { title, company, period, answers: chosen };
    try {
      const to = id ?? (await simple.createReport(data, locale)).id;
      if (id) await simple.changeReport(id, data, locale);
      navigate(`/simple/reports/${encodeURIComponent(to)}`, { replace: true });
      window.scrollTo?.(0, 0);
    } catch (e) {
      setNote((e as Error).message);
      setBusy(false);
    }
  };

  const name = t(id ? "setup.edit" : "setup.new");
  return (
    <div className="sv-page">
      <Heading name={name} />
      <div className="sv-field">
        <label htmlFor="sv-period">{t("setup.period")}</label>
        <p id="sv-period-help" className="sv-small">
          {t("setup.period_help")}
        </p>
        <select id="sv-period" aria-describedby="sv-period-help" value={period} disabled={busy} onChange={(e) => setPeriod(e.target.value)}>
          {GROUPS.map((g) => (
            <optgroup key={g.kind} label={t(g.label)}>
              {first.periods
                .filter((p) => p.kind === g.kind)
                .map((p) => (
                  <option key={p.id} value={p.id}>
                    {sentence(span(locale, p))}
                  </option>
                ))}
            </optgroup>
          ))}
        </select>
      </div>
      <Field field={{ name: "title", label: t("setup.name") }} value={title} maxLength={120} disabled={busy} onChange={setTitle} />
      <Field field={{ name: "company", label: t("setup.company") }} value={company} maxLength={120} disabled={busy} onChange={setCompany} />
      <section className="sv-section">
        <h2>{t("setup.answers")}</h2>
        <p>{t("setup.answers_help")}</p>
        <Order answers={answers} onChange={setAnswers} />
      </section>
      <ActionBar note={note ?? undefined}>
        <ButtonLink href={id ? `/simple/reports/${encodeURIComponent(id)}` : "/simple/reports"}>{t("action.cancel")}</ButtonLink>
        <Button kind="primary" disabled={busy} onClick={save}>
          {t(id ? "setup.save" : "setup.create")}
        </Button>
      </ActionBar>
    </div>
  );
}

export default function ReportSetup({ id }: { id: string | null }) {
  const { locale, t } = useCopy();
  const { data, failure, reload } = useLoad<ReportChoices>(() => load(id, locale), [id, locale]);
  if (!data) return <LoadState failure={failure} retry={reload} />;
  if (!data.answers.length)
    return (
      <div className="sv-page">
        <Heading name={t("setup.new")} />
        <p className="sv-lead">{t("reports.need_answer")}</p>
        <ActionBar>
          <ButtonLink kind="primary" href="/simple">
            {t("action.home")}
          </ButtonLink>
        </ActionBar>
      </div>
    );
  return <Form id={id} first={data} />;
}
