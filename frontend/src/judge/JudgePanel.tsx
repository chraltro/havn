import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { cell, dateText, decimals, isNumeric, moment, withUnit } from "../simple/format";
import { problem } from "../simple/problems";
import { columnLabel, tr, type StringId } from "../simple/strings";
import type { Locale } from "../simple/types";
import { LocaleContext } from "../simple/context";
import { useWriting } from "../simple/parts/Explanation";
import Waiting from "../Waiting";
import { judgements, type JudgeList, type JudgeRow, type JudgeRows } from "./api";
import { headOf, isDay, wordsOf } from "./cells";
import JudgeForm, { type Said } from "./JudgeForm";
import "./judge.css";

type Say = (id: StringId, values?: Record<string, string | number>) => string;
const AT_ONCE = 50;

/** What is said about a row now, or was said before it changed. */
function Judged({ row, data, locale }: { row: JudgeRow; data: JudgeRows; locale: Locale }) {
  const { judgement, was } = row;
  const rule = row.open ? null : row.rule;
  const { answer, reason, by, at } = rule ? { answer: "fine", ...rule, at: rule.since } : judgement!;
  const about = data.judged_on.length === 1 && data.columns.find((c) => c.name.toLowerCase() === data.judged_on[0].toLowerCase());
  const said = !row.open
    ? tr(locale, answer === "fine" ? "judge.fine" : "judge.wrong")
    : was !== null && about
      ? tr(locale, answer === "fine" ? "judge.was_fine" : "judge.was_wrong", { column: columnLabel(locale, about.name, about.label).toLowerCase(), was: withUnit(locale, cell(locale, was, about), about.unit) })
      : tr(locale, "judge.was_before");
  return (
    <div className="hv-judge-said">
      <strong>{said}</strong>
      {reason && <span>{reason}</span>}
      <small>{[rule && tr(locale, "judge.rule"), [by, at && (rule ? dateText : moment)(locale, at)].filter(Boolean).join(", ")].filter(Boolean).join(". ")}</small>
    </div>
  );
}

/** Asking the language model to look into the rows it has not seen. What it finds comes with the rows. */
function Look({ model, locale, asks, seen, done }: { model: string; locale: Locale; asks: NonNullable<JudgeRows["asks"]>; seen: boolean; done: () => Promise<void> }) {
  const { start, writing, failed, problem: why } = useWriting(model, done, "look_through");
  const who = asks.who ?? tr(locale, "explain.model");
  if (writing) return <p className="hv-judge-soft" role="status">{sentence(tr(locale, "judge.looking", { who }))}</p>;
  return (
    <>
      {asks.rows > 0 && <button type="button" className="hv-looks-btn" onClick={() => start()}>{tr(locale, seen ? "judge.look_new" : "judge.look", { who, rows: asks.rows })}</button>}
      {failed && <p role="alert" className="hv-judge-error">{why ?? tr(locale, "judge.look_failed")}</p>}
    </>
  );
}

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** The lists there are, and the one that is open. */
function useLists(asked: string | null | undefined, locale: Locale) {
  const [lists, setLists] = useState<JudgeList[]>();
  const [model, setModel] = useState<string | null>(asked ?? null);
  const [data, setData] = useState<JudgeRows>();
  const [error, setError] = useState<string>();
  useEffect(() => {
    if (asked) setModel(asked);
  }, [asked]);
  useEffect(() => {
    judgements.lists().then(
      (found) => {
        setLists(found);
        setModel((now) => now ?? (found.find((l) => l.open) ?? found[0])?.model ?? null);
      },
      (e) => setError(problem(locale, e)),
    );
  }, [locale]);
  useEffect(() => {
    if (!model) return;
    let here = true;
    setData(undefined);
    setError(undefined);
    judgements.rows(model).then(
      (got) => here && setData(got),
      (e) => here && setError(problem(locale, e)),
    );
    return () => {
      here = false;
    };
  }, [model, locale]);
  return { lists, model, setModel, data, setData, error, setError };
}

interface Props {
  locale: Locale;
  /** The list to open, or the first with something in it. */
  model?: string | null;
  /** Something was said, so what is counted elsewhere is out of date. */
  onChanged?: () => void;
}

