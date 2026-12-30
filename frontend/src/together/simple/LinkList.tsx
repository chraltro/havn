import { useState } from "react";
import { simple } from "../../simple/api";
import { useCopy } from "../../simple/context";
import { dateText, when } from "../../simple/format";
import { keptLink, OWN_LOOK } from "./keptLinks";
import type { SentLink } from "../../simple/types";
import Button from "../../simple/parts/Button";
import { canSend, hand } from "./ShowSomebody";
import Link from "../../simple/parts/Link";

export const PAGES = { answer: "/simple/a/", dashboard: "/simple/d/", report: "/simple/reports/" };

/** Links that work, each with a way to take it back. `named` says what each is to. */
export default function LinkList({ links, named, onChange }: { links: SentLink[]; named?: boolean; onChange: (gone: string) => Promise<void> | void }) {
  const { locale, t, why } = useCopy();
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  /** The link just copied. */
  const [copied, setCopied] = useState<string | null>(null);
  const again = async (link: SentLink, url: string) => setCopied((await hand(link.title, url)) === "copied" ? link.id : null);
  const revoke = async (link: SentLink) => {
    setBusy(link.id);
    setProblem(null);
    try {
      await simple.takeBackLink(link.kind, link.id);
      await onChange(link.id);
    } catch (e) {
      setProblem(why(e));
    } finally {
      setBusy(null);
    }
  };
  return (
    <>
      <ul className="sv-rows sv-open">
        {links.map((link) => {
          const kept = keptLink(link.id);
          return (
            <li key={link.id}>
              <span>
                {named ? <Link href={PAGES[link.kind] + encodeURIComponent(link.about)}>{link.title}</Link> : t("share.link", { hint: link.token_hint })}
                {link.sent_to && <span className="sv-below">{t("share.for", { who: link.sent_to })}</span>}
                <span className="sv-small sv-below">
                  {link.made_by && `${t("share.made", { who: link.made_by, date: dateText(locale, link.created_at) })} `}
                  {link.view_count && link.last_viewed_at ? t("share.opened", { count: link.view_count, when: when(locale, link.last_viewed_at) }) : t("share.never_opened")}{" "}
                  {link.expires_at ? t("share.works", { date: dateText(locale, link.expires_at) }) : t("share.works_always")}{" "}
                  {link.frozen && `${t("share.frozen", { date: dateText(locale, link.created_at) })} `}
                  {link.names && `${t("share.with_names")} `}
                  {kept ? (
                    <a className="sv-textlink" href={kept.url + OWN_LOOK} target="_blank" rel="noreferrer">
                      {t("show.look")}
                    </a>
                  ) : (
                    t("show.elsewhere")
                  )}
                </span>
              </span>
              {kept && (
                <Button small onClick={() => again(link, kept.url)}>
                  {t(copied === link.id ? "share.copied" : canSend() ? "share.send" : "share.copy")}
                </Button>
              )}
              {link.can_revoke && (
                <Button small disabled={busy !== null} aria-label={t("share.revoke_named", { hint: link.token_hint })} onClick={() => revoke(link)}>
                  {t("share.revoke")}
                </Button>
              )}
            </li>
          );
        })}
      </ul>
      {problem && (
        <p className="sv-field-error" role="alert">
          {problem}
        </p>
      )}
    </>
  );
}
