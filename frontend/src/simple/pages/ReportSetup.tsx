import { useRef, useState, type FormEvent } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import Heading from "../parts/Heading";
import LoadState from "../parts/LoadState";
import ReportForm, { chosen } from "../parts/ReportForm";
import { navigate } from "../route";
import { start } from "../start";
import type { ReportChoices } from "../types";
import { useLoad } from "./useLoad";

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

/** What the report is to be about, in the user's own words. The language model suggests the rest. */
function Describe({ busy, onSend }: { busy: boolean; onSend: (text: string) => void }) {
  const { t } = useCopy();
  const [text, setText] = useState("");
  const field = useRef<HTMLInputElement>(null);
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
        <input
          ref={field}
          id="sv-describe"
          type="text"
          aria-describedby="sv-describe-help"
          placeholder={t("setup.describe_example")}
          value={text}
          maxLength={2000}
          autoComplete="off"
          disabled={busy}
          onChange={(e) => setText(e.target.value)}
        />
        <Button type="submit" disabled={busy}>
          {t("setup.suggest")}
        </Button>
      </div>
    </form>
  );
}

function Form({ id, first }: { id: string | null; first: ReportChoices }) {
  const { locale, t } = useCopy();
  const [value, setValue] = useState(first);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const describe = !id && !!first.can_describe;
  const byHand = first.answers.length > 0;

  const run = async (what: () => Promise<unknown>) => {
    setBusy(true);
    setNote(null);
    try {
      await what();
      window.scrollTo?.(0, 0);
    } catch (e) {
      setNote((e as Error).message);
      setBusy(false);
    }
  };
  const save = () => {
    const data = chosen(value);
    if (!data.answers.length) return setNote(t("setup.pick_one"));
    return run(async () => {
      const to = id ?? (await simple.createReport(data, locale)).id;
      if (id) await simple.changeReport(id, data, locale);
      navigate(`/simple/reports/${encodeURIComponent(to)}`, { replace: true });
    });
  };

  return (
    <div className="sv-page">
      <Heading name={t(id ? "setup.edit" : "setup.new")} />
      {describe && <Describe busy={busy} onSend={(text) => run(() => start("new_report", locale, { ask: { text } }))} />}
      {byHand ? (
        <>
          {describe && <h2 className="sv-by-hand">{t("setup.by_hand")}</h2>}
          <ReportForm value={value} onChange={setValue} disabled={busy} />
        </>
      ) : (
        !describe && <p className="sv-lead">{t("reports.need_answer")}</p>
      )}
      <ActionBar note={note ?? undefined}>
        {byHand ? (
          <>
            <ButtonLink href={id ? `/simple/reports/${encodeURIComponent(id)}` : "/simple/reports"}>{t("action.cancel")}</ButtonLink>
            <Button kind="primary" disabled={busy} onClick={save}>
              {t(id ? "setup.save" : "setup.create")}
            </Button>
          </>
        ) : (
          <ButtonLink kind={describe ? "secondary" : "primary"} href="/simple">
            {t("action.home")}
          </ButtonLink>
        )}
      </ActionBar>
    </div>
  );
}

export default function ReportSetup({ id }: { id: string | null }) {
  const { locale } = useCopy();
  const { data, failure, reload } = useLoad<ReportChoices>(() => load(id, locale), [id, locale]);
  if (!data) return <LoadState failure={failure} retry={reload} />;
  return <Form id={id} first={data} />;
}
