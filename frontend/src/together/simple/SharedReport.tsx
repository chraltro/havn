import { useCallback, useEffect, useState } from "react";
import Waiting from "../../Waiting";
import { useAgain } from "../../simple/useAgain";
import { BarContext, LocaleContext, useCopy } from "../../simple/context";
import { useCopiedNumbers } from "../../simple/copiedNumbers";
import { useCellSum } from "../../table/cellSum";
import { dateText } from "../../simple/format";
import { OWN_LOOK } from "./keptLinks";
import ActionBar from "../../simple/parts/ActionBar";
import Button from "../../simple/parts/Button";
import Heading from "../../simple/parts/Heading";
import type { Shared } from "../../simple/shared";
import SharedBody from "./SharedBody";
import { tr, type StringId } from "../../simple/strings";
import { useTextSizes, useZoom } from "../../simple/textSize";
import type { Locale } from "../../simple/types";
import "../../simple/simple.css";

const REFUSED: Record<number, { title: StringId; text?: StringId; again?: boolean }> = {
  403: { title: "shared.off" },
  404: { title: "shared.missing", text: "shared.missing_text" },
  410: { title: "shared.gone", text: "shared.gone_text" },
  429: { title: "shared.busy", text: "shared.busy_text", again: true },
};
/** The reader's own language. A report has one of its own. */
const OWN: Locale = /^(nb|nn|no|da|sv)\b/i.test(navigator.language) ? "nb" : "en";
const FAILED = { title: "state.load_failed_title", text: "state.load_failed", again: true } as const;

function Refused({ status, by, retry }: { status: number; by: string | null; retry: () => void }) {
  const { t } = useCopy();
  if (status === 410 && by)
    return (
      <div className="sv-page">
        <Heading name={t("shared.taken")} />
        <p className="sv-lead">{t("shared.taken_text", { by })}</p>
      </div>
    );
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

/** What the link shows, with what was taken out of it said in plain words. */
type Opened = Shared & { locale: Locale; expires_at: string | null; starred: boolean };

function Page({ page, file }: { page: Opened; file: string }) {
  const { locale, t } = useCopy();
  return (
    <div className="sv-page">
      <SharedBody page={page} />
      {page.starred && <p className="sv-small sv-starred">{t("shared.starred")}</p>}
      {/* The numbers are what the reader came for: what can be done with them stands after them, and not over them. */}
      <div className="sv-shared-end sv-noprint">
        {page.expires_at && <span className="sv-small">{t("shared.until", { date: dateText(locale, page.expires_at) })}</span>}
        {page.kind === "report" && (
          <a className="sv-btn sv-btn-secondary" href={file} download>
            {t("report.excel")}
          </a>
        )}
        <Button onClick={() => window.print()}>{t("report.print")}</Button>
      </div>
    </div>
  );
}

/**
 * What a link opens: the answer, the dashboard or the prepared report, and nothing around it. It is
 * light in every theme, and it asks without the reader's login, which has no
 * bearing on what the link shows.
 */
export default function SharedReport({ shareKey }: { shareKey: string }) {
  const [report, setReport] = useState<Opened | null>(null);
  const [refused, setRefused] = useState<number | null>(null);
  /** Who took the link back. */
  const [by, setBy] = useState<string | null>(null);
  const [bar, setBar] = useState<HTMLElement | null>(null);
  const [own] = useState(() => window.location.hash === OWN_LOOK);
  // The address is one to copy from, and what is copied is for somebody else.
  useEffect(() => {
    if (own) window.history.replaceState(window.history.state, "", window.location.pathname);
  }, [own]);
  const load = useCallback(() => {
    fetch(`/api/simple/shared/${encodeURIComponent(shareKey)}?locale=${OWN}${own ? "&own=true" : ""}`, { credentials: "omit", cache: "no-store" }).then(
      async (res) => {
        const got = await res.json().catch(() => null);
        if (res.ok) setReport(got);
        else setBy(got?.detail?.by ?? null);
        setRefused(res.ok ? null : res.status);
      },
      () => setRefused(0),
    );
  }, [shareKey, own]);
  useEffect(load, [load]);
  // Out of reach: it opens by itself when the network is back.
  useAgain(refused === 0 || (refused ?? 0) >= 500, load);

  useTextSizes();
  useZoom();
  useCopiedNumbers();
  useCellSum();

  // The report's own language, once there is one; until then the browser's.
  const locale: Locale = report?.locale ?? OWN;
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
          <main>{bar && (report ? <Page page={report} file={`/api/simple/shared/${encodeURIComponent(shareKey)}/excel`} /> : refused === null ? <Waiting label={tr(locale, "state.loading")} lines={6} /> : <Refused status={refused} by={by} retry={load} />)}</main>
        </BarContext.Provider>
        <div className="sv-bar" ref={setBar} />
      </div>
    </LocaleContext.Provider>
  );
}
