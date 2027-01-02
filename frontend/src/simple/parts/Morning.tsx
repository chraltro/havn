import { useEffect, useState, type ReactNode } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { YESTERDAY, type Morning as Data } from "../types";
import ActionBar from "./ActionBar";
import Button, { ButtonLink } from "./Button";
import Disclosure from "./Disclosure";
import Link from "./Link";

/** The answer by e-mail every morning: where to, or that it is on, or who can set e-mail up here. */
export default function Morning({ slug, close }: { slug: string; close: (said?: ReactNode) => void }) {
  const { locale, t, why } = useCopy();
  const [data, setData] = useState<Data | null>(null);
  const [to, setTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  useEffect(() => {
    simple.morning(slug).then(
      (got) => {
        setData(got);
        setTo(got.last ?? "");
      },
      (e) => close(why(e)),
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug]);
  if (!data) return <ActionBar />;
  const save = async () => {
    setBusy(true);
    setProblem(null);
    try {
      const got = await simple.setMorning(slug, to.trim(), locale);
      close(t("morning.set", { to: got.on!.to }));
    } catch (e) {
      setProblem(why(e));
      setBusy(false);
    }
  };
  const now = async (address: string) => {
    setBusy(true);
    setProblem(null);
    setSaid(null);
    try {
      setSaid(t("morning.now_sent", { to: (await simple.morningNow(slug, address, locale)).to }));
    } catch (e) {
      setProblem(why(e));
    }
    setBusy(false);
  };
  const stop = async () => {
    setBusy(true);
    try {
      await simple.stopMorning(slug);
      close(t("morning.stopped"));
    } catch (e) {
      setProblem(why(e));
      setBusy(false);
    }
  };
  const shut = (
    <Button disabled={busy} onClick={() => close()}>
      {t("action.close")}
    </Button>
  );
  if (!data.mail)
    return (
      <ActionBar left={<p className="sv-morning">{t("morning.none")}</p>}>
        {shut}
        <ButtonLink kind="primary" href="/simple/mail">
          {t("morning.set_up")}
        </ButtonLink>
      </ActionBar>
    );
  if (data.on)
    return (
      <ActionBar note={problem ?? said ?? undefined} left={<p className="sv-morning">{t(data.on.problem ? "morning.on_failed" : "morning.on", { to: data.on.to })}</p>}>
        <Button kind="quiet" disabled={busy} onClick={stop}>
          {t("morning.stop")}
        </Button>
        <Button disabled={busy} onClick={() => now(data.on!.to)}>
          {t(busy ? "state.sending" : "morning.now")}
        </Button>
        {shut}
      </ActionBar>
    );
  return (
    <ActionBar
      note={problem ?? said ?? undefined}
      left={
        <form
          className="sv-morning"
          onSubmit={(e) => {
            e.preventDefault();
            save();
          }}
        >
          <label>
            {t(slug === YESTERDAY ? "morning.to_yesterday" : "morning.to")}
            <input type="email" name="email" autoComplete="email" autoFocus maxLength={254} value={to} disabled={busy} onChange={(e) => setTo(e.target.value)} />
          </label>
          {!data.by_itself && (
            <p className="sv-small">
              {t("morning.by_hand")}{" "}
              <Link className="sv-textlink" href="/simple/sources">
                {t("home.sources_link")}
              </Link>
            </p>
          )}
        </form>
      }
    >
      {shut}
      <Button disabled={busy || !to.includes("@")} onClick={() => now(to.trim())}>
        {t("morning.now")}
      </Button>
      <Button kind="primary" disabled={busy || !to.includes("@")} onClick={save}>
        {t(busy ? "state.sending" : "morning.send")}
      </Button>
    </ActionBar>
  );
}

/** What comes by e-mail in the morning, how to get yesterday's sales and how to stop it, for the settings. `manages` may set up the account it comes from. */
export function MorningList({ manages }: { manages?: boolean }) {
  const { t, why } = useCopy();
  const [mail, setMail] = useState<{ slug: string; title: string; to: string; problem?: string | null }[]>([]);
  const [can, setCan] = useState({ set_up: false, yesterday: false });
  const [adding, setAdding] = useState(false);
  const [note, setNote] = useState<ReactNode>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const read = () =>
    simple.mornings().then(
      (got) => {
        setMail(got.mail ?? []);
        setCan({ set_up: !!got.set_up, yesterday: !!got.yesterday });
      },
      () => {},
    );
  useEffect(() => {
    read();
  }, []);
  const stop = async (slug: string) => {
    try {
      await simple.stopMorning(slug);
      setMail((now) => now.filter((m) => m.slug !== slug));
    } catch (e) {
      setProblem(why(e));
    }
  };
  // Whoever gets none and cannot set it up has nothing to read here.
  if (!mail.length && !can.set_up && !manages) return null;
  const failed = mail.some((m) => m.problem);
  return (
    // One that could not be sent is not left for somebody to find.
    <Disclosure key={failed ? "failed" : "goes"} label={t("morning.title")} open={failed}>
      {!mail.length && can.set_up && <p className="sv-small">{t("morning.how")}</p>}
      {mail.length > 0 && (
        <ul className="sv-rows">
          {mail.map((m) => (
            <li key={m.slug}>
              <span>
                <Link className="sv-textlink" href={m.slug === YESTERDAY ? "/simple" : `/simple/a/${encodeURIComponent(m.slug)}`}>
                  {m.title}
                </Link>
                <span className="sv-small sv-below">{t(m.problem ? "morning.failed" : "morning.goes", { to: m.to })}</span>
              </span>
              <Button small kind="quiet" aria-label={t("morning.stop_named", { title: m.title })} onClick={() => stop(m.slug)}>
                {t("morning.stop")}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {can.set_up && can.yesterday && !mail.some((m) => m.slug === YESTERDAY) && (
        <p>
          <button type="button" className="sv-textlink" onClick={() => setAdding(true)}>
            {t("morning.yesterday")}
          </button>
        </p>
      )}
      {manages && (
        <p>
          <Link className="sv-textlink" href="/simple/mail">
            {t(can.set_up ? "mail.title" : "morning.set_up")}
          </Link>
        </p>
      )}
      {note && <p role="status">{note}</p>}
      {problem && <p role="alert">{problem}</p>}
      {adding && (
        <Morning
          slug={YESTERDAY}
          close={(said) => {
            setAdding(false);
            setNote(said ?? null);
            read();
          }}
        />
      )}
    </Disclosure>
  );
}
