import { useEffect, useState, type ReactNode } from "react";
import { useMe } from "../../AuthContext";
import { simple } from "../api";
import { useCopy, useEngineerLink } from "../context";
import type { Morning as Data } from "../types";
import ActionBar from "./ActionBar";
import Button from "./Button";
import Disclosure from "./Disclosure";
import Link from "./Link";

/** The answer by e-mail every morning: where to, or that it is on, or who can set e-mail up here. */
export default function Morning({ slug, close }: { slug: string; close: (said?: ReactNode) => void }) {
  const { locale, t, why } = useCopy();
  const engineer = useEngineerLink();
  const admin = useMe()?.role === "admin";
  const [data, setData] = useState<Data | null>(null);
  const [to, setTo] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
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
      <ActionBar
        left={
          <div className="sv-morning">
            <p>{t("morning.none")}</p>
            {admin && engineer && (
              <Disclosure label={t("auto.wake")}>
                <p className="sv-small">
                  {t("morning.none_how")} <code>reports.smtp</code> {t("morning.none_where")} <code>project.yml</code>
                </p>
              </Disclosure>
            )}
          </div>
        }
      >
        {shut}
      </ActionBar>
    );
  if (data.on)
    return (
      <ActionBar note={problem ?? undefined} left={<p className="sv-morning">{t(data.on.problem ? "morning.on_failed" : "morning.on", { to: data.on.to })}</p>}>
        <Button disabled={busy} onClick={stop}>
          {t("morning.stop")}
        </Button>
        {shut}
      </ActionBar>
    );
  return (
    <ActionBar
      note={problem ?? undefined}
      left={
        <form
          className="sv-morning"
          onSubmit={(e) => {
            e.preventDefault();
            save();
          }}
        >
          <label>
            {t("morning.to")}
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
      <Button kind="primary" disabled={busy || !to.includes("@")} onClick={save}>
        {t(busy ? "state.sending" : "morning.send")}
      </Button>
    </ActionBar>
  );
}

/** What comes by e-mail in the morning, and how to stop it, for the settings. */
export function MorningList() {
  const { t, why } = useCopy();
  const [mail, setMail] = useState<{ slug: string; title: string; to: string; problem?: string | null }[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    simple.mornings().then((got) => setMail(got.mail ?? []), () => {});
  }, []);
  const stop = async (slug: string) => {
    try {
      await simple.stopMorning(slug);
      setMail((now) => now.filter((m) => m.slug !== slug));
    } catch (e) {
      setProblem(why(e));
    }
  };
  return (
    <section className="sv-section">
      <h2>{t("morning.title")}</h2>
      {!mail.length && <p className="sv-small">{t("morning.how")}</p>}
      {mail.length > 0 && (
        <ul className="sv-rows">
          {mail.map((m) => (
            <li key={m.slug}>
              <span>
                <Link className="sv-textlink" href={`/simple/a/${encodeURIComponent(m.slug)}`}>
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
      {problem && <p role="alert">{problem}</p>}
    </section>
  );
}
