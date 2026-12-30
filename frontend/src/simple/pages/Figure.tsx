import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { simple, StatusError } from "../api";
import { useCopy } from "../context";
import { dashboards } from "../dashboards";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import DataTable from "../parts/DataTable";
import Field from "../parts/Field";
import Heading from "../parts/Heading";
import LoadState from "../parts/LoadState";
import ResultChart from "../parts/ResultChart";
import { Figure as FigureLine } from "../parts/ResultView";
import { navigate } from "../route";
import { columnLabel, type StringId } from "../strings";
import type { ByHand, Locale, NumberChoice, NumberPreview, SplitName } from "../types";
import { pageKey } from "../seen";
import { useLoad } from "./useLoad";

const NOTHING: Pick<NumberPreview, "names" | "names_as"> = { names: [], names_as: [] };

/** Names shown before the rest are asked for: a page that is all checkboxes hides what they are for. */
const FIRST_NAMES = 12;

/** A number no saved answer has, such as one of a question that was left. */
const isLeft = (n: NumberChoice) => !n.used_in && !n.group;

/** The numbers in words, in the order of the words. Two with the same word are told apart by the answer they were last used in. */
export function worded(numbers: NumberChoice[], locale: Locale): NumberChoice[] {
  const named = numbers.map((n) => ({
    ...n,
    label: columnLabel(locale, n.metric, n.label ?? undefined),
    splits: n.splits.map((s) => ({ ...s, label: columnLabel(locale, s.name, s.label ?? undefined) })),
  }));
  const times = new Map<string, number>();
  for (const n of named) times.set(n.label, (times.get(n.label) ?? 0) + 1);
  return named
    .map((n) => ({ ...n, listed: times.get(n.label)! > 1 && n.used_in ? `${n.label} (${n.used_in})` : n.label }))
    // What no saved answer has stands last.
    .sort((a, b) => Number(isLeft(a)) - Number(isLeft(b)) || a.listed.localeCompare(b.listed, locale));
}

const options = (numbers: NumberChoice[]) =>
  numbers.map((n) => (
    <option key={n.metric} value={n.metric}>
      {n.listed}
    </option>
  ));

/** What the figure is called until someone gives it a name: "Omsetning per kunde, per måned". */
export function nameOf(number: NumberChoice, split: string, step: string, per: (step: string) => string): string {
  const by = number.splits.find((s) => s.name === split);
  return [number.label, by?.label && `per ${by.label.toLowerCase()}`].filter(Boolean).join(" ") + (step ? `, ${per(step).toLowerCase()}` : "");
}

