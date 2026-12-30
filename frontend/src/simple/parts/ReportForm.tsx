import { useId, useLayoutEffect, useRef, useState, type MouseEvent } from "react";
import { useCopy } from "../context";
import { sentence, span } from "../format";
import type { ReportChoices, ReportLook } from "../types";
import Button from "./Button";
import Disclosure from "./Disclosure";
import Field from "./Field";
import Mark from "./Mark";

type Choice = ReportChoices["answers"][number];

const GROUPS = [
  { kind: "month", label: "setup.months" },
  { kind: "quarter", label: "setup.quarters" },
  { kind: "ytd", label: "setup.years" },
] as const;

/** The mouse has not been moved to another button when it is this near, in pixels. */
const STILL = 6;

function Order({ answers, disabled, onChange }: { answers: Choice[]; disabled?: boolean; onChange: (a: Choice[]) => void }) {
  const { t } = useCopy();
  const list = useRef<HTMLUListElement>(null);
  const moved = useRef<{ slug: string; up: boolean } | null>(null);
  const [said, setSaid] = useState("");
  // What is unticked keeps its place while the page is open, so that a wrong press can be taken back where it was made.
  const [placed, setPlaced] = useState(() => new Set(answers.filter((a) => a.selected).map((a) => a.slug)));
  const last = useRef<{ slug: string; up: boolean; x: number; y: number } | null>(null);
  const stands = answers.filter((a) => a.selected || placed.has(a.slug));
  const rest = answers.filter((a) => !stands.includes(a));

  // Moving a row takes the keyboard off its button. It goes back, or to the other button at the end of the list.
  useLayoutEffect(() => {
    if (!moved.current) return;
    const row = list.current?.querySelector(`[data-slug=${JSON.stringify(moved.current.slug)}]`);
    const [up, down] = row?.querySelectorAll<HTMLButtonElement>("button") ?? [];
    const first = moved.current.up ? up : down;
    (first?.disabled ? (moved.current.up ? down : up) : first)?.focus();
    moved.current = null;
  }, [answers]);

  // Only what is in the report has a place in it, so a row moves past the ones that are not.
  const inReport = answers.flatMap((a, i) => (a.selected ? [i] : []));
  const move = (from: number, up: boolean) => {
    const at = inReport.indexOf(from) + (up ? -1 : 1);
    const to = inReport[at];
    const next = [...answers];
    [next[from], next[to]] = [next[to], next[from]];
    moved.current = { slug: answers[from].slug, up };
    setSaid(t("setup.moved", { title: answers[from].title, at: at + 1, total: inReport.length }));
    onChange(next);
  };
  /** A second press with the mouse where it was moves the same row on, and not the one that slid in under it. */
  const press = (e: MouseEvent, at: number, up: boolean) => {
    const was = last.current;
    const still = e.detail > 0 && was && was.up === up && Math.abs(was.x - e.clientX) < STILL && Math.abs(was.y - e.clientY) < STILL;
    const from = still ? answers.findIndex((a) => a.slug === was.slug) : at;
    if (from === inReport[up ? 0 : inReport.length - 1]) return;
    last.current = { slug: answers[from].slug, up, x: e.clientX, y: e.clientY };
    move(from, up);
  };
  /** Last of those in the report, under the ones it is read after. */
  const add = (a: Choice) => {
    const end = answers.reduce((at, x, i) => (stands.includes(x) ? i + 1 : at), 0);
    const without = answers.filter((x) => x !== a);
    const to = Math.min(end, without.length);
    setPlaced(new Set([...placed, a.slug]));
    setSaid(t("setup.moved", { title: a.title, at: inReport.length + 1, total: inReport.length + 1 }));
    onChange([...without.slice(0, to), { ...a, selected: true }, ...without.slice(to)]);
  };
  const row = (a: Choice, inIt: boolean) => {
    const i = answers.indexOf(a);
    return (
      <li key={a.slug} data-slug={a.slug}>
        <label className="sv-option">
          <input
            type="checkbox"
            checked={a.selected}
            disabled={disabled}
            onChange={(e) => (inIt ? onChange(answers.map((x) => (x === a ? { ...x, selected: e.target.checked } : x))) : add(a))}
          />
          <span className="sv-option-name">{a.title}</span>
          {a.kind === "as_of" && a.stands !== "own" && a.stands !== "period" && <span className="sv-option-text">{t(a.stands === "end" ? "setup.at_period_end" : "setup.as_of")}</span>}
          {a.kind === "tile" && <span className="sv-option-text">{t("setup.tile")}</span>}
          {a.how && <span className="sv-option-text">{t("setup.made", { how: a.how })}</span>}
          {a.failed && <span className="sv-option-text">{t("setup.failed")}</span>}
        </label>
        {a.selected && inReport.length > 1 && (
          <>
            <Button small disabled={disabled || i === inReport[0]} aria-label={t("setup.up_named", { title: a.title })} onClick={(e) => press(e, i, true)}>
              {t("setup.up")}
            </Button>
            <Button
              small
              disabled={disabled || i === inReport[inReport.length - 1]}
              aria-label={t("setup.down_named", { title: a.title })}
              onClick={(e) => press(e, i, false)}
            >
              {t("setup.down")}
            </Button>
          </>
        )}
      </li>
    );
  };
  return (
    <>
      {stands.length > 0 ? (
        <ul className="sv-rows sv-order" ref={list}>
          {stands.map((a) => row(a, true))}
        </ul>
      ) : (
        <p className="sv-small">{t("setup.none_in")}</p>
      )}
      <h3>{t("setup.add")}</h3>
      {rest.length > 0 ? <ul className="sv-rows sv-order">{rest.map((a) => row(a, false))}</ul> : <p className="sv-small">{t(answers.length ? "setup.all_in" : "setup.none_saved")}</p>}
      <p className="sv-sr" role="status">
        {said}
      </p>
    </>
  );
}

