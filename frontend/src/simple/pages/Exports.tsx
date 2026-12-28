import { useCopy } from "../context";
import { moment } from "../format";
import { simple } from "../api";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import Heading from "../parts/Heading";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import type { ExportCard, ExportList } from "../types";
import { pageKey } from "../seen";
import { useLoad } from "./useLoad";
import { useStart } from "./useStart";

/** One line on how an export stands: running, when it last ran and how that went, and how often it runs. */
export function useStanding() {
  const { locale, t } = useCopy();
  return (e: Pick<ExportCard, "running" | "last_run">, schedule: string | null) => {
    const often = t(schedule ? (`exports.often_${schedule}` as "exports.often_daily") : "exports.often_other");
    if (e.running) return t("exports.running");
    if (!e.last_run) return `${t("exports.never")} ${often}`;
    const when = moment(locale, e.last_run.at);
    return `${t(e.last_run.status === "success" ? "exports.last_ok" : "exports.last_failed", { when })} ${often}`;
  };
}

export default function Exports() {
  const { locale, t } = useCopy();
  const { data, failure, reload } = useLoad<ExportList>(() => simple.exports(), [locale], () => pageKey("exports", locale));
  const { start, starting, problem } = useStart(null);
  const standing = useStanding();
  if (!data) return <LoadState failure={failure} retry={reload} />;
  const { make } = data.can;
  return (
    <div className="sv-page">
      <Heading name={t("exports.title")} />
      <p className="sv-lead">{t("exports.text")}</p>
      {data.exports.length ? (
        <ul className="sv-rows sv-options">
          {data.exports.map((e) => (
            <li key={e.name}>
              <Link className="sv-option" href={`/simple/exports/${encodeURIComponent(e.name)}`}>
                <span className="sv-option-name">{e.title}</span>
                <span className="sv-option-text">{standing(e, e.schedule)}</span>
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <p>{t(make ? "exports.none" : "exports.none_yet")}</p>
      )}
      <ActionBar note={problem ?? undefined}>
        <ButtonLink kind={make ? "secondary" : "primary"} href="/simple">
          {t("action.home")}
        </ButtonLink>
        {make && (
          <Button kind="primary" disabled={starting} onClick={() => start("new_export")}>
            {t("exports.new")}
          </Button>
        )}
      </ActionBar>
    </div>
  );
}
