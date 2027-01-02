import { useId, useMemo, useState, type ReactNode } from "react";
import { accountsIn } from "../accounts";
import { Kept, theirsIn } from "../../api";
import { simple, StatusError } from "../api";
import { dateFormat, TAG } from "../../charts/format";
import { useCopy } from "../context";
import { moment, period } from "../format";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import { currencies } from "../parts/Currency";
import Disclosure from "../parts/Disclosure";
import Field from "../parts/Field";
import Heading from "../parts/Heading";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import { pageKey } from "../seen";
import type { House, Locale, Locked, Rules as Data } from "../types";
import { useLoad } from "./useLoad";

/** What this company has decided for all its numbers: behind the settings, read by everybody and written by those who may change answers. */
export default function Rules() {
  const { locale, t } = useCopy();
  const { data, failure, reload } = useLoad(() => simple.rules(locale), [locale], () => pageKey("rules", locale));
  if (!data) return <LoadState failure={failure} retry={reload} />;
  return (
    <div className="sv-page">
      <Heading name={t("rules.title")} />
      <p className="sv-lead">{t("rules.text")}</p>
      <Written data={data} />
      {data.can_change && <Currency data={data} onChange={reload} />}
      {data.can_change && <BookYear data={data} onChange={reload} />}
      {data.can_change && <Week data={data} onChange={reload} />}
      {data.can_change && data.accounts.length > 0 && <Payments house={data.house} />}
      {data.can_change && <LockedMonths locked={data.locked} />}
      {data.can_manage && (
        <>
          <Numbers house={data.house} />
          <Asking house={data.house} />
          {data.in_git && <InGit house={data.house} />}
        </>
      )}
      <ActionBar>
        <ButtonLink href="/simple/settings">
          {t("settings.title")}
        </ButtonLink>
      </ActionBar>
    </div>
  );
}

type Errors = Record<string, string>;

type Lines = Pick<Data, "words" | "groups">;
/** `mine` with the lines of others in place of those with the same name. One they have taken out goes. */
function withTheirs(mine: Lines, theirs: Record<string, unknown>): Lines {
  const put = <T extends object>(part: string, lines: T[], name: keyof T, says: keyof T) => {
    const left = lines.filter((x) => !(`${part}:${String(x[name]).trim().toLowerCase()}` in theirs));
    const came = Object.entries(theirs).filter(([k, v]) => k.startsWith(`${part}:`) && v);
    return [...left, ...came.map(([k, v]) => ({ [name]: lines.find((x) => `${part}:${String(x[name]).trim().toLowerCase()}` === k)?.[name] ?? k.slice(part.length + 1), [says]: v }) as T)];
  };
  return { words: put("words", mine.words, "word", "means"), groups: put("groups", mine.groups, "name", "accounts") };
}

