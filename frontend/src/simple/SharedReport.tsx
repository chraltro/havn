import { useCallback, useEffect, useState } from "react";
import { BarContext, LocaleContext, useCopy } from "./context";
import { dateText } from "./format";
import ActionBar from "./parts/ActionBar";
import Button from "./parts/Button";
import Heading from "./parts/Heading";
import ReportBody from "./parts/ReportBody";
import type { StringId } from "./strings";
import type { Locale, SharedReportData } from "./types";
import "./simple.css";

const REFUSED: Record<number, { title: StringId; text?: StringId; again?: boolean }> = {
  403: { title: "shared.off" },
  404: { title: "shared.missing", text: "shared.missing_text" },
  410: { title: "shared.gone", text: "shared.gone_text" },
  429: { title: "shared.busy", text: "shared.busy_text", again: true },
};
const FAILED = { title: "state.load_failed_title", text: "state.load_failed", again: true } as const;

function Refused({ status, retry }: { status: number; retry: () => void }) {
  const { t } = useCopy();
  const said = REFUSED[status] ?? FAILED;
  return (
    <div className="sv-page">
      <Heading name={t(said.title)} />
      {said.text && <p className="sv-lead">{t(said.text)}</p>}
      {said.again && (
        <ActionBar>
          <Button kind="primary" onClick={retry}>
            {t("action.retry")}
          </Button>
        </ActionBar>
      )}
    </div>
  );
}

function Report({ report }: { report: SharedReportData }) {
  const { locale, t } = useCopy();
  return (
    <div className="sv-page">
      <ReportBody report={report} ready />
      <ActionBar left={<span>{t("shared.until", { date: dateText(locale, report.expires_at) })}</span>}>
        <Button kind="primary" onClick={() => window.print()}>
          {t("report.print")}
        </Button>
      </ActionBar>
    </div>
  );
}

/**
 * What a share link opens: the prepared report and nothing around it. It is
 * light in every theme, and it asks without the reader's login, which has no
 * bearing on what the link shows.
 */
export default function SharedReport({ shareKey }: { shareKey: string }) {
  const [report, setReport] = useState<SharedReportData | null>(null);
  const [refused, setRefused] = useState<number | null>(null);
  const [bar, setBar] = useState<HTMLElement | null>(null);
  const load = useCallback(() => {
    setRefused(null);
    fetch(`/api/simple/shared/${encodeURIComponent(shareKey)}`, { credentials: "omit", cache: "no-store" }).then(
      async (res) => (res.ok ? setReport(await res.json()) : setRefused(res.status)),
      () => setRefused(0),
    );
  }, [shareKey]);
  useEffect(load, [load]);

  // The report's own language, once there is one; until then the browser's.
  const locale: Locale = report?.locale ?? (/^(nb|nn|no|da|sv)\b/i.test(navigator.language) ? "nb" : "en");
  useEffect(() => {
    const root = document.documentElement;
    root.classList.add("sv-root", "sv-paper");
    root.lang = locale;
    return () => root.classList.remove("sv-root", "sv-paper");
  }, [locale]);

  return (
    <LocaleContext.Provider value={locale}>
      <div className="sv sv-shared">
        <BarContext.Provider value={bar}>
          <main>{bar && (report ? <Report report={report} /> : refused !== null && <Refused status={refused} retry={load} />)}</main>
        </BarContext.Provider>
        <div className="sv-bar" ref={setBar} />
      </div>
    </LocaleContext.Provider>
  );
}
