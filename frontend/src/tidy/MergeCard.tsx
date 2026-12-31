import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import ChangedFiles from "../ChangedFiles";
import { notifyFilesChanged } from "../filesChanged";
import Waiting from "../Waiting";
import { simple } from "../simple/api";
import { whole } from "../simple/format";
import { lostNetwork, problem } from "../simple/problems";
import { tr, type StringId } from "../simple/strings";
import type { Locale, Step } from "../simple/types";
import type { Merge } from "./api";
import { listed } from "./say";

interface Task {
  id: string;
  label: string;
  status: string;
}

/** What the merge does, before and after it is done. */
function What({ merge, state, locale }: { merge: Merge; state: string; locale: Locale }) {
  const t = (id: StringId, values?: Record<string, string | number>) => tr(locale, id, values);
  const names = Object.fromEntries(merge.uses.filter((u) => u.kind === "answer").map((u) => [u.id, u.name]));
  const counted = merge.moved.some((m) => m.rows_before !== m.rows_after);
  return (
    <>
      <p><strong>{t(state === "done" ? "tidy.became" : "tidy.becomes", { members: listed(locale, merge.members), shared: merge.shared })}</strong></p>
      <p>{t(merge.moved.length ? "tidy.proved_rest" : "tidy.proved", { count: whole(locale, merge.compared) })}</p>
      {merge.moved.length > 0 && (
        <div className="hv-tidy-moved">
          <p>{t(counted ? "tidy.moved" : "tidy.moved_values")}</p>
          <ul>
            {merge.moved.map((m) => (
              <li key={m.model}>
                {m.rows_before === m.rows_after || m.rows_before === null || m.rows_after === null
                  ? m.model
                  : t("tidy.from_to", { model: m.model, before: t("tidy.count_rows", { count: whole(locale, m.rows_before) }), after: whole(locale, m.rows_after) })}
              </li>
            ))}
          </ul>
        </div>
      )}
      {Object.entries(merge.kept).map(([model, reader]) => <p key={model}>{t("tidy.kept", { model, reader: reader === "dashboard" ? t("tidy.a_dashboard") : reader })}</p>)}
      {merge.answers.length > 0 && <p>{t("tidy.answers", { names: listed(locale, merge.answers.map((slug) => names[slug] ?? slug)) })}</p>}
    </>
  );
}

function Files({ id, locale }: { id: string; locale: Locale }) {
  const [open, setOpen] = useState(false);
  const [files, setFiles] = useState<unknown[]>();
  const [error, setError] = useState<string>();
  const turn = () => {
    setOpen(!open);
    if (open || files) return;
    setError(undefined);
    api.getChangeSet(id).then((cs) => setFiles(cs.changes ?? []), (e) => setError(problem(locale, e)));
  };
  return (
    <div className="hv-tidy-files">
      <button type="button" className="hv-tidy-link" aria-expanded={open} onClick={turn}>{tr(locale, open ? "tidy.files_hide" : "tidy.files")}</button>
      {open && error && <p role="alert" className="hv-tidy-error">{error}</p>}
      {open && !error && !files && <Waiting lines={4} />}
      {open && files && <ChangedFiles files={files} layout={{ split: false }} under={undefined} onComment={undefined} above={undefined} />}
    </div>
  );
}

