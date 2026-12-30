import { useCopy } from "../../simple/context";
import type { Report } from "../../simple/types";
import { ButtonLink } from "../../simple/parts/Button";
import LinkList from "./LinkList";

/** The links to a prepared report, and the way to a new one. */
export default function ReportShare({ id, report, onChange }: { id: string; report: Report; onChange: () => Promise<void> }) {
  const { t } = useCopy();
  const { sharing } = report;
  const links = report.links
    .filter((link) => link.status === "active")
    .map((link) => ({ ...link, names: !!link.names, kind: "report" as const, about: report.id, title: report.title, can_revoke: true }));
  return (
    <section className="sv-section sv-noprint">
      <h2 id={id} tabIndex={-1}>
        {t("share.title")}
      </h2>
      <p>{t(sharing.enabled ? "share.text" : "share.off")}</p>
      {sharing.enabled && report.state === "ready" && (
        <ButtonLink href={`/simple/share?report=${encodeURIComponent(report.id)}`}>{t("share.create")}</ButtonLink>
      )}
      {links.length > 0 && (
        <>
          <h3 className="sv-links-title">{t("share.links")}</h3>
          <LinkList links={links} onChange={onChange} />
        </>
      )}
    </section>
  );
}