/** Words with a meaning, and groups of accounts. Both are saved together. */
function Written({ data }: { data: Data }) {
  const { locale, t, why } = useCopy();
  const [words, setWords] = useState(data.words);
  const [groups, setGroups] = useState(data.groups);
  const [kept, setKept] = useState(JSON.stringify([data.words, data.groups]));
  const [errors, setErrors] = useState<Errors>({});
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const change = <T,>(set: (f: (now: T[]) => T[]) => void) => (at: number, part: Partial<T> | null) => {
    setNote("");
    set((now) => (part ? now.map((x, i) => (i === at ? { ...x, ...part } : x)) : now.filter((_, i) => i !== at)));
  };
  const word = change(setWords);
  const group = change(setGroups);
  const [stood, setStood] = useState({ words: data.words, groups: data.groups });
  const save = async (mine = { words, groups }): Promise<void> => {
    setBusy(true);
    setErrors({});
    try {
      const now = await simple.saveRules(mine, stood, locale);
      setStood({ words: now.words, groups: now.groups });
      setWords(now.words);
      setGroups(now.groups);
      setKept(JSON.stringify([now.words, now.groups]));
      setNote(t("rules.saved"));
    } catch (e) {
      // The lines somebody else wrote are taken in, and the rest of what is written here is saved.
      if (e instanceof Kept) return await save(withTheirs(mine, theirsIn(e)));
      const fields = e instanceof StatusError && e.body?.field_errors;
      if (fields) setErrors(fields);
      else setNote(why(e));
    } finally {
      setBusy(false);
    }
  };
  if (!data.can_change) return <Read words={data.words} groups={data.groups} accounts={data.accounts} />;
  const loose = data.accounts.filter((a) => !groups.some((g) => accountsIn(g.accounts, [a]).length));
  return (
    <form
      className="sv-section"
      onSubmit={(e) => {
        e.preventDefault();
        save();
      }}
    >
      <h2>{t("rules.words")}</h2>
      <p className="sv-small">{t("rules.words_help")}</p>
      {words.map((w, i) => (
        <Row key={i} name={w.word} onRemove={() => word(i, null)}>
          <Cell label={t("rules.word")} value={w.word} max={60} placeholder={t("rules.word_example")} error={errors[`words.${i}.word`]} onChange={(v) => word(i, { word: v })} />
          <Cell wide label={t("rules.means")} value={w.means} max={400} placeholder={t("rules.means_example")} error={errors[`words.${i}.means`]} onChange={(v) => word(i, { means: v })} />
        </Row>
      ))}
      <Button small onClick={() => setWords([...words, { word: "", means: "" }])}>
        {t("rules.add_word")}
      </Button>
      <h2 className="sv-rules-next">{t("rules.groups")}</h2>
      <p className="sv-small">{t("rules.groups_help")}</p>
      {groups.map((g, i) => (
        <Row key={i} name={g.name} onRemove={() => group(i, null)}>
          <Cell label={t("rules.group")} value={g.name} max={60} placeholder={t("rules.group_example")} error={errors[`groups.${i}.name`]} onChange={(v) => group(i, { name: v })} />
          <Cell wide label={t("rules.accounts")} value={g.accounts} max={400} placeholder="5000-5999, 7100" error={errors[`groups.${i}.accounts`]} onChange={(v) => group(i, { accounts: v })} />
          <Held accounts={accountsIn(g.accounts, data.accounts)} />
        </Row>
      ))}
      <Button small onClick={() => setGroups([...groups, { name: "", accounts: "" }])}>
        {t("rules.add_group")}
      </Button>
      {groups.length > 0 && loose.length > 0 && (
        <Disclosure label={t("rules.loose", { n: loose.length })}>
          <Accounts accounts={loose} />
        </Disclosure>
      )}
      {JSON.stringify([words, groups]) !== kept && (
        <p>
          <Button type="submit" kind="primary" disabled={busy}>
            {t("action.save")}
          </Button>
        </p>
      )}
      {Object.keys(errors).length > 0 && (
        <p role="alert" className="sv-field-error">
          {t("rules.wrong")}
        </p>
      )}
      {note && <p role="status">{note}</p>}
    </form>
  );
}

function Row({ name, onRemove, children }: { name: string; onRemove: () => void; children: ReactNode }) {
  const { t } = useCopy();
  return (
    <div className="sv-rule" role="group" aria-label={name || t("rules.new")}>
      {children}
      <button type="button" className="sv-textlink" aria-label={t("rules.remove_named", { name })} onClick={onRemove}>
        {t("rules.remove")}
      </button>
    </div>
  );
}

interface CellProps {
  label: string;
  value: string;
  max: number;
  wide?: boolean;
  placeholder?: string;
  error?: string;
  onChange: (value: string) => void;
}

function Cell({ label, value, max, wide, placeholder, error, onChange }: CellProps) {
  const id = useId();
  return (
    <div className={wide ? "sv-field sv-wide" : "sv-field"}>
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        value={value}
        maxLength={max}
        placeholder={placeholder}
        autoComplete="off"
        aria-invalid={error ? true : undefined}
        aria-describedby={error && `${id}-error`}
        onChange={(e) => onChange(e.target.value)}
      />
      {error && (
        <p id={`${id}-error`} className="sv-field-error">
          {error}
        </p>
      )}
    </div>
  );
}

function Accounts({ accounts }: { accounts: Data["accounts"] }) {
  return (
    <ul className="sv-accounts sv-small">
      {accounts.map((a) => (
        <li key={a.number}>
          {a.number} {a.name}
        </li>
      ))}
    </ul>
  );
}