function Rule({ text, locale, added, onAdded }: { text: string; locale: Locale; added: boolean; onAdded: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const add = async () => {
    setBusy(true);
    setError(undefined);
    try {
      await simple.addNote("everyone", text, locale);
      onAdded();
    } catch (e) {
      setError(problem(locale, e));
    } finally {
      setBusy(false);
    }
  };
  if (added) return <p role="status">{tr(locale, "tidy.rule_added")}</p>;
  return (
    <div className="hv-tidy-rule">
      <p>{tr(locale, "tidy.rule")}</p>
      <blockquote>{text}</blockquote>
      <button type="button" className="hv-looks-btn" disabled={busy} onClick={add}>{tr(locale, "tidy.rule_add")}</button>
      {error && <p role="alert" className="hv-tidy-error">{error}</p>}
    </div>
  );
}

/** What a card shares with the page it is on. */
export interface OfPage {
  /** Something is in place, taken back or closed, so the list is out of date. */
  onChanged: () => void;
  /** The merges whose rule is among the notes. The card is made anew when the list is read again, so the page remembers. */
  ruled: ReadonlySet<string>;
  onRuled: (id: string) => void;
}

interface Props extends OfPage {
  id: string;
  locale: Locale;
}

/** One merge from it is asked for until it is closed. The server does the work, and this follows it. */
export default function MergeCard({ id, locale, onChanged, ruled, onRuled }: Props) {
  const [step, setStep] = useState<Step>();
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const before = useRef<string | undefined>(undefined);
  const took = useCallback((next: Step) => {
    setStep(next);
    setError(undefined);
  }, []);

  useEffect(() => {
    let here = true;
    let timer: ReturnType<typeof setTimeout>;
    const look = () =>
      simple.session(id).then(
        ({ step: now }) => {
          if (!here) return;
          took(now);
          if (now.pending) timer = setTimeout(look, now.poll_ms || 1000);
        },
        (e) => {
          if (!here) return;
          setError(problem(locale, e));
          // The work goes on without us.
          if (lostNetwork(e)) timer = setTimeout(look, 3000);
        },
      );
    if (!step || step.pending) look();
    return () => {
      here = false;
      clearTimeout(timer);
    };
    // A new step begins the looking again, and each look plans the next by itself.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, locale, took, step?.pending, step?.id]);

  const state = step?.state;
  useEffect(() => {
    const was = before.current;
    before.current = state;
    if (was && was !== state && state && ["done", "undone", "closed", "cancelled"].includes(state)) {
      if (state === "done" || state === "undone") notifyFilesChanged([]);
      onChanged();
    }
  }, [state, onChanged]);

  const press = async (doing: () => Promise<{ step: Step }>) => {
    setBusy(true);
    try {
      took((await doing()).step);
    } catch (e) {
      setError(problem(locale, e));
    } finally {
      setBusy(false);
    }
  };
  const answer = (action: string) => press(() => simple.answer(id, { step_id: step!.id, action }));
  const cancel = () => press(() => simple.cancel(id));

  if (!step) return error ? <p role="alert" className="hv-tidy-error">{error}</p> : <Waiting label={tr(locale, "tidy.title")} />;
  const merge = step.props.merge as Merge | undefined;
  const tasks = (step.props.tasks ?? []) as Task[];
  const wrong = state === "problem";
  return (
    <div className="hv-tidy-merge" data-state={state}>
      {step.pending && (
        <>
          <ol className="hv-tidy-tasks" role="status">
            {tasks.map((x) => <li key={x.id} data-status={x.status}>{x.label}</li>)}
          </ol>
          {state === "writing" && <p className="hv-tidy-soft">{tr(locale, "tidy.working")}</p>}
          {state === "writing" && <button type="button" className="hv-looks-btn" disabled={busy} onClick={cancel}>{tr(locale, "tidy.stop")}</button>}
        </>
      )}
      {wrong && <p role="alert">{step.props.details || step.props.text}</p>}
      {merge && !wrong && <What merge={merge} state={state!} locale={locale} />}
      {merge && !wrong && <Files id={merge.change_set} locale={locale} />}
      {merge?.rule && state === "done" && <Rule text={merge.rule} locale={locale} added={ruled.has(id)} onAdded={() => onRuled(id)} />}
      {error && <p role="alert" className="hv-tidy-error">{error}</p>}
      {!step.pending && (
        <span className="hv-tidy-acts">
          {step.actions.filter((a) => !a.href).map((a) => (
            <button key={a.id} type="button" className={`hv-looks-btn${a.kind === "primary" ? " hv-looks-main" : ""}`} disabled={busy} onClick={() => answer(a.id)}>{a.label}</button>
          ))}
          {wrong && <button type="button" className="hv-looks-btn" disabled={busy} onClick={cancel}>{tr(locale, "tidy.close")}</button>}
        </span>
      )}
    </div>
  );
}