/** What a report is made with: the title, what the user chose, in order, and nothing else. */
export const chosen = (r: ReportChoices) => ({
  title: r.title,
  company: r.company,
  period: r.period,
  answers: r.answers.filter((a) => a.selected).map((a) => a.slug),
});

/** What was changed of how the report looks, and the names a dashboard had for what is on it; nothing when it is the usual. */
export function looksOf(r: ReportChoices, first: ReportChoices): ReportLook | null {
  const named = r.answers.filter((a) => a.selected && a.named);
  const looks: ReportLook = {
    ...((r.author ?? "") !== (first.author ?? "") ? { author: r.author ?? "" } : {}),
    ...(r.appendix && r.appendix !== first.appendix ? { appendix: r.appendix } : {}),
    ...(!!r.ore !== !!first.ore ? { ore: !!r.ore } : {}),
    ...(named.length ? { sections: Object.fromEntries(named.map((a) => [a.slug, { title: a.title.slice(0, 120) }])) } : {}),
  };
  return Object.keys(looks).length ? looks : null;
}

interface Props {
  value: ReportChoices;
  onChange: (value: ReportChoices) => void;
  disabled?: boolean;
  /** Said by the period when it is not one the user asked for. */
  periodNote?: string | null;
}

/** The choices of a report: its period, title, company, and the answers in it. */
export default function ReportForm({ value, onChange, disabled, periodNote }: Props) {
  const { locale, t } = useCopy();
  const id = useId();
  const at_end = value.appendix ?? { figures: true, checks: false };
  const set = (part: Partial<ReportChoices>) => onChange({ ...value, ...part });
  return (
    <>
      <div className="sv-field">
        <label htmlFor={`${id}-period`}>{t("setup.period")}</label>
        <p id={`${id}-help`} className="sv-small">
          {t("setup.period_help")}
        </p>
        <select
          id={`${id}-period`}
          aria-describedby={periodNote ? `${id}-help ${id}-note` : `${id}-help`}
          value={value.period}
          disabled={disabled}
          onChange={(e) => set({ period: e.target.value })}
        >
          {GROUPS.map((g) => (
            <optgroup key={g.kind} label={t(g.label)}>
              {value.periods
                .filter((p) => p.kind === g.kind)
                .map((p) => (
                  <option key={p.id} value={p.id}>
                    {sentence(span(locale, p))}
                  </option>
                ))}
            </optgroup>
          ))}
        </select>
        {periodNote && (
          <p id={`${id}-note`} className="sv-line sv-note sv-below-field">
            <Mark tone="warn" />
            <span>{periodNote}</span>
          </p>
        )}
      </div>
      <Field field={{ name: "title", label: t("setup.name") }} value={value.title} maxLength={120} disabled={disabled} onChange={(title) => set({ title })} />
      <Field
        field={{ name: "company", label: t("setup.company") }}
        value={value.company}
        maxLength={120}
        disabled={disabled}
        onChange={(company) => set({ company })}
      />
      <section className="sv-section">
        <h2>{t("setup.answers")}</h2>
        <p>{t("setup.answers_help")}</p>
        <Order answers={value.answers} disabled={disabled} onChange={(answers) => set({ answers })} />
      </section>
      {/* The report a language model suggested has none of this yet: it is there when the draft is. */}
      {value.author !== undefined && (
        <Disclosure label={t("tune.title")} openLabel={t("tune.close")}>
          <Field
            field={{ name: "author", label: t("setup.author"), help: t("setup.author_help") }}
            value={value.author ?? ""}
            maxLength={120}
            disabled={disabled}
            onChange={(author) => set({ author })}
          />
          <fieldset className="sv-tune-shown">
            <legend>{t("setup.at_end")}</legend>
            {(["figures", "checks"] as const).map((k) => (
              <label key={k} className="sv-option">
                <input
                  type="checkbox"
                  checked={at_end[k]}
                  disabled={disabled}
                  onChange={(e) => set({ appendix: { ...at_end, [k]: e.target.checked } })}
                />
                <span className="sv-option-name">{t(`setup.at_end_${k}`)}</span>
              </label>
            ))}
          </fieldset>
          <label className="sv-option">
            <input type="checkbox" checked={!!value.ore} disabled={disabled} onChange={(e) => set({ ore: e.target.checked })} />
            <span className="sv-option-name">{t("setup.ore")}</span>
          </label>
        </Disclosure>
      )}
    </>
  );
}