/** The accounts of the books that a group holds, by name. */
function Held({ accounts }: { accounts: Data["accounts"] }) {
  const { t } = useCopy();
  if (!accounts.length) return null;
  return (
    <Disclosure label={t(accounts.length === 1 ? "rules.held_one" : "rules.held", { n: accounts.length })}>
      <Accounts accounts={accounts} />
    </Disclosure>
  );
}

function Read({ words, groups, accounts }: Pick<Data, "words" | "groups" | "accounts">) {
  const { t } = useCopy();
  return (
    <section className="sv-section">
      {!words.length && !groups.length && <p>{t("rules.none")}</p>}
      <dl className="sv-rules">
        {words.map((w) => (
          <div key={w.word}>
            <dt>{w.word}</dt>
            <dd>{w.means}</dd>
          </div>
        ))}
        {groups.map((g) => (
          <div key={g.name}>
            <dt>{g.name}</dt>
            <dd>
              {t("rules.accounts")} {g.accounts}
              <Held accounts={accountsIn(g.accounts, accounts)} />
            </dd>
          </div>
        ))}
      </dl>
      <p className="sv-small">{t("rules.who")}</p>
    </section>
  );
}

/** What happens between a question and its number. Saved as soon as it is chosen. */
function Asking({ house }: { house: House }) {
  const { locale, t, why } = useCopy();
  const [kept, setKept] = useState(house);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string>();
  const choose = async (plan_first: boolean) => {
    setError(undefined);
    setSaved(false);
    try {
      setKept(await simple.saveHouse({ plan_first }, kept, locale));
      setSaved(true);
    } catch (e) {
      if (e instanceof Kept) setKept({ ...kept, ...theirsIn(e) });
      else setError(why(e));
    }
  };
  return (
    <section className="sv-section">
      <h2>{t("settings.answers")}</h2>
      <Field
        field={{
          name: "plan_first",
          label: t("settings.plan_first"),
          help: t("settings.plan_first_help"),
          type: "select",
          required: true,
          options: [
            { id: "beside", label: t("settings.plan_beside") },
            { id: "before", label: t("settings.plan_before") },
          ],
        }}
        value={kept.plan_first ? "before" : "beside"}
        onChange={(v) => choose(v === "before")}
        error={error}
      />
      {saved && <p role="status">{t("settings.numbers_saved")}</p>}
    </section>
  );
}

/** Whether a saved answer is committed by itself. For whoever keeps the project, and folded away for everybody else. */
function InGit({ house }: { house: House }) {
  const { locale, t, why } = useCopy();
  const [kept, setKept] = useState(house);
  const [note, setNote] = useState("");
  const [error, setError] = useState<string>();
  const choose = async (to: string) => {
    setError(undefined);
    try {
      setKept(await simple.saveHouse({ commit_answers: to === "each" }, kept, locale));
      setNote(t("settings.numbers_saved"));
    } catch (e) {
      if (e instanceof Kept) setKept({ ...kept, ...theirsIn(e) });
      else setError(why(e));
    }
  };
  const options = [
    { id: "each", label: t("rules.git_each") },
    { id: "self", label: t("rules.git_self") },
  ];
  return (
    <Disclosure label={t("rules.maintains")}>
      <Field
        field={{ name: "commit_answers", label: t("rules.git"), help: t("rules.git_help"), type: "select", required: true, options }}
        value={kept.commit_answers === false ? "self" : "each"}
        onChange={choose}
        error={error}
      />
      {note && <p role="status">{note}</p>}
    </Disclosure>
  );
}

/** The currency that stands after amounts in answers, dashboards and reports. Saved as soon as it is chosen. */
function Currency({ data, onChange }: { data: Data; onChange: () => void }) {
  const { locale, t, why } = useCopy();
  const [note, setNote] = useState("");
  const [error, setError] = useState<string>();
  const { set, used } = data.currency;
  const all = useMemo(() => currencies(locale), [locale]);
  const named = all.find((c) => c.id === used)?.label ?? used;
  const choose = async (code: string) => {
    setError(undefined);
    try {
      await simple.saveCurrency(code);
      setNote(t("settings.numbers_saved"));
      onChange();
    } catch (e) {
      setError(why(e));
    }
  };
  return (
    <section className="sv-section">
      <h2>{t("currency.title")}</h2>
      <Field
        field={{ name: "currency", label: t("currency.label"), type: "select", required: true, options: [{ id: "none", label: !set && used ? t("currency.accounts", { name: named! }) : t("currency.none") }, ...all] }}
        value={set ?? "none"}
        onChange={(code) => choose(code === "none" ? "" : code)}
        error={error}
      />
      {note && <p role="status">{note}</p>}
    </section>
  );
}