/** Going through the rows a model lists for somebody to look at (engine/judgements.py). */
export default function JudgePanel({ locale, model: asked, onChanged }: Props) {
  const t: Say = useCallback((id, values) => tr(locale, id, values), [locale]);
  const { lists, model, setModel, data, setData, error, setError } = useLists(asked, locale);
  const [open, setOpen] = useState(true);
  const [chosen, setChosen] = useState<string[]>([]);
  const [form, setForm] = useState<{ flags: string[]; answer: "fine" | "wrong" } | null>(null);
  const [shown, setShown] = useState(AT_ONCE);
  const [busy, setBusy] = useState(false);
  const tabs = useRef<HTMLDivElement>(null);
  useEffect(() => {
    setChosen([]);
    setForm(null);
    setShown(AT_ONCE);
  }, [model, open]);

  const change = async (doing: Promise<JudgeRows>) => {
    setBusy(true);
    setError(undefined);
    try {
      setData(await doing);
      setForm(null);
      setChosen([]);
      onChanged?.();
      // The button that was pressed is gone with its row.
      tabs.current?.querySelector<HTMLElement>("[aria-selected='true']")?.focus({ preventScroll: true });
    } catch (e) {
      setError(problem(locale, e));
    } finally {
      setBusy(false);
    }
  };
  const save = (said: Said) =>
    change(
      said.same || said.month_of
        ? judgements.likeIt(model!, { flag: form!.flags[0], same: said.same ?? [], month_of: said.month_of ?? null, reason: said.reason })
        : judgements.judge(model!, form!.flags, form!.answer, said.reason),
    );

  const rows = useMemo(() => {
    const day = data?.columns.findIndex((c) => isDay(c.type)) ?? -1;
    const newest = (a: JudgeRow, b: JudgeRow) => String(b.cells[day] ?? "").localeCompare(String(a.cells[day] ?? ""));
    // Those that look fine come after those somebody has to look at.
    const fine = (r: JudgeRow) => Number(r.open && r.advice?.answer === "fine");
    return [...(data?.rows ?? [])].sort((a, b) => fine(a) - fine(b) || (day < 0 ? 0 : newest(a, b)));
  }, [data]);

  if (!lists && !data && !error) return <Waiting label={t("judge.title")} lines={6} />;
  if (lists && !lists.length && !data) return error ? <p role="alert">{error}</p> : <p>{t("judge.none")}</p>;
  const now = rows.filter((r) => r.open === open);
  const waits = rows.filter((r) => r.open);
  const fine = waits.filter((r) => r.advice?.answer === "fine");
  const advised = waits.find((r) => r.advice)?.advice;
  const who = advised?.by ?? tr(locale, "explain.model");
  const columns = data?.columns.map((c, i) => ({ ...c, i, places: isNumeric(c.type) ? decimals(data.rows.map((r) => r.cells[i]), c, true) : undefined })).filter((c) => c.name.toLowerCase() !== data.key.toLowerCase() || data.columns.length === 1) ?? [];
  const mayChoose = !!data?.can_judge && open;
  const suggested = (flags: string[]) => {
    const advice = form?.answer === "fine" && flags.length === 1 && rows.find((r) => r.flag === flags[0])?.advice;
    return advice && advice.answer === "fine" ? advice.reason : undefined;
  };
  const afterLoads = (on: boolean) => {
    const before = data!;
    // It is ticked at once, and as it was if that could not be kept.
    setData({ ...before, asks: { ...before.asks!, after_loads: on } });
    judgements.afterLoads(model!, on).catch((e) => {
      setData((now) => now && { ...now, asks: before.asks });
      setError(problem(locale, e));
    });
  };
  const looked = async () => {
    setData(await judgements.rows(model!));
    onChanged?.();
  };
  const asking = (flags: string[]) => form && form.flags.join("\n") === flags.join("\n") && (
    <JudgeForm key={flags.join("\n")} locale={locale} answer={form.answer} busy={busy} columns={columns} waits={waits}
      row={flags.length === 1 ? rows.find((r) => r.flag === flags[0]) : undefined} suggested={suggested(flags)} onSave={save} onCancel={() => setForm(null)} />
  );
  const actions = (flags: string[]) => (
    <span className="hv-judge-acts">
      <button type="button" className="hv-looks-btn" disabled={busy} onClick={() => setForm({ flags, answer: "fine" })}>{t("judge.fine")}</button>
      <button type="button" className="hv-looks-btn" disabled={busy} onClick={() => setForm({ flags, answer: "wrong" })}>{t("judge.wrong")}</button>
    </span>
  );
  const nameOf = (row: JudgeRow) => columns.map((c) => wordsOf(locale, row.cells[c.i], c)).filter(Boolean).join(", ");
  const undo = (row: JudgeRow) => {
    if (!row.rule) return <button type="button" className="hv-looks-btn" disabled={busy} onClick={() => change(judgements.judge(model!, [row.flag], "open"))}>{t("judge.again")}</button>;
    if (!row.rule.when) return null;
    const same = rows.filter((r) => r.rule?.when === row.rule!.when).length;
    return <button type="button" className="hv-looks-btn" disabled={busy} onClick={() => change(judgements.stop(model!, row.rule!.when!))}>{same > 1 ? t("judge.rule_off", { count: same }) : t("judge.again")}</button>;
  };

  return (
    <div className="hv-judge">
      {(lists?.length ?? 0) > 1 && (
        <div className="hv-judge-lists" role="group" aria-label={t("judge.title")}>
          {lists!.map((l) => (
            <button key={l.model} type="button" className="hv-looks-btn" aria-pressed={l.model === model} onClick={() => setModel(l.model)}>{l.about || l.model}</button>
          ))}
        </div>
      )}
      {data && (lists?.length ?? 0) <= 1 && data.about && <p className="hv-judge-soft">{data.about}</p>}
      {error && <p role="alert" className="hv-judge-error">{error}</p>}
      {!data && !error && <Waiting label={t("judge.title")} lines={6} />}
      {data && (
        <>
          <div className="hv-judge-tabs" role="tablist" aria-label={t("judge.title")} ref={tabs}>
            {[true, false].map((which) => (
              <button key={String(which)} type="button" role="tab" aria-selected={open === which} onClick={() => setOpen(which)}>
                {t(which ? "judge.waiting" : "judge.judged", { count: which ? waits.length : rows.length - waits.length })}
              </button>
            ))}
          </div>
          {mayChoose && (advised || data.asks) && (
            <div className="hv-judge-look">
              {fine.length > 1 && (
                <p>
                  <span>{t("judge.fine_to", { count: fine.length, who })}</span>
                  <button type="button" className="hv-looks-btn" disabled={busy} onClick={() => change(judgements.judge(model!, fine.slice(0, 500).map((r) => r.flag), "advised"))}>{t("judge.agree", { count: Math.min(500, fine.length) })}</button>
                </p>
              )}
              {data.asks && (
                <LocaleContext.Provider value={locale}>
                  <Look key={model} model={model!} locale={locale} asks={data.asks} seen={!!advised} done={looked} />
                </LocaleContext.Provider>
              )}
              {data.asks && (
                <label className="hv-judge-check">
                  <input type="checkbox" checked={data.asks.after_loads} onChange={(e) => afterLoads(e.target.checked)} />
                  {t("judge.after_loads", { who: data.asks.who ?? t("explain.model") })}
                </label>
              )}
              {advised && <p className="hv-judge-soft">{sentence(t("judge.can_be_wrong", { who }))}</p>}
            </div>
          )}
          {chosen.length > 1 && (
            <div className="hv-judge-bar">
              <span>{t("judge.chosen", { count: chosen.length })}</span>
              {asking(chosen) || actions(chosen)}
            </div>
          )}
          {!now.length && <p>{t(!rows.length ? "judge.none" : open ? "judge.all_done" : "judge.none_judged")}</p>}
          {now.length > 0 && (
            <table className="hv-judge-rows">
              <thead>
                <tr>
                  {mayChoose && (
                    <th>
                      <input type="checkbox" aria-label={t("judge.choose_all")} checked={chosen.length === now.length}
                        onChange={(e) => setChosen(e.target.checked ? now.slice(0, 500).map((r) => r.flag) : [])} />
                    </th>
                  )}
                  {columns.map((c) => <th key={c.name} data-number={isNumeric(c.type) || undefined}>{headOf(locale, c)}</th>)}
                  <th />
                </tr>
              </thead>
              {now.slice(0, shown).map((row) => (
                <tbody key={row.flag}>
                  <tr>
                    {mayChoose && (
                      <td className="hv-judge-pick">
                        <input type="checkbox" aria-label={t("judge.choose", { row: nameOf(row) })} checked={chosen.includes(row.flag)}
                          onChange={(e) => setChosen(e.target.checked ? [...chosen, row.flag] : chosen.filter((f) => f !== row.flag))} />
                      </td>
                    )}
                    {columns.map((c) => (
                      <td key={c.name} data-label={headOf(locale, c)} data-day={isDay(c.type) || undefined} data-number={isNumeric(c.type) || undefined}>
                        {wordsOf(locale, row.cells[c.i], c, c.places)}
                      </td>
                    ))}
                    <td className="hv-judge-do">{data.can_judge && (open ? !asking([row.flag]) && actions([row.flag]) : undo(row))}</td>
                  </tr>
                  {row.open && row.advice && (
                    <tr className="hv-judge-more">
                      {mayChoose && <td />}
                      <td colSpan={columns.length + 1}>
                        <div className="hv-judge-said">
                          <strong>{t(row.advice.answer === "fine" ? "judge.looks_fine" : "judge.check")}</strong>
                          <span>{row.advice.text}</span>
                        </div>
                      </td>
                    </tr>
                  )}
                  {(row.judgement || row.rule) && (
                    <tr className="hv-judge-more">
                      {mayChoose && <td />}
                      <td colSpan={columns.length + 1}><Judged row={row} data={data} locale={locale} /></td>
                    </tr>
                  )}
                  {asking([row.flag]) && (
                    <tr className="hv-judge-more">
                      {mayChoose && <td />}
                      <td colSpan={columns.length + 1}>{asking([row.flag])}</td>
                    </tr>
                  )}
                </tbody>
              ))}
            </table>
          )}
          {now.length > shown && (
            <button type="button" className="hv-looks-btn" onClick={() => setShown(shown + AT_ONCE)}>{t("judge.more", { count: Math.min(AT_ONCE, now.length - shown) })}</button>
          )}
          {data.truncated && <p className="hv-judge-soft">{t("judge.first", { count: data.rows.length })}</p>}
        </>
      )}
    </div>
  );
}
