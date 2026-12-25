import { useRef, useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { dateText } from "../format";
import type { Report } from "../types";
import Button from "./Button";
import Mark from "./Mark";

export const SHARE_ID = "sv-share";

/** Make a link to the prepared report, and take back one that was made. */
export default function ReportShare({ report, onChange }: { report: Report; onChange: () => Promise<void> }) {
  const { locale, t } = useCopy();
  const { sharing, links } = report;
  const [days, setDays] = useState(sharing.days.includes(30) ? 30 : sharing.days[0]);
  const [made, setMade] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const field = useRef<HTMLInputElement>(null);

  const run = async (what: () => Promise<unknown>) => {
    setBusy(true);
    setProblem(null);
    try {
      await what();
      await onChange();
    } catch (e) {
      setProblem((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const create = () =>
    run(async () => {
      const got = await simple.shareReport(report.id, days);
      setMade(got.url ?? window.location.origin + got.path);
      setCopied(false);
    });
  const copy = async () => {
    // Without a secure page there is no clipboard; the text is then selected for the reader's own keys.
    field.current?.select();
    await navigator.clipboard?.writeText(made!).then(() => setCopied(true), () => {});
  };
  const revoke = (id: string, hint: string) =>
    run(async () => {
      await simple.revokeLink(report.id, id);
      if (made?.endsWith(hint)) setMade(null);
    });

  return (
    <section className="sv-section sv-noprint">
      <h2 id={SHARE_ID} tabIndex={-1}>
        {t("share.title")}
      </h2>
      {sharing.enabled ? (
        <>
          <p>{t("share.text")}</p>
          <div className="sv-inline">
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
            <Button disabled={busy} onClick={create}>
              {t("share.create")}
            </Button>
          </div>
        </>
      ) : (
        <p>{t("share.off")}</p>
      )}
      {made && (
        <div className="sv-made">
          <p role="status">{t("share.new")}</p>
          <div className="sv-inline">
            <div className="sv-field">
              <label htmlFor="sv-share-new" className="sv-sr">
                {t("share.new_label")}
              </label>
              <input id="sv-share-new" ref={field} readOnly value={made} onFocus={(e) => e.target.select()} />
            </div>
            <Button onClick={copy}>{t(copied ? "share.copied" : "share.copy")}</Button>
          </div>
        </div>
      )}
      {problem && (
        <p className="sv-field-error" role="alert">
          {problem}
        </p>
      )}
      {links.length > 0 && (
        <>
          <h3 className="sv-links-title">{t("share.links")}</h3>
          <ul className="sv-rows sv-open">
            {links.map((link) => (
              <li key={link.id}>
                <span className="sv-line">
                  <Mark tone={link.status === "active" ? "pass" : "wait"} />
                  <span>
                    {t("share.link", { hint: link.token_hint })}
                    <span className="sv-small sv-below">
                      {t(`share.${link.status}`, { date: dateText(locale, link.expires_at), count: link.view_count })}
                    </span>
                  </span>
                </span>
                {link.status === "active" && (
                  <Button small disabled={busy} aria-label={t("share.revoke_named", { hint: link.token_hint })} onClick={() => revoke(link.id, link.token_hint)}>
                    {t("share.revoke")}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