/** The month the financial year begins in. Saved as soon as it is chosen. */
function BookYear({ data, onChange }: { data: Data; onChange: () => void }) {
  const { locale, t, why } = useCopy();
  const [note, setNote] = useState("");
  const [error, setError] = useState<string>();
  const choose = async (month: string) => {
    setError(undefined);
    try {
      await simple.saveHouse({ year_starts: Number(month) }, data.house, locale);
      setNote(t("settings.numbers_saved"));
      onChange();
    } catch (e) {
      if (e instanceof Kept) onChange();
      else setError(why(e));
    }
  };
  const months = Array.from({ length: 12 }, (_, i) => ({ id: String(i + 1), label: monthName(locale, i) }));
  return (
    <section className="sv-section">
      <h2>{t("rules.year")}</h2>
      <Field
        field={{ name: "year_starts", label: t("rules.year_starts"), type: "select", required: true, options: months }}
        value={String(data.house.year_starts ?? 1)}
        onChange={choose}
        error={error}
      />
      {(data.house.year_starts ?? 1) !== 1 && <p className="sv-small">{t("rules.year_help")}</p>}
      {note && <p role="status">{note}</p>}
    </section>
  );
}

/** The first day of the week. Saved as soon as it is chosen. */
function Week({ data, onChange }: { data: Data; onChange: () => void }) {
  const { locale, t, why } = useCopy();
  const [note, setNote] = useState("");
  const [error, setError] = useState<string>();
  const choose = async (day: string) => {
    setError(undefined);
    try {
      await simple.saveHouse({ week_starts: Number(day) }, data.house, locale);
      setNote(t("settings.numbers_saved"));
      onChange();
    } catch (e) {
      if (e instanceof Kept) onChange();
      else setError(why(e));
    }
  };
  return (
    <section className="sv-section">
      <h2>{t("rules.week")}</h2>
      <Field
        field={{ name: "week_starts", label: t("rules.week_starts"), type: "select", required: true, options: WEEKDAYS.map((_, i) => ({ id: String(i), label: weekday(locale, i) })) }}
        value={String(data.house.week_starts)}
        onChange={choose}
        error={error}
      />
      {note && <p role="status">{note}</p>}
      {data.other_weeks.length > 0 && (
        <p className="sv-small">
          {t("rules.other_weeks")}{" "}
          {data.other_weeks.map((a, i) => (
            <span key={a.slug}>
              {i > 0 && ", "}
              <Link className="sv-textlink" href={`/simple/a/${encodeURIComponent(a.slug)}`}>
                {a.title}
              </Link>
            </span>
          ))}
        </p>
      )}
    </section>
  );
}

/** Which invoice a payment is counted against. It decides what is overdue, everywhere. Saved as soon as it is chosen. */
function Payments({ house }: { house: House }) {
  const { locale, t, why } = useCopy();
  const [kept, setKept] = useState(house);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string>();
  const choose = async (payments: string) => {
    setError(undefined);
    setSaved(false);
    try {
      setKept(await simple.saveHouse({ payments: payments as House["payments"] }, kept, locale));
      setSaved(true);
    } catch (e) {
      if (e instanceof Kept) setKept({ ...kept, ...theirsIn(e) });
      else setError(why(e));
    }
  };
  return (
    <section className="sv-section">
      <h2>{t("rules.payments")}</h2>
      <Field
        field={{
          name: "payments",
          label: t("rules.payments_against"),
          help: t("rules.payments_help"),
          type: "select",
          required: true,
          options: [
            { id: "invoice", label: t("rules.payments_invoice") },
            { id: "oldest", label: t("rules.payments_oldest") },
          ],
        }}
        value={kept.payments}
        onChange={choose}
        error={error}
      />
      {saved && <p role="status">{t("settings.numbers_saved")}</p>}
      {kept.payments_changed && (
        <p className="sv-small">{t("rules.payments_changed", { who: kept.payments_changed.by, when: moment(locale, kept.payments_changed.at) })}</p>
      )}
    </section>
  );
}

