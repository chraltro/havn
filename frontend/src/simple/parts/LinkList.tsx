import { useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { dateText } from "../format";
import type { SentLink } from "../types";
import Button from "./Button";
import Link from "./Link";

const PAGES = { answer: "/simple/a/", dashboard: "/simple/d/", report: "/simple/reports/" };

/** Links that work, each with a way to take it back. `named` says what each is to. */
export default function LinkList({ links, named, onChange }: { links: SentLink[]; named?: boolean; onChange: (gone: string) => Promise<void> | void }) {
  const { locale, t, why } = useCopy();
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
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
        {links.map((link) => (
          <li key={link.id}>
            <span>
              {named ? <Link href={PAGES[link.kind] + encodeURIComponent(link.about)}>{link.title}</Link> : t("share.link", { hint: link.token_hint })}
              <span className="sv-small sv-below">
                {link.expires_at
                  ? t("share.active", { date: dateText(locale, link.expires_at), count: link.view_count })
                  : t("share.active_always", { count: link.view_count })}{" "}
                {t(link.names ? "share.with_names" : "share.without_names")}
              </span>
            </span>
            {link.can_revoke && (
              <Button small disabled={busy !== null} aria-label={t("share.revoke_named", { hint: link.token_hint })} onClick={() => revoke(link)}>
                {t("share.revoke")}
              </Button>
            )}
          </li>
        ))}
      </ul>
      {problem && (
        <p className="sv-field-error" role="alert">
          {problem}
        </p>
      )}
    </>
  );
}