/** A figure put together by hand from the numbers there are. No language model takes part. */
export default function Figure({ to }: { to: string | null }) {
  const { locale, t, why } = useCopy();
  const { data, failure, reload } = useLoad(() => simple.numbers(locale), [locale], () => pageKey("numbers", locale), { once: true });
  /** The amounts of the sources themselves, once somebody has asked for them. */
  const [fields, setFields] = useState<NumberChoice[] | null>(null);
  const [day, setDay] = useState("");
  const [metric, setMetric] = useState("");
  const [split, setSplit] = useState("");
  const [step, setStep] = useState("");
  /** The names that are left out; none when all of them are kept. */
  const [without, setWithout] = useState<SplitName[]>([]);
  const [allNames, setAllNames] = useState(false);
  const [title, setTitle] = useState<string | null>(null);
  const [preview, setPreview] = useState<NumberPreview | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [reading, setReading] = useState(false);
  const [saving, setSaving] = useState(false);
  const run = useRef(0);

  const known = useMemo(() => worded(data?.numbers ?? [], locale), [data, locale]);
  const left = known.filter(isLeft);
  const numbers = useMemo(() => [...known, ...(fields ?? []).map((n) => ({ ...n, label: n.label!, listed: n.label! }))], [known, fields]);
  const groups = [...new Set((fields ?? []).map((n) => n.group!))];
  const more = useCallback(async () => {
    try {
      setFields((await simple.fields(locale)).numbers);
    } catch (e) {
      setProblem(why(e));
      setFields([]);
    }
  }, [locale, why]);
  // Nothing has been asked for yet: the sources are all there is.
  const bare = !!data && !data.numbers.length;
  useEffect(() => {
    if (bare) void more();
  }, [bare, more]);
  const number = numbers.find((n) => n.metric === metric) ?? numbers[0];
  const { names, names_as: called } = preview ?? NOTHING;
  const choice: ByHand | null = useMemo(
    () =>
      // With no name chosen there is nothing to add up, and an empty list would mean all of them.
      number && !(split && names.length > 0 && without.length >= names.length)
        ? { metric: number.metric, split: split || null, step: step || null, day: day || null, only: split && without.length ? names.filter((n) => !without.includes(n)) : [] }
        : null,
    // The names come with the preview; reading them again must not start another one.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [number, split, step, day, without],
  );

  useEffect(() => {
    if (!choice) return;
    const mine = ++run.current;
    setReading(true);
    const wait = setTimeout(async () => {
      try {
        const got = await simple.previewNumber(choice, locale);
        if (mine !== run.current) return;
        setPreview(got);
        setProblem(null);
      } catch (e) {
        if (mine !== run.current) return;
        setProblem(e instanceof StatusError && e.status === 403 ? t("figure.hidden") : why(e));
      } finally {
        if (mine === run.current) setReading(false);
      }
    }, 200);
    return () => clearTimeout(wait);
  }, [choice, locale, t, why]);

  if (!data || (bare && !fields)) return <LoadState failure={failure} retry={reload} />;
  if (!number)
    return (
      <div className="sv-page">
        <Heading name={t("figure.title")} />
        <p className="sv-lead">{t("figure.none")}</p>
        <ActionBar>
          <ButtonLink href="/simple">
            {t("action.home")}
          </ButtonLink>
        </ActionBar>
      </div>
    );

  const choose = (next: string) => {
    setMetric(next);
    setSplit("");
    setStep("");
    setDay("");
    setWithout([]);
  };
  const name = title ?? nameOf(number, split, step, (s) => t(`step.${s}` as StringId));
  const back = to ? `/simple/d/${encodeURIComponent(to)}` : "/simple";
  const save = async () => {
    if (!choice || !name.trim()) return;
    setSaving(true);
    try {
      const { slug } = await simple.saveNumber({ ...choice, title: name.trim() }, locale);
      if (to) {
        await dashboards.add(to, { answer: slug }, locale);
        navigate(back);
      } else navigate(`/simple/a/${encodeURIComponent(slug)}`);
    } catch (e) {
      setProblem(why(e));
      setSaving(false);
    }
  };
  const shown = allNames ? names : names.slice(0, FIRST_NAMES);
  const kept = names.length - without.length;
  const empty = !!preview && !preview.table.rows.length;
  // The number stands above in large type.
  const single = !!preview?.headline && preview.table.rows.length === 1 && preview.table.columns.length === 1;

  return (
    <div className="sv-page sv-byhand">
      <Heading name={t("figure.title")} />
      <p className="sv-lead">{t("figure.lead")}</p>
      <div className="sv-field">
        <label htmlFor="sv-number">{t("figure.number")}</label>
        {number.used_in && <p className="sv-small">{t("figure.used_in", { title: number.used_in })}</p>}
        <select id="sv-number" value={number.metric} onChange={(e) => choose(e.target.value)}>
          {groups.length || (left.length > 0 && left.length < known.length) ? (
            <>
              {known.length > left.length && <optgroup label={t("figure.known")}>{options(known.filter((n) => !isLeft(n)))}</optgroup>}
              {left.length > 0 && <optgroup label={t("figure.left")}>{options(left)}</optgroup>}
              {groups.map((g) => (
                <optgroup key={g} label={g}>
                  {options(numbers.filter((n) => n.group === g))}
                </optgroup>
              ))}
            </>
          ) : (
            options(numbers)
          )}
        </select>
        {number.group && <p className="sv-small">{number.group}</p>}
        {fields ? (
          groups.length > 0 && !number.group && <p className="sv-small" role="status">{t("figure.more_text")}</p>
        ) : (
          <button type="button" className="sv-textlink sv-small" onClick={more}>
            {t("figure.more")}
          </button>
        )}
      </div>
      {number.splits.length > 0 && (
        <div className="sv-field">
          <label htmlFor="sv-split">{t("figure.split")}</label>
          <select
            id="sv-split"
            value={split}
            onChange={(e) => {
              setSplit(e.target.value);
              setWithout([]);
              setAllNames(false);
            }}
          >
            <option value="">{t("figure.split_none")}</option>
            {number.splits.map((s) => (
              <option key={s.name} value={s.name}>
                {s.label}
              </option>
            ))}
          </select>
        </div>
      )}
      {number.steps.length > 0 && (
        <div className="sv-field">
          <label htmlFor="sv-step">{t("figure.step")}</label>
          <select id="sv-step" value={step} onChange={(e) => setStep(e.target.value)}>
            <option value="">{t("figure.step_none")}</option>
            {number.steps.map((s) => (
              <option key={s} value={s}>
                {t(`step.${s}` as StringId)}
              </option>
            ))}
          </select>
        </div>
      )}
      {step && !!number.dates?.length && (
        <Field
          field={{ name: "day", label: t("figure.day"), type: "select", required: true, options: number.dates.map((d) => ({ id: d.name, label: d.label })) }}
          value={day || number.dates[0].name}
          onChange={setDay}
        />
      )}
      {split && names.length > 1 && (
        <fieldset className="sv-field sv-names">
          <legend>{t("figure.names", { kept, total: names.length })}</legend>
          <ul>
            {shown.map((n) => (
              <li key={n === null ? "\u0000" : String(n)}>
                <label className="sv-check">
                  <input
                    type="checkbox"
                    checked={!without.includes(n)}
                    onChange={(e) => setWithout(e.target.checked ? without.filter((x) => x !== n) : [...without, n])}
                  />
                  <span>{String(called[names.indexOf(n)] ?? t("value.none"))}</span>
                </label>
              </li>
            ))}
          </ul>
          <p className="sv-names-acts">
            {names.length > FIRST_NAMES && (
              <Button small aria-expanded={allNames} onClick={() => setAllNames(!allNames)}>
                {allNames ? t("figure.names_fewer") : t("figure.names_all", { count: names.length })}
              </Button>
            )}
            {kept > 1 && (
              <Button small kind="quiet" onClick={() => setWithout(names)}>
                {t("figure.names_none")}
              </Button>
            )}
            {without.length > 0 && (
              <Button small kind="quiet" onClick={() => setWithout([])}>
                {t("figure.names_reset")}
              </Button>
            )}
          </p>
        </fieldset>
      )}
      <div className="sv-field">
        <label htmlFor="sv-figure-name">{t("figure.name")}</label>
        <input id="sv-figure-name" type="text" value={name} maxLength={120} autoComplete="off" onChange={(e) => setTitle(e.target.value)} />
      </div>
      <section className="sv-preview" aria-busy={reading} aria-live="polite">
        <h2>{name}</h2>
        {problem && (
          <p className="sv-error" role="alert">
            {problem}
          </p>
        )}
        {preview && !problem && (
          <div className={reading ? "sv-preview-old" : undefined}>
            {preview.headline && <FigureLine headline={preview.headline} />}
            <ResultChart headline={preview.headline} table={preview.table} chart={null} title={name} />
            {empty ? <p className="sv-small">{t("figure.empty")}</p> : single ? null : <DataTable table={preview.table} label={name} />}
          </div>
        )}
      </section>
      <ActionBar>
        <ButtonLink href={back}>{t("action.cancel")}</ButtonLink>
        <Button kind="primary" disabled={saving || reading || !!problem || !choice || empty || !name.trim()} onClick={save}>
          {t(to ? "figure.save_to" : "figure.save")}
        </Button>
      </ActionBar>
    </div>
  );
}