const WEEKDAYS = [0, 1, 2, 3, 4, 5, 6];
/** 5 January 2026 is a Monday. */
const weekday = (locale: Locale, i: number) => dateFormat(TAG[locale], { weekday: "long", timeZone: "UTC" }).format(new Date(Date.UTC(2026, 0, 5 + i)));
const monthName = (locale: Locale, i: number) => dateFormat(TAG[locale], { month: "long", timeZone: "UTC" }).format(new Date(Date.UTC(2026, i, 1)));

const NONE = "none";

/** A closed month that shall not change. What is posted there later is said beside the number. */
function LockedMonths({ locked }: { locked: Locked }) {
  const { locale, t, why } = useCopy();
  const [kept, setKept] = useState(locked);
  const [month, setMonth] = useState(locked.month ?? NONE);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const named = (id: string) => period(locale, `${id}-01`, "month");
  const save = async () => {
    setBusy(true);
    setError(undefined);
    try {
      setKept(await simple.lockMonths(month === NONE ? null : month, locale));
      setSaved(true);
    } catch (e) {
      setError((e instanceof StatusError && e.body?.field_errors?.locked_month) || why(e));
    } finally {
      setBusy(false);
    }
  };
  // An earlier month than the locked one opens those between them.
  const opens = !!kept.month && (month === NONE || month < kept.month);
  return (
    <form
      className="sv-section"
      onSubmit={(e) => {
        e.preventDefault();
        save();
      }}
    >
      <h2>{t("settings.locked")}</h2>
      <Field
        field={{
          name: "locked_month",
          label: t("settings.locked_month"),
          help: t("settings.locked_help"),
          type: "select",
          required: true,
          options: [{ id: NONE, label: t("settings.locked_none") }, ...kept.months.map((id) => ({ id, label: named(id) }))],
        }}
        value={month}
        onChange={(v) => {
          setSaved(false);
          setMonth(v);
        }}
        error={error}
        disabled={busy}
      />
      {month !== (kept.month ?? NONE) && (
        <>
          {opens && <p>{t("settings.locked_opens")}</p>}
          <Button type="submit" disabled={busy}>
            {opens ? t("settings.unlock") : t("settings.lock", { month: named(month) })}
          </Button>
        </>
      )}
      {saved && <p role="status">{t("settings.numbers_saved")}</p>}
      {!saved && kept.month && kept.by && kept.at && <p className="sv-small">{t("settings.locked_by", { who: kept.by, when: moment(locale, kept.at) })}</p>}
    </form>
  );
}

function Numbers({ house }: { house: House }) {
  const { locale, t, why } = useCopy();
  const [kept, setKept] = useState(house);
  const [group, setGroup] = useState(String(house.smallest_group));
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  const save = async () => {
    setBusy(true);
    setError(undefined);
    setSaved(false);
    try {
      const now = await simple.saveHouse({ smallest_group: Number(group) }, kept, locale);
      setKept(now);
      setGroup(String(now.smallest_group));
      setSaved(true);
    } catch (e) {
      if (e instanceof Kept) {
        setKept({ ...kept, ...theirsIn(e) });
        setGroup(String(theirsIn(e).smallest_group));
      } else setError((e instanceof StatusError && e.body?.field_errors?.smallest_group) || why(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form
      className="sv-section"
      onSubmit={(e) => {
        e.preventDefault();
        save();
      }}
    >
      <h2>{t("settings.numbers")}</h2>
      <Field
        field={{ name: "smallest_group", label: t("settings.smallest_group"), help: t("settings.smallest_group_help"), required: true }}
        value={group}
        onChange={(v) => {
          setSaved(false);
          setGroup(v.replace(/\D/g, ""));
        }}
        error={error}
        disabled={busy}
        maxLength={3}
      />
      {(busy || (group !== "" && Number(group) !== kept.smallest_group)) && (
        <Button type="submit" disabled={busy}>
          {t("action.save")}
        </Button>
      )}
      {saved && <p role="status">{t("settings.numbers_saved")}</p>}
    </form>
  );
}
