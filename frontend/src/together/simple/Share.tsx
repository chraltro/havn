import { useRef, useState } from "react";
import { copyText } from "../../clipboard";
import { dropLink } from "./keptLinks";
import { simple } from "../../simple/api";
import { InsideContext, useCopy } from "../../simple/context";
import ActionBar from "../../simple/parts/ActionBar";
import Button, { ButtonLink } from "../../simple/parts/Button";
import Heading from "../../simple/parts/Heading";
import LinkList from "./LinkList";
import Link from "../../simple/parts/Link";
import LoadState from "../../simple/parts/LoadState";
import Mark from "../../simple/parts/Mark";
import QrCode from "../../simple/parts/QrCode";
import { canSend, hand, makeLink } from "./ShowSomebody";
import SharedBody from "./SharedBody";
import type { SentLink } from "../../simple/types";
import { useLoad } from "../../simple/pages/useLoad";

const PAGES = { answer: "/simple/a/", dashboard: "/simple/d/", report: "/simple/reports/" };
/** So many hidden names are said; the rest are counted. */
const NAMED = 3;

/** Show something to a person without a login: what they get stands on the page before there is a link. */
export default function Share({ kind, about }: { kind: SentLink["kind"]; about: string }) {
  const { locale, t, why } = useCopy();
  const [names, setNames] = useState(false);
  const [time] = useState(() => new URLSearchParams(window.location.search).get("time"));
  const { data, setData, failure, reload } = useLoad(() => simple.shareCopy(kind, about, names, locale, time), [kind, about, names, locale, time]);
  const [to, setTo] = useState("");
  const [frozen, setFrozen] = useState(false);
  const [chosen, setDays] = useState<number | null>(null);
  const [made, setMade] = useState<{ url: string; id: string } | null>(null);
  const [copied, setCopied] = useState<"done" | "refused" | null>(null);
  const [busy, setBusy] = useState(false);
  const [asked, setAsked] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const field = useRef<HTMLInputElement>(null);
  const back = PAGES[kind] + encodeURIComponent(about) + (time ? `?time=${time}` : "");
  if (!data) return <LoadState failure={failure} retry={reload} />;

  const { sharing, hidden, written, links } = data;
  const days = chosen ?? (sharing.days.includes(30) ? 30 : sharing.days[0]);
  const make = async () => {
    setBusy(true);
    setProblem(null);
    try {
      const link = await makeLink(kind, about, days, names, time, { sent_to: to.trim(), frozen });
      setMade(link);
      setCopied(null);
      // One press is enough where the phone or the browser lets it be.
      if ((await hand(data.title, link.url)) === "copied") setCopied("done");
      await reload();
    } catch (e) {
      setProblem(why(e));
    } finally {
      setBusy(false);
    }
  };
  const ask = async () => {
    setBusy(true);
    setProblem(null);
    try {
      await simple.askToShare(kind, about, locale);
      setAsked(true);
    } catch (e) {
      setProblem(why(e));
    } finally {
      setBusy(false);
    }
  };
  const copy = async () => setCopied((await copyText(made!.url, field.current)) ? "done" : "refused");
  const send = () => navigator.share({ title: data.title, url: made!.url }).catch(() => {});
  const list = (all: string[]) => {
    const first = all.slice(0, NAMED).join(", ");
    return all.length > NAMED ? t("share.and_more", { names: first, more: all.length - NAMED }) : first;
  };
  return (
    <div className="sv-page sv-share">
      <Heading name={t("share.of", { title: data.title })} />
      {!sharing.enabled ? (
        <p className="sv-lead">{t("share.off")}</p>
      ) : !data.may ? (
        <p className="sv-lead" role="status">
          {asked ? t("share.asked") : data.administrators ? t("share.ask", { names: data.administrators }) : t("share.ask_unnamed")}
        </p>
      ) : made ? (
        <section className="sv-panel sv-made">
          <p role="status">{t("share.new")}</p>
          <div className="sv-inline">
            <div className="sv-field">
              <label htmlFor="sv-share-new" className="sv-sr">
                {t("share.new_label")}
              </label>
              <input id="sv-share-new" ref={field} readOnly value={made.url} onFocus={(e) => e.target.select()} />
            </div>
            <Button onClick={copy}>{t(copied === "done" ? "share.copied" : copied === "refused" ? "settings.copy_refused" : "share.copy")}</Button>
          </div>
          <QrCode text={made.url} label={t("share.qr")} />
          <p className="sv-small">{t("share.qr_text")}</p>
        </section>
      ) : (
        <section className="sv-panel">
          <p>{t("share.open")}</p>
          {(hidden.length > 0 || names) && (
            <label className="sv-option">
              <input type="checkbox" checked={names} disabled={busy} onChange={(e) => setNames(e.target.checked)} />
              <span className="sv-option-name">{t("share.names")}</span>
              <span className="sv-option-text">{names ? t("share.names_on") : t("share.names_off", { names: list(hidden) })}</span>
            </label>
          )}
          {written.length > 0 && (
            <div className="sv-line sv-note">
              <Mark tone="warn" />
              <span>
                {t("share.written", { names: list([...new Set(written.flatMap((w) => w.names))]) })}
                {written.map((w) => (
                  <span key={w.text} className="sv-small sv-below sv-typed-in">
                    «{w.text.length > 160 ? `${w.text.slice(0, 160)}…` : w.text}»
                  </span>
                ))}
              </span>
            </div>
          )}
          <div className="sv-field">
            <label htmlFor="sv-share-to">{t("share.to")}</label>
            <p className="sv-small" id="sv-share-to-hint">
              {t("share.to_hint")}
            </p>
            <input id="sv-share-to" value={to} maxLength={80} disabled={busy} autoComplete="off" aria-describedby="sv-share-to-hint" onChange={(e) => setTo(e.target.value)} />
          </div>
          {kind !== "report" && (
            <label className="sv-option">
              <input type="checkbox" checked={frozen} disabled={busy} onChange={(e) => setFrozen(e.target.checked)} />
              <span className="sv-option-name">{t("share.freeze")}</span>
              <span className="sv-option-text">{t("share.freeze_text")}</span>
            </label>
          )}
          <div className="sv-field">
            <label htmlFor="sv-share-days">{t("share.days")}</label>
            <select id="sv-share-days" value={days} disabled={busy} onChange={(e) => setDays(+e.target.value)}>
              {sharing.days.map((d) => (
                <option key={d} value={d}>
                  {t("share.day_count", { days: d })}
                </option>
              ))}
            </select>
          </div>
        </section>
      )}
      {links.length > 0 && (
        <section className="sv-section">
          <h2>{t("share.links")}</h2>
          <LinkList
            links={links}
            onChange={(gone) => {
              if (gone === made?.id) setMade(null);
              dropLink(gone);
              setData((now) => now && { ...now, links: now.links.filter((x) => x.id !== gone) });
            }}
          />
          <p>
            <Link className="sv-textlink" href="/simple/links">
              {t("links.all")}
            </Link>
          </p>
        </section>
      )}
      {sharing.enabled && !made && (
        <section className="sv-section">
          <h2>{t("share.copy_title")}</h2>
          <div className="sv-inside" inert>
            <InsideContext.Provider value>
              <SharedBody page={data.copy.kind === "report" ? data.copy : { ...data.copy, kept_from: frozen ? new Date().toISOString() : null }} />
            </InsideContext.Provider>
          </div>
        </section>
      )}
      <ActionBar note={problem ?? undefined}>
        <ButtonLink kind={asked ? "primary" : "secondary"} href={back}>
          {t(made ? "dash.done" : "share.back")}
        </ButtonLink>
        {sharing.enabled && !made && !asked && (
          <Button kind="primary" disabled={busy} onClick={data.may ? make : ask}>
            {t(data.may ? "share.create" : "share.ask_button")}
          </Button>
        )}
        {made && canSend() && (
          <Button kind="primary" onClick={send}>
            {t("share.send")}
          </Button>
        )}
      </ActionBar>
    </div>
  );
}
