import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { simple, StatusError } from "../api";
import { LocaleContext, useCopy } from "../context";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import Mark from "../parts/Mark";
import ReportBody, { type Writer } from "../parts/ReportBody";
import ReportSchedule from "../parts/ReportSchedule";
import ReportShare, { SHARE_ID } from "../parts/ReportShare";
import { reducedMotion } from "../motion";
import { navigate } from "../route";
import type { Report as ReportData } from "../types";
import { useSaving } from "../useSaving";
import { useLoad } from "./useLoad";

export default function Report({ id }: { id: string }) {
  const { locale, t } = useCopy();
  const { data, setData, failure, reload } = useLoad<ReportData>(() => simple.report(id, locale), [id, locale]);
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const { change, flush, trouble } = useSaving((text) => simple.changeReport(id, text, locale));
  const write = useMemo<Writer>(
    () => ({ summary: (summary) => change({ summary }), comment: (slug, text) => change({ comments: { [slug]: text } }) }),
    [change],
  );

  const deleteLink = useRef<HTMLButtonElement>(null);
  const wasAsking = useRef(false);
  useEffect(() => {
    if (wasAsking.current && !asking) deleteLink.current?.focus();
    wasAsking.current = asking;
  }, [asking]);

  const act = useCallback(
    async (what: () => Promise<ReportData>) => {
      setBusy(true);
      setNote(null);
      try {
        setData(await what());
        window.scrollTo?.(0, 0);
      } catch (e) {
        if (!(e instanceof StatusError && e.status === 409)) return setNote((e as Error).message);
        // Either the figures moved or another window prepared it. The page shows which.
        await reload();
        setNote(t("report.figures_changed"));
      } finally {
        setBusy(false);
      }
    },
    [reload, setData, t],
  );

  if (!data) return <LoadState failure={failure} retry={reload} />;

  const draft = data.state === "draft";
  const { edit } = data.can;
  const prepare = async () => {
    setBusy(true);
    // Words that did not arrive would be missing from what is frozen.
    if (await flush()) await act(() => simple.prepareReport(id, data.digest!, locale));
    else setBusy(false);
  };
  const remove = async () => {
    setBusy(true);
    try {
      await simple.deleteReport(id);
      navigate("/simple/reports", { replace: true });
    } catch (e) {
      setNote((e as Error).message);
      setBusy(false);
    }
  };
  const toShare = () => {
    const h = document.getElementById(SHARE_ID);
    h?.focus({ preventScroll: true });
    h?.scrollIntoView?.({ block: "start", behavior: reducedMotion() ? "auto" : "smooth" });
  };
  const said = trouble ? t(trouble === "refused" ? "report.locked" : "report.unsaved") : note;

  return (
    <div className="sv-page">
      <LocaleContext.Provider value={data.locale}>
        <ReportBody key={`${data.state}${data.prepared_at}`} report={data} ready={!draft} write={draft ? write : undefined}>
          {draft && <p className="sv-small sv-noprint">{t("report.draft_text")}</p>}
          {data.newer_data && (
            <p className="sv-line sv-note sv-noprint">
              <Mark tone="warn" />
              <span>{t("report.newer")}</span>
            </p>
          )}
        </ReportBody>
      </LocaleContext.Provider>
      {edit && (!draft || data.links.length > 0) && <ReportShare report={data} onChange={reload} />}
      {data.can.schedule && <ReportSchedule report={data} onChange={reload} />}
      {asking ? (
        <ActionBar note={said ?? undefined} left={<span role="alert">{t("report.delete_ask")}</span>}>
          <Button key="keep" autoFocus disabled={busy} onClick={() => setAsking(false)}>
            {t("action.keep")}
          </Button>
          <Button kind="danger" disabled={busy} onClick={remove}>
            {t("report.delete")}
          </Button>
        </ActionBar>
      ) : (
        <ActionBar
          note={said ?? undefined}
          left={
            edit && (
              <>
                {draft && (
                  <Link className="sv-textlink" href={`/simple/reports/${encodeURIComponent(id)}/edit`}>
                    {t("report.edit")}
                  </Link>
                )}
                {draft && data.prepared_at && (
                  <button type="button" className="sv-textlink" disabled={busy} onClick={() => act(() => simple.restoreReport(id, locale))}>
                    {t("report.restore")}
                  </button>
                )}
                {!draft && data.sharing.enabled && (
                  <button type="button" className="sv-textlink" onClick={toShare}>
                    {t("share.title")}
                  </button>
                )}
                <button ref={deleteLink} type="button" className="sv-textlink" onClick={() => setAsking(true)}>
                  {t("report.delete")}
                </button>
              </>
            )
          }
        >
          {!edit && <ButtonLink href="/simple/reports">{t("reports.title")}</ButtonLink>}
          {draft ? (
            <>
              <Button onClick={() => window.print()}>{t("report.print")}</Button>
              <Button kind="primary" disabled={busy} onClick={prepare}>
                {t(busy ? "report.preparing" : "report.prepare")}
              </Button>
            </>
          ) : (
            <>
              {edit && (
                <Button disabled={busy} onClick={() => act(() => simple.reopenReport(id, locale))}>
                  {t(busy ? "report.reading" : "report.prepare_again")}
                </Button>
              )}
              <Button kind="primary" onClick={() => window.print()}>
                {t("report.print")}
              </Button>
            </>
          )}
        </ActionBar>
      )}
    </div>
  );
}
