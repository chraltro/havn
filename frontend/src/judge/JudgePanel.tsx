import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type ReactNode, type SetStateAction } from "react";
import { cell, dateText, decimals, isNumeric, moment, withUnit } from "../simple/format";
import { problem } from "../simple/problems";
import { columnLabel, tr, type StringId } from "../simple/strings";
import type { Locale } from "../simple/types";
import { LocaleContext } from "../simple/context";
import { useWriting } from "../simple/parts/Explanation";
import { peekEarly, seen, takeEarly } from "../simple/seen";
import Waiting from "../Waiting";
import { LISTS, rowsKey, judgements, type JudgeList, type JudgeRow, type JudgeRows } from "./api";
import { aboutOf, headOf, isDay, wordsOf } from "./cells";
import JudgeForm, { type Said } from "./JudgeForm";
import { monthIn, numbersOf, whysOf, type Finding } from "./why";
import "./judge.css";

type Say = (id: StringId, values?: Record<string, string | number>) => string;
const AT_ONCE = 50;

/** What is said about a row now, or was said before it changed. */
function Judged({ row, data, locale, right }: { row: JudgeRow; data: JudgeRows; locale: Locale; right?: boolean }) {
  const { judgement, was } = row;
  const rule = row.open ? null : row.rule;
  const { answer, reason, by, at } = rule ? { answer: "fine", ...rule, at: rule.since } : judgement!;
  const about = data.judged_on.length === 1 && data.columns.find((c) => c.name.toLowerCase() === data.judged_on[0].toLowerCase());
  const said = right
    ? tr(locale, "judge.right")
    : row.still
    ? tr(locale, "judge.still")
    : !row.open
    ? tr(locale, answer === "fine" ? "judge.fine" : "judge.wrong")
    : was !== null && about
      ? tr(locale, answer === "fine" ? "judge.was_fine" : "judge.was_wrong", { column: columnLabel(locale, about.name, about.label).toLowerCase(), was: withUnit(locale, cell(locale, was, about), about.unit) })
      : tr(locale, "judge.was_before");
  return (
    <div className="hv-judge-said">
      <strong>{said}</strong>
      {reason && <span>{reason}</span>}
      <small>{right ? data.looked_at && tr(locale, "judge.checked_at", { when: moment(locale, data.looked_at) }) : [rule && tr(locale, "judge.rule"), [by, at && (rule ? dateText : moment)(locale, at)].filter(Boolean).join(", ")].filter(Boolean).join(". ")}</small>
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

/** Loading the source again, to see whether what was to be put right is. */
function LoadAndCheck({ locale, source, cases, done }: { locale: Locale; source: JudgeRows["source"]; cases: JudgeRow[][]; done: () => Promise<JudgeRows> }) {
  const [said, setSaid] = useState<string>();
  const looked = useCallback(async () => {
    const now = new Map((await done()).rows.map((r) => [r.flag, r]));
    const count = { right: 0, still: 0, changed: 0 };
    for (const one of cases) {
      const there = one.flatMap((r) => now.get(r.flag) ?? []);
      count[!there.length ? "right" : there.some((r) => r.open) ? "changed" : "still"] += 1;
    }
    setSaid((["right", "still", "changed"] as const).filter((k) => count[k]).map((k) => tr(locale, `judge.now_${k}`, { count: count[k] })).join(" "));
  }, [done, cases, locale]);
  const { start, writing, failed, problem: why } = useWriting(source?.name ?? "", looked, "load_source");
  return (
    <div className="hv-judge-look">
      <p className="hv-judge-soft">{source ? tr(locale, "judge.fix_there", { source: source.label }) : tr(locale, "judge.fix_at_source")}</p>
      {writing ? <p role="status">{tr(locale, "judge.loading", { source: source!.label })}</p> : said ? <p role="status">{said}</p>
        : source && <button type="button" className="hv-looks-btn" onClick={() => start()}>{tr(locale, "judge.load")}</button>}
      {failed && <p role="alert" className="hv-judge-error">{why ?? tr(locale, "judge.load_failed")}</p>}
    </div>
  );
}

/** Said to be wrong, and not put right yet. */
const isToFix = (r: JudgeRow) => !r.open && !r.rule && r.judgement?.answer === "wrong";

type Tab = "waiting" | "to_fix" | "judged";
/** So many different things are named of one case. */
const NAMED = 3;

/** ``rows`` with those that belong together as one, oldest first in each. */
function casesOf(rows: JudgeRow[], at: number, day: number): JudgeRow[][] {
  if (at < 0) return rows.map((r) => [r]);
  const found = new Map<string, JudgeRow[]>();
  for (const r of rows) {
    const key = JSON.stringify(r.cells[at] == null ? [r.flag] : [null, r.cells[at]]);
    found.set(key, [...(found.get(key) ?? []), r]);
  }
  return [...found.values()].map((all) => (day < 0 ? all : [...all].sort((a, b) => String(a.cells[day] ?? "").localeCompare(String(b.cells[day] ?? "")))));
}

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

const known = <T,>(key: string): T | undefined => peekEarly<T>(key) ?? seen.get<T>(key);

/** The lists there are, and the one that is open. */
function useLists(asked: string | null | undefined, locale: Locale) {
  // What was read while the way here was being pressed, or the last time it was open, is there at once.
  const [lists, setLists] = useState(() => known<JudgeList[]>(LISTS));
  const [model, setModel] = useState<string | null>(asked ?? null);
  const [data, show] = useState(() => (asked ? known<JudgeRows>(rowsKey(asked)) : undefined));
  const setData = useCallback((next: SetStateAction<JudgeRows | undefined>) => {
    show((now) => {
      const got = typeof next === "function" ? next(now) : next;
      if (got) seen.put(rowsKey(got.model), got);
      return got;
    });
  }, []);
  const [error, setError] = useState<string>();
  useEffect(() => {
    if (asked) setModel(asked);
  }, [asked]);
  useEffect(() => {
    (takeEarly<JudgeList[]>(LISTS) ?? judgements.lists()).then(
      (found) => {
        seen.put(LISTS, found);
        setLists(found);
        setModel((now) => now ?? (found.find((l) => l.open) ?? found[0])?.model ?? null);
      },
      (e) => setError(problem(locale, e)),
    );
  }, [locale]);
  useEffect(() => {
    if (!model) return;
    let here = true;
    setData(known(rowsKey(model)));
    setError(undefined);
    (takeEarly<JudgeRows>(rowsKey(model)) ?? judgements.rows(model)).then(
      (got) => here && setData(got),
      (e) => here && setError(problem(locale, e)),
    );
    return () => {
      here = false;
    };
  }, [model, locale, setData]);
  return { lists, model, setModel, data, setData, error, setError };
}

interface Props {
  locale: Locale;
  /** The list to open, or the first with something in it. */
  model?: string | null;
  /** Open the voucher with this number, of what was found. Without it the numbers are only text. */
  onVoucher?: (number: string | null, of: Finding) => void;
  /** Something was said, so what is counted elsewhere is out of date. */
  onChanged?: () => void;
}

/** Going through the rows a model lists for somebody to look at (engine/judgements.py). */
export default function JudgePanel({ locale, model: asked, onVoucher, onChanged }: Props) {
  const t: Say = useCallback((id, values) => tr(locale, id, values), [locale]);
  const { lists, model, setModel, data, setData, error, setError } = useLists(asked, locale);
  const [tab, setTab] = useState<Tab>("waiting");
  const [whole, setWhole] = useState<string[]>([]);
  const [chosen, setChosen] = useState<string[]>([]);
  const [form, setForm] = useState<{ flags: string[]; answer: "fine" | "wrong" } | null>(null);
  const [shown, setShown] = useState(AT_ONCE);
  const [busy, setBusy] = useState(false);
  const tabs = useRef<HTMLDivElement>(null);
  useEffect(() => {
    setChosen([]);
    setForm(null);
    setShown(AT_ONCE);
  }, [model, tab]);
  useEffect(() => {
    setTab("waiting");
    setWhole([]);
  }, [model]);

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

  // One that is put right is shown as it was then.
  const right = useMemo(() => new Set(data?.put_right?.map((r) => r.flag)), [data]);
  const rows = useMemo(() => {
    const day = data?.columns.findIndex((c) => isDay(c.type)) ?? -1;
    const newest = (a: JudgeRow, b: JudgeRow) => String(b.cells[day] ?? "").localeCompare(String(a.cells[day] ?? ""));
    // Those that look fine come after those somebody has to look at.
    const fine = (r: JudgeRow) => Number(r.open && r.advice?.answer === "fine");
    const gone = (data?.put_right ?? []).map((r): JudgeRow => ({ ...r, open: false, was: null, rule: null }));
    return [...(data?.rows ?? []), ...gone].sort((a, b) => fine(a) - fine(b) || (day < 0 ? 0 : newest(a, b)));
  }, [data]);

  if (!lists && !data && !error) return <Waiting label={t("judge.title")} lines={6} />;
  if (lists && !lists.length && !data) return error ? <p role="alert">{error}</p> : <p>{t("judge.none")}</p>;
  const where = (name: string) => data?.columns.findIndex((c) => c.name.toLowerCase() === name) ?? -1;
  const [caseAt, amountAt, dayAt] = [where("case_id"), where("case_amount"), data?.columns.findIndex((c) => isDay(c.type)) ?? -1];
  const waits = rows.filter((r) => r.open);
  const toFix = rows.filter((r) => isToFix(r) && !right.has(r.flag));
  const judged = rows.filter((r) => !r.open && !toFix.includes(r));
  const cases = { waiting: casesOf(waits, caseAt, dayAt), to_fix: casesOf(toFix, caseAt, dayAt), judged: judged.map((r) => [r]) };
  // What was in a tab that is empty now is somewhere else.
  const on: Tab = tab === "to_fix" && !toFix.length && !data?.source ? "waiting" : tab;
  const open = on === "waiting";
  const now = cases[on].flat();
  const money = (amount: unknown) => withUnit(locale, cell(locale, amount, data!.columns[amountAt], decimals(data!.rows.map((r) => r.cells[amountAt]), data!.columns[amountAt], true)), data!.columns[amountAt].unit);
  const risk = amountAt < 0 ? 0 : cases.waiting.reduce((sum, [r]) => sum + (Number(r.cells[amountAt]) || 0), 0);
  const fine = waits.filter((r) => r.advice?.answer === "fine");
  const advised = waits.find((r) => r.advice)?.advice;
  const who = advised?.by ?? tr(locale, "explain.model");
  const columns = data?.columns.map((c, i) => ({ ...c, i, places: isNumeric(c.type) ? decimals(data.rows.map((r) => r.cells[i]), c, true) : undefined })).filter((c) => c.i !== caseAt && c.i !== amountAt && (c.name.toLowerCase() !== data.key.toLowerCase() || data.columns.length === 1)) ?? [];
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
    const got = await judgements.rows(model!);
    setData(got);
    onChanged?.();
    return got;
  };
  const adviceOn = (row: JudgeRow) => row.advice && (
    <div className="hv-judge-said">
      <strong>{t(row.advice.answer === "fine" ? "judge.looks_fine" : "judge.check")}</strong>
      <span>{row.advice.text}</span>
    </div>
  );
  /** What there is to know about a case before its rows are shown: what somebody has to look at first. */
  const saidOf = (all: JudgeRow[]) => {
    const advice = all.find((r) => r.open && r.advice?.answer === "ask") ?? (all.every((r) => r.advice) ? all[0] : undefined);
    const before = all.find((r) => r.judgement || r.rule);
    return <>{advice && adviceOn(advice)}{before && <Judged row={before} data={data!} locale={locale} />}</>;
  };
  const isVoucher = (c: { name: string }) => c.name.toLowerCase() === "voucher_numbers";
  const sizeOf = (row: JudgeRow) => (amountAt < 0 ? 0 : Math.abs(Number(row.cells[amountAt]) || 0));
  /** What was found in the rows of a case, for whoever opens a voucher of it. */
  const findingOf = (all: JudgeRow[]): Finding => {
    const kind = columns.find((c) => c.name.toLowerCase() === "kind");
    return {
      title: kind ? together(all, kind) : t("judge.title"),
      why: whysOf(locale, all, data!.columns, columns),
      flags: [...all].sort((x, y) => sizeOf(y) - sizeOf(x)).map((r) => r.flag),
      numbers: numbersOf(all, data!.columns),
      ...(data!.can_judge && open && { judge: (answer: "fine" | "wrong") => setForm({ flags: all.map((r) => r.flag), answer }) }),
    };
  };
  const numbers = (text: string, all: JudgeRow[]) =>
    onVoucher && text
      ? <span>{text.split(", ").map((number, i) => <Fragment key={number}>{i > 0 && ", "}<button type="button" className="hv-judge-link" onClick={() => onVoucher(number, findingOf(all))}>{number}</button></Fragment>)}</span>
      : text;
  /** What the rows of a case are about, as one row would say it. */
  const together = (all: JudgeRow[], c: (typeof columns)[number]): string => {
    if (isNumeric(c.type)) return amountAt >= 0 && data!.judged_on.some((n) => n.toLowerCase() === c.name.toLowerCase()) ? cell(locale, all[0].cells[amountAt], c, c.places) : "";
    if (isDay(c.type)) return wordsOf(locale, all[all.length - 1].cells[c.i], c);
    const said = all.flatMap((r) => (r.cells[c.i] == null ? [] : isVoucher(c) ? String(r.cells[c.i]).split(", ") : [wordsOf(locale, r.cells[c.i], c)]));
    // "Payout 05.01" and "Payout 19.01" are the same thing said twice.
    const kinds = [...new Map(said.map((x) => [isVoucher(c) ? x : x.replace(/\d+/g, ""), x])).values()];
    if (kinds.length > NAMED) return isVoucher(c) ? "" : `${kinds.slice(0, NAMED).join(", ")} …`;
    // Two names after one another are one line, and only the first begins it.
    return kinds.map((x, i) => (i && c.name.toLowerCase() === "kind" ? x[0].toLowerCase() + x.slice(1) : x)).join(", ");
  };
  const cellOf = (row: JudgeRow, c: (typeof columns)[number]) => {
    const text = wordsOf(locale, row.cells[c.i], c, c.places);
    return isVoucher(c) ? numbers(text, [row]) : c.name.toLowerCase() === whyAt ? <span className="hv-judge-about">{text}</span> : text;
  };
  const whyAt = where("about") < 0 ? "kind" : "about";
  const why = (all: JudgeRow[], c: (typeof columns)[number]) =>
    c.name.toLowerCase() === whyAt &&
    whysOf(locale, all, data!.columns, columns).map((text, i, every) => (
      <p key={text} className="hv-judge-why">
        {onVoucher ? withNumbers(text, all) : text}
        {onVoucher && i === every.length - 1 && <> <button type="button" className="hv-judge-link" onClick={() => onVoucher(numbersOf(all, data!.columns)[0] ?? null, findingOf(all))}>{t("judge.see_why")}</button></>}
      </p>
    ));
  /** The sentence with its voucher numbers as links. */
  const withNumbers = (text: string, all: JudgeRow[]) => {
    const own = numbersOf(all, data!.columns);
    return own.reduce<ReactNode[]>((parts, number) => parts.flatMap((part) => (typeof part === "string" && part.includes(number) ? [part.slice(0, part.indexOf(number)), <Fragment key={number}>{numbers(number, all)}</Fragment>, part.slice(part.indexOf(number) + number.length)] : [part])), [text]);
  };
  /** Whether the reason already says what the cell does, so that a phone leaves the cell out. */
  const saidIn = (all: JudgeRow[], c: (typeof columns)[number]): "" | undefined => {
    const text = whysOf(locale, all, data!.columns, columns).join(" ");
    if (!text) return undefined;
    // "See why" opens them too.
    if (isVoucher(c) && onVoucher) return "";
    if (isVoucher(c)) return numbersOf(all, data!.columns).every((n) => text.includes(n)) ? "" : undefined;
    const said = isDay(c.type) ? monthIn(locale, all[all.length - 1].cells[c.i]) : c.name.toLowerCase() === "about" ? wordsOf(locale, all[0].cells[c.i], c) : "";
    return said && all.length === 1 && text.includes(said) ? "" : undefined;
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
            <button key={l.model} type="button" className="hv-looks-btn" aria-pressed={l.model === model} onClick={() => setModel(l.model)}>{aboutOf(locale, l.about) || l.model}</button>
          ))}
        </div>
      )}
      {data && (lists?.length ?? 0) <= 1 && data.about && <p className="hv-judge-soft">{aboutOf(locale, data.about)}</p>}
      {error && <p role="alert" className="hv-judge-error">{error}</p>}
      {!data && !error && <Waiting label={t("judge.title")} lines={6} />}
      {data && (
        <>
          <div className="hv-judge-tabs" role="tablist" aria-label={t("judge.title")} ref={tabs}>
            {(["waiting", "to_fix", "judged"] as const).filter((which) => which !== "to_fix" || toFix.length || on === which).map((which) => (
              <button key={which} type="button" role="tab" aria-selected={on === which} onClick={() => setTab(which)}>
                {t(`judge.${which}`, { count: cases[which].length })}
              </button>
            ))}
          </div>
          {open && risk > 0 && <p>{t("judge.at_risk", { amount: money(risk) })}</p>}
          {on === "to_fix" && (
            <LocaleContext.Provider value={locale}>
              <LoadAndCheck key={model} locale={locale} source={data.source} cases={cases.to_fix} done={looked} />
            </LocaleContext.Provider>
          )}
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
                  <Look key={model} model={model!} locale={locale} asks={data.asks} seen={!!advised} done={async () => void (await looked())} />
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
          {chosen.length > (cases[on].some((c) => c.length > 1) ? 0 : 1) && (
            <div className="hv-judge-bar">
              <span>{t("judge.chosen", { count: chosen.length })}</span>
              {asking(chosen) || actions(chosen)}
            </div>
          )}
          {!now.length && on !== "to_fix" && <p>{t(!rows.length ? "judge.none" : open ? "judge.all_done" : "judge.none_judged")}</p>}
          {now.length > 0 && (
            <table className="hv-judge-rows" data-found={now.some((r) => whysOf(locale, [r], data.columns, columns).length) ? "" : undefined}>
              <thead>
                <tr>
                  {mayChoose && (
                    <th className="hv-judge-pick" data-label={t("judge.choose_all")}>
                      <input type="checkbox" aria-label={t("judge.choose_all")} checked={chosen.length === now.length}
                        onChange={(e) => setChosen(e.target.checked ? now.slice(0, 500).map((r) => r.flag) : [])} />
                    </th>
                  )}
                  {columns.map((c) => <th key={c.name} data-number={isNumeric(c.type) || undefined}>{headOf(locale, c)}</th>)}
                  <th />
                </tr>
              </thead>
              {cases[on].slice(0, shown).map((all) => {
                const flags = all.map((r) => r.flag);
                const several = all.length > 1;
                const unfolded = whole.includes(flags[0]);
                const some = several && !unfolded ? [] : all;
                return (
                <tbody key={flags[0]} data-case={several || undefined}>
                  {several && (
                    <tr>
                      {mayChoose && (
                        <td className="hv-judge-pick">
                          <input type="checkbox" aria-label={t("judge.choose", { row: columns.map((c) => together(all, c)).filter(Boolean).join(", ") })} checked={flags.every((f) => chosen.includes(f))}
                            onChange={(e) => setChosen([...chosen.filter((f) => !flags.includes(f)), ...(e.target.checked ? flags : [])])} />
                        </td>
                      )}
                      {columns.map((c) => (
                        <td key={c.name} data-col={c.name.toLowerCase()} data-label={headOf(locale, c)} data-said={saidIn(all, c)} data-day={isDay(c.type) || undefined} data-number={isNumeric(c.type) || undefined} data-unit={c.unit || undefined}>
                          {isVoucher(c) ? numbers(together(all, c), all) : <span className="hv-judge-about">{together(all, c)}</span>}
                          {!unfolded && why(all, c)}
                        </td>
                      ))}
                      <td className="hv-judge-do">{data.can_judge && open && !asking(flags) && actions(flags)}</td>
                    </tr>
                  )}
                  {several && asking(flags) && (
                    <tr className="hv-judge-more">
                      {mayChoose && <td />}
                      <td colSpan={columns.length + 1}>{asking(flags)}</td>
                    </tr>
                  )}
                  {several && (
                    <tr className="hv-judge-more">
                      {mayChoose && <td />}
                      <td colSpan={columns.length + 1}>
                        {!unfolded && saidOf(all)}
                        <button type="button" className="hv-judge-link" aria-expanded={unfolded} onClick={() => setWhole(unfolded ? whole.filter((f) => f !== flags[0]) : [...whole, flags[0]])}>
                          {t(unfolded ? "judge.fold" : "judge.unfold", { count: all.length })}
                        </button>
                      </td>
                    </tr>
                  )}
                  {some.map((row) => (
                  <Fragment key={row.flag}>
                  <tr>
                    {mayChoose && (
                      <td className="hv-judge-pick">
                        <input type="checkbox" aria-label={t("judge.choose", { row: nameOf(row) })} checked={chosen.includes(row.flag)}
                          onChange={(e) => setChosen(e.target.checked ? [...chosen, row.flag] : chosen.filter((f) => f !== row.flag))} />
                      </td>
                    )}
                    {columns.map((c) => (
                      <td key={c.name} data-col={c.name.toLowerCase()} data-label={headOf(locale, c)} data-said={saidIn([row], c)} data-day={isDay(c.type) || undefined} data-number={isNumeric(c.type) || undefined} data-unit={c.unit || undefined}>
                        {cellOf(row, c)}
                        {why([row], c)}
                      </td>
                    ))}
                    <td className="hv-judge-do">{data.can_judge && !right.has(row.flag) && (open ? !several && !asking([row.flag]) && actions([row.flag]) : undo(row))}</td>
                  </tr>
                  {row.open && row.advice && (
                    <tr className="hv-judge-more">
                      {mayChoose && <td />}
                      <td colSpan={columns.length + 1}>
                        {adviceOn(row)}
                      </td>
                    </tr>
                  )}
                  {(row.judgement || row.rule) && (
                    <tr className="hv-judge-more">
                      {mayChoose && <td />}
                      <td colSpan={columns.length + 1}><Judged row={row} data={data} locale={locale} right={right.has(row.flag)} /></td>
                    </tr>
                  )}
                  {!several && asking([row.flag]) && (
                    <tr className="hv-judge-more">
                      {mayChoose && <td />}
                      <td colSpan={columns.length + 1}>{asking([row.flag])}</td>
                    </tr>
                  )}
                  </Fragment>
                  ))}
                </tbody>
                );
              })}
            </table>
          )}
          {cases[on].length > shown && (
            <button type="button" className="hv-looks-btn" onClick={() => setShown(shown + AT_ONCE)}>{t("judge.more", { count: Math.min(AT_ONCE, cases[on].length - shown) })}</button>
          )}
          {data.truncated && <p className="hv-judge-soft">{t("judge.first", { count: data.rows.length })}</p>}
        </>
      )}
    </div>
  );
}
