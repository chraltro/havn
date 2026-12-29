import { useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { moment, span } from "../format";
import { saysPeriod } from "../parts/ReportBody";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import Heading from "../parts/Heading";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import { ScheduleText } from "../parts/ReportSchedule";
import type { ReportCard, ReportList } from "../types";
import { pageKey } from "../seen";
import { useLoad } from "./useLoad";

function useStateText(r: ReportCard) {
  const { locale, t } = useCopy();
  if (r.review) return t("reports.review");
  if (r.state === "ready") return t("reports.ready", { when: moment(locale, r.prepared_at!) });
  return r.prepared_at ? t("reports.changing", { when: moment(locale, r.prepared_at) }) : t("reports.draft");
}

function Row({ report }: { report: ReportCard }) {
  const { locale } = useCopy();
  const state = useStateText(report);
  return (
    <li>
      <Link className="sv-option" href={`/simple/reports/${encodeURIComponent(report.id)}`}>
        <span className="sv-option-name">
          {saysPeriod(locale, report) ? report.title : `${report.title}, ${span(locale, report.period)}`}
        </span>
        <span className="sv-option-text">
          {report.company}. {state}
        </span>
      </Link>
    </li>
  );
}

export default function Reports() {
  const { locale, t, why } = useCopy();
  const { data, failure, reload } = useLoad<ReportList>(() => simple.reports(), [locale], () => pageKey("reports", locale));
  const [problem, setProblem] = useState<string | null>(null);
  if (!data) return <LoadState failure={failure} retry={reload} />;

  const stop = async (id: string) => {
    setProblem(null);
    await simple.deleteSchedule(id).catch((e) => setProblem(why(e)));
    reload();
  };
  const { edit } = data.can;
  const canMake = edit && (data.has_answers || !!data.can.describe);
  return (
    <div className="sv-page">
      <Heading name={t("reports.title")} />
      <p className="sv-lead">{t("reports.text")}</p>
      {data.reports.length ? (
        <ul className="sv-rows sv-options">
          {data.reports.map((r) => (
            <Row key={r.id} report={r} />
          ))}
        </ul>
      ) : (
        <p>{t(!edit ? "reports.none_ready" : canMake ? "reports.none" : "reports.need_answer")}</p>
      )}
      {data.schedules.length > 0 && (
        <section className="sv-section">
          <h2>{t("reports.scheduled")}</h2>
          <ul className="sv-rows sv-open">
            {data.schedules.map((s) => (
              <li key={s.id}>
                <span>
                  {s.title}
                  <span className="sv-small sv-below">
                    <ScheduleText schedule={s} />
                  </span>
                </span>
                <Button small aria-label={t("auto.stop_named", { title: s.title })} onClick={() => stop(s.id)}>
                  {t("auto.stop")}
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}
      <ActionBar note={problem ?? undefined}>
        <ButtonLink kind={canMake ? "secondary" : "primary"} href="/simple">
          {t("action.home")}
        </ButtonLink>
        {canMake && (
          <ButtonLink kind="primary" href="/simple/reports/new">
            {t("reports.new")}
          </ButtonLink>
        )}
      </ActionBar>
    </div>
  );
}
