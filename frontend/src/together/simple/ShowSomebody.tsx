import { useEffect, useState, type ReactNode } from "react";
import { copyText } from "../../clipboard";
import { simple } from "../../simple/api";
import { useCopy } from "../../simple/context";
import { dateText } from "../../simple/format";
import { keepLink, linkFor, linkOf, OWN_LOOK } from "./keptLinks";
import { navigate } from "../../simple/route";
import type { SentLink } from "../../simple/types";
import Button from "../../simple/parts/Button";
import Link from "../../simple/parts/Link";

const DAY = 86_400_000;

export interface Made {
  id: string;
  url: string;
  until: string;
}

/** A link as somebody without a login gets it, kept in this browser. */
export async function makeLink(kind: SentLink["kind"], about: string, days: number, names: boolean, time?: string | null, own?: { sent_to: string; frozen: boolean }): Promise<Made> {
  const got = await simple.share(kind, about, days, names, time, own);
  const made = { id: got.id ?? got.link?.id ?? "", url: got.url ?? window.location.origin + got.path, until: new Date(Date.now() + days * DAY).toISOString() };
  keepLink({ ...made, of: linkOf(kind, about, time), names, ...(own?.sent_to || own?.frozen ? { own: true } : {}) });
  return made;
}

/** Whether the phone has a way of its own to send something. */
export const canSend = () => typeof navigator !== "undefined" && "share" in navigator;

/** The phone's own way to send, else a copy. "asks" is when the phone wants a new press first. */
export async function hand(title: string, url: string): Promise<"sent" | "copied" | "asks"> {
  if (canSend()) {
    try {
      await navigator.share({ title, url });
      return "sent";
    } catch (e) {
      // Closed without sending: the link is there still.
      return (e as DOMException)?.name === "AbortError" ? "sent" : "asks";
    }
  }
  return (await copyText(url)) ? "copied" : "asks";
}

interface Props {
  kind: SentLink["kind"];
  about: string;
  title: string;
  /** The stretch of time it is shown for here, when that is not its own. */
  time?: string | null;
  disabled?: boolean;
  /** Something else on the page is the next thing to do. */
  quiet?: boolean;
  /** Beside other words, on a page that is there for something else. */
  as?: "link";
  /** What happened, for the line above the bar's buttons. */
  say: (note: ReactNode) => void;
}

/**
 * One press says who will see it and until when, and the next makes the link and opens the phone's own way of sending
 * it. Where there is something to decide first, such as names that would be hidden, or somebody else has to make it,
 * the page for that opens.
 */
export default function ShowSomebody({ kind, about, title, time, disabled, quiet, as, say }: Props) {
  const { locale, t, why } = useCopy();
  const [busy, setBusy] = useState(false);
  // "Send" is then the green one.
  const [toSend, setToSend] = useState(false);
  const page = `/simple/share?${kind}=${encodeURIComponent(about)}${time ? `&time=${time}` : ""}`;
  // What was said of it was about the time the page was shown for then.
  useEffect(() => setToSend(false), [time, about]);
  const tell = (link: Made, how: "sent" | "copied" | "asks") => {
    setToSend(how !== "copied");
    const again = async () => tell(link, await hand(title, link.url));
    say(
      <span className="sv-shown">
        <span role="status">{t(how === "copied" ? "show.copied" : "show.ready", { date: dateText(locale, link.until) })}</span>
        {how !== "copied" && (
          <Button small kind="primary" onClick={again}>
            {t(canSend() ? "share.send" : "share.copy")}
          </Button>
        )}
        <a className="sv-textlink" href={link.url + OWN_LOOK} target="_blank" rel="noreferrer">
          {t("show.look")}
        </a>
        <Link className="sv-textlink" href={page}>
          {t("show.choose")}
        </Link>
      </span>,
    );
  };
  const make = async (days: number) => {
    try {
      const link = await makeLink(kind, about, days, false, time);
      tell(link, await hand(title, link.url));
    } catch (e) {
      say(why(e));
    }
  };
  const press = async () => {
    say(null);
    const kept = linkFor(linkOf(kind, about, time));
    if (kept) return tell(kept, await hand(title, kept.url));
    setBusy(true);
    try {
      const { may, sharing, hidden, written } = await simple.shareCopy(kind, about, false, locale, time);
      if (!may || !sharing.enabled || hidden.length || written.length) return navigate(page);
      const days = sharing.days.includes(30) ? 30 : sharing.days[0];
      setToSend(true);
      say(
        <span className="sv-shown">
          <span role="status">{t("show.who", { date: dateText(locale, new Date(Date.now() + days * DAY).toISOString()) })}</span>
          <Button small kind="primary" onClick={() => make(days)}>
            {t(canSend() ? "show.send" : "show.copy")}
          </Button>
          <Link className="sv-textlink" href={page}>
            {t("show.choose")}
          </Link>
        </span>,
      );
    } catch (e) {
      say(why(e));
    } finally {
      setBusy(false);
    }
  };
  if (as === "link")
    return (
      <button type="button" className="sv-textlink sv-small" disabled={disabled || busy} onClick={press}>
        {t("show.show")}
      </button>
    );
  return (
    <Button kind={quiet || toSend ? "secondary" : "primary"} disabled={disabled || busy} onClick={press}>
      {t("show.show")}
    </Button>
  );
}
