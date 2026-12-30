import { useRef, useState, type FormEvent } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import Heading from "../parts/Heading";
import LoadState from "../parts/LoadState";
import ReportForm, { chosen, looksOf } from "../parts/ReportForm";
import Sentence from "../parts/Sentence";
import { navigate } from "../route";
import { start } from "../start";
import type { ReportChoices } from "../types";
import { useLoad } from "./useLoad";

/** The dashboard a new report starts from, and the period it was looked at in. */
interface From {
  board: string | null;
  period: string | null;
}

/** The choices for a report: a new one's defaults, or what the existing one holds. */
async function load(id: string | null, locale: "nb" | "en", from: From): Promise<ReportChoices> {
  const [choices, report] = await Promise.all([simple.reportChoices(locale, from), id ? simple.report(id, locale) : null]);
  if (!report) return choices;
  const used = report.sections.map((s) => {
    const known = choices.answers.find((a) => a.slug === s.slug);
    // By the name it has in the report, which somebody may have given it there.
    return { ...(known ?? { slug: s.slug, kind: "period" as const, split: false, failed: false }), title: s.title, selected: true };
  });
  const rest = choices.answers.filter((a) => !used.some((u) => u.slug === a.slug)).map((a) => ({ ...a, selected: false }));
  const offered = choices.periods.some((p) => p.id === report.period.id);
  return {
    title: report.title,
    company: report.company,
    period: report.period.id,
    periods: offered ? choices.periods : [report.period, ...choices.periods],
    answers: [...used, ...rest],
    author: report.author ?? "",
    appendix: report.appendix ?? undefined,
    ore: !!report.ore,
  };
}

/** What the report is to be about, in the user's own words. The language model suggests the rest. */
function Describe({ busy, onSend }: { busy: boolean; onSend: (text: string) => void }) {
  const { t } = useCopy();
  const [text, setText] = useState("");
  const field = useRef<HTMLTextAreaElement>(null);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    if (text.trim()) onSend(text.trim());
    else field.current?.focus();
  };
  return (
    <form className="sv-describe" onSubmit={submit} aria-busy={busy}>
      <label htmlFor="sv-describe">{t("setup.describe")}</label>
      <p id="sv-describe-help" className="sv-small">
        {t("setup.describe_help")}
      </p>
      <div className="sv-ask-row">
        <Sentence
          field={field}
          id="sv-describe"
          aria-describedby="sv-describe-help"
          placeholder={t("setup.describe_example")}
          value={text}
          disabled={busy}
          onChange={setText}
        />
        <Button type="submit" disabled={busy}>
          {t("setup.suggest")}
        </Button>
      </div>
    </form>
  );
}

/** Start from a dashboard: its name, its period and what stands on it, in the same order. */
function StartFrom({ boards, board }: { boards: { id: string; title: string }[]; board: string | null }) {
  const { t } = useCopy();
  const go = (to: string) => navigate(to ? `/simple/reports/new?board=${encodeURIComponent(to)}` : "/simple/reports/new", { replace: true });
  return (
    <div className="sv-field">
      <label htmlFor="sv-start-from">{t("setup.from")}</label>
      <select id="sv-start-from" value={board ?? ""} onChange={(e) => go(e.target.value)}>
        <option value="">{t("setup.from_answers")}</option>
        {boards.map((b) => (
          <option key={b.id} value={b.id}>
            {b.title}
          </option>
        ))}
      </select>
    </div>
  );
}

/** What was changed in the form, and what stood there: the rest is as somebody else may have left it meanwhile. */
function onlyChanged<T extends ReturnType<typeof chosen>>(now: T, was: ReturnType<typeof chosen>) {
  const same = Object.keys(was).filter((k) => JSON.stringify(now[k as keyof T]) === JSON.stringify(was[k as keyof typeof was]));
  const left = <X extends object>(x: X) => Object.fromEntries(Object.entries(x).filter(([k]) => !same.includes(k)));
  return { ...left(now), was: left(was) };
}

function Form({ id, first, board }: { id: string | null; first: ReportChoices; board: string | null }) {
  const { locale, t, why } = useCopy();
  const [value, setValue] = useState(first);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const describe = !id && !board && !!first.can_describe;

  const run = async (what: () => Promise<unknown>) => {
    setBusy(true);
    setNote(null);
    try {
      await what();
      window.scrollTo?.(0, 0);
    } catch (e) {
      setNote(why(e));
      setBusy(false);
    }
  };
  const save = () => {
    const looks = looksOf(value, first);
    const data = { ...chosen(value), ...(looks ? { choices: looks } : {}) };
    return run(async () => {
      const to = id ?? (await simple.createReport(data, locale)).id;
      if (id) await simple.changeReport(id, onlyChanged(data, chosen(first)), locale);
      navigate(`/simple/reports/${encodeURIComponent(to)}`, { replace: true });
    });
  };

  return (
    <div className="sv-page">
      <Heading name={t(id ? "setup.edit" : "setup.new")} />
      {describe && <Describe busy={busy} onSend={(text) => run(() => start("new_report", locale, { ask: { text } }))} />}
      {describe && <h2 className="sv-by-hand">{t("setup.by_hand")}</h2>}
      {!id && !!first.boards?.length && <StartFrom boards={first.boards} board={board} />}
      <ReportForm value={value} onChange={setValue} disabled={busy} />
      <ActionBar note={note ?? undefined}>
        <ButtonLink href={id ? `/simple/reports/${encodeURIComponent(id)}` : "/simple/reports"}>{t("action.cancel")}</ButtonLink>
        <Button kind="primary" disabled={busy} onClick={save}>
          {t(id ? "setup.save" : "setup.create")}
        </Button>
      </ActionBar>
    </div>
  );
}

export default function ReportSetup({ id, board = null, period = null }: { id: string | null; board?: string | null; period?: string | null }) {
  const { locale } = useCopy();
  const { data, failure, reload } = useLoad<ReportChoices>(() => load(id, locale, { board, period }), [id, locale, board, period]);
  if (!data) return <LoadState failure={failure} retry={reload} />;
  return <Form id={id} first={data} board={board} />;
}
