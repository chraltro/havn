import { useCallback, useEffect, useState } from "react";
import { request } from "../api";
import { clockText } from "../timeAgo";
import Waiting from "../Waiting";
import { $f, $t } from "../words";
import "./why.css";

interface Thread {
  id: string;
  about: string;
  user: string | null;
  asked: string | null;
  last: string;
  entries: number;
  failed: number;
}
interface Log {
  threads: Thread[];
  days: number;
  in_server_log: boolean;
}
interface Entry {
  at: string;
  kind: "asked" | "thought" | "decided" | "did" | "failed";
  what: string;
  why?: string;
  text?: string;
  more?: Record<string, unknown>;
}

const kindName = (kind: Entry["kind"]) => ({
  asked: $t("Asked"), thought: $t("Thought"), decided: $t("Decided"), did: $t("Did"), failed: $t("Failed"),
})[kind];
const about = (kind: string) => ({
  new_question: $t("A question"), new_dashboard: $t("A dashboard"), ask: $t("The Ask page"), agent: $t("The agent"),
  new_source: $t("A connection"), ask_about: $t("A question about an answer"), tidy_models: $t("Tidying models"),
}[kind] ?? kind.split("_").join(" "));

/** All of it as text, to give to somebody or to a language model. */
export function asText(entries: Entry[]): string {
  return entries.map((e) => [
    `${clockText(e.at, true)} ${e.kind}: ${e.what}${e.why ? ` (${e.why})` : ""}`,
    e.text, e.more && JSON.stringify(e.more, null, 2),
  ].filter(Boolean).join("\n")).join("\n\n");
}

function Step({ entry }: { entry: Entry }) {
  const more = entry.more && JSON.stringify(entry.more, null, 2);
  // What a person wrote is short and is the point of the line. The rest is opened when it is wanted.
  const open = entry.kind === "asked" && entry.text;
  return (
    <li data-kind={entry.kind}>
      <time dateTime={entry.at}>{clockText(entry.at, true).slice(11)}</time>
      <div>
        <p><b>{kindName(entry.kind)}</b> {entry.what}</p>
        {entry.why && <p className="hv-why-soft">{entry.why}</p>}
        {open && <p className="hv-why-said">{entry.text}</p>}
        {((entry.text && !open) || (more && more !== "{}")) && (
          <details>
            <summary>{entry.kind === "thought" ? $t("Read the thinking") : $t("Show the details")}</summary>
            <pre>{[open ? null : entry.text, more].filter(Boolean).join("\n\n")}</pre>
          </details>
        )}
      </div>
    </li>
  );
}

function One({ thread, onBack }: { thread: Thread; onBack: () => void }) {
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const [failed, setFailed] = useState("");
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    let here = true;
    request<{ entries: Entry[] }>(`/why/${encodeURIComponent(thread.id)}`)
      .then((r) => { if (here) setEntries(r.entries); }, (e: Error) => { if (here) setFailed(e.message); });
    return () => { here = false; };
  }, [thread.id]);
  const copy = async () => {
    await navigator.clipboard.writeText(asText(entries ?? []));
    setCopied(true);
  };
  return (
    <>
      <div className="hv-why-acts">
        <button type="button" className="hv-looks-btn" onClick={onBack}>{$t("Back to the list")}</button>
        {entries && <button type="button" className="hv-looks-btn" onClick={copy}>{copied ? $t("Copied") : $t("Copy everything")}</button>}
      </div>
      <h3>{thread.asked ?? about(thread.about)}</h3>
      {failed && <p role="alert" className="hv-why-failed">{failed}</p>}
      {!entries && !failed && <Waiting />}
      {entries && <ol className="hv-why-steps">{entries.map((e, i) => <Step key={i} entry={e} />)}</ol>}
    </>
  );
}

/** What havn did and why: each thing somebody started, and under it what was asked, thought, decided and done. */
export default function WhyPanel() {
  const [data, setData] = useState<Log | null>(null);
  const [failed, setFailed] = useState("");
  const [shown, setShown] = useState<Thread | null>(null);
  const load = useCallback(() => {
    setFailed("");
    request<Log>("/why").then(setData, (e: Error) => setFailed(e.message));
  }, []);
  useEffect(load, [load]);
  const tell = (on: boolean) => request<{ in_server_log: boolean }>("/why/server-log", {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ on }),
  }).then((r) => setData((d) => d && { ...d, ...r }), (e: Error) => setFailed(e.message));
  if (shown) return <div className="hv-why"><One thread={shown} onBack={() => { setShown(null); load(); }} /></div>;
  return (
    <div className="hv-why">
      <p className="hv-why-soft">{$f("What was asked, what the language model thought in its own summary, and what was done. Kept for {0} days, and only administrators see it.", [data?.days ?? 30])}</p>
      {data && (
        <label className="hv-why-tell">
          <input type="checkbox" checked={data.in_server_log} onChange={(e) => tell(e.target.checked)} />
          <span>{$t("Also write questions, thinking and answers to the server's log")}<small>{$t("Whoever looks after the server can then read them.")}</small></span>
        </label>
      )}
      {failed && <p role="alert" className="hv-why-failed">{failed} <button type="button" className="hv-looks-btn" onClick={load}>{$t("Try again")}</button></p>}
      {!data && !failed && <Waiting />}
      {data && !data.threads.length && <p>{$t("Nothing yet. It fills up as soon as somebody asks for something.")}</p>}
      {data && data.threads.length > 0 && (
        <ul className="hv-why-list">
          {data.threads.map((x) => (
            <li key={x.id}>
              <button type="button" onClick={() => setShown(x)}>
                <span>{x.asked ?? about(x.about)}</span>
                <small>
                  {clockText(x.last)}{x.user && `, ${x.user}`}
                  {x.failed > 0 && <span className="hv-why-failed">{$f("{0} {0|thing|things} failed", [x.failed])}</span>}
                </small>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
