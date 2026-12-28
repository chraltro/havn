import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { simple, StatusError } from "../api";
import { LocaleContext, useCopy } from "../context";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import Mark from "../parts/Mark";
import { useWriting } from "../parts/Explanation";
import ReportBody, { SUMMARY, type Writer } from "../parts/ReportBody";
import ReportSchedule from "../parts/ReportSchedule";
import ReportShare, { SHARE_ID } from "../parts/ReportShare";
import { reducedMotion } from "../motion";
import { navigate } from "../route";
import type { Report as ReportData, ReportWords } from "../types";
import { useSaving } from "../useSaving";
import { pageKey } from "../seen";
import { useLoad } from "./useLoad";

type Words = Record<string, ReportWords & { text: string }>;

/** Every box of words in the report, with what the language model has to say to it. */
const boxes = (r: ReportData): Words => ({
  [SUMMARY]: { ...r.summary_text, text: r.summary },
  ...Object.fromEntries(r.sections.map((s) => [s.slug, { draft: s.draft, outdated: s.outdated, text: s.comment }])),
});

/** `report` after a person wrote `text` in a box: it is theirs, and about the figures on the page. */
function written(report: ReportData, box: string, text: string): ReportData {
  const theirs = { draft: null, outdated: false, skipped: null };
  if (box === SUMMARY) return { ...report, summary: text, summary_text: theirs };
  return { ...report, sections: report.sections.map((s) => (s.slug === box ? { ...s, ...theirs, comment: text } : s)) };
}

export default function Report({ id }: { id: string }) {
  const { locale, t, why } = useCopy();
  const { data, setData, failure, reload } = useLoad<ReportData>(() => simple.report(id, locale), [id, locale], () => pageKey("report", locale, id), { once: true });
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  /** "Prepare" was pressed while drafts nobody had taken were on the page. */
  const [undecided, setUndecided] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const { change, flush, trouble } = useSaving((text) => simple.changeReport(id, text, locale));
  const figures = data?.figures;
  const put = useCallback(
    (box: string, text: string) => {
      setData((now) => now && written(now, box, text));
      change({ ...(box === SUMMARY ? { summary: text } : { comments: { [box]: text } }), figures });
    },
    [change, figures, setData],
  );
  const drafted = useCallback(async () => {
    await flush();
    const fresh = await simple.report(id, locale);
    // What was typed while the page was read again is newer than what was read.
    setData((now) => {
      if (!now || now.state !== "draft" || fresh.state !== "draft") return fresh;
      const typed = boxes(now);
      return {
        ...fresh,
        summary: typed[SUMMARY].text,
        sections: fresh.sections.map((s) => ({ ...s, comment: typed[s.slug]?.text ?? s.comment })),
      };
    });
  }, [flush, id, locale, setData]);
  const { start, writing, failed, problem } = useWriting(id, drafted, "draft_report");
  const canDraft = !!data?.can.draft;
  const ask = useCallback(
    async (box?: string) => {
      // Else a box that was just written in would count as empty.
      if (await flush()) await start(box && `${id}/${box}`);
    },
    [flush, id, start],
  );
  const write = useMemo<Writer>(() => ({ change: put, propose: canDraft ? ask : undefined, writing }), [put, ask, canDraft, writing]);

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
        if (!(e instanceof StatusError && e.status === 409)) return setNote(why(e));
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
  const words = draft ? Object.entries(boxes(data)) : [];
  const waiting = words.filter(([, b]) => b.draft && !b.text.trim()) as [string, { draft: { text: string } }][];
  const bare = words.filter(([, b]) => !b.draft && !b.text.trim()).length;
  const useAll = () => waiting.forEach(([box, b]) => put(box, b.draft.text));
  const prepare = async () => {
    setUndecided(false);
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
      setNote(why(e));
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
          {draft && (writing || waiting.length > 0 || (canDraft && bare > 0)) && (
            <div className="sv-drafts sv-noprint" role="status">
              <p className="sv-small">{t(writing ? "drafts.writing" : waiting.length ? "drafts.waiting" : "drafts.about")}</p>
              {!writing &&
                (waiting.length > 0 ? (
                  <Button small onClick={useAll}>
                    {t("drafts.use_all")}
                  </Button>
                ) : (
                  <Button small disabled={busy} onClick={() => ask()}>
                    {t("drafts.write")}
                  </Button>
                ))}
              {failed && !writing && (
                <p className="sv-line sv-note">
                  <Mark tone="warn" />
                  <span>{problem ?? t("drafts.failed")}</span>
                </p>
              )}
            </div>
          )}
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
      ) : undecided && waiting.length > 0 ? (
        <ActionBar note={said ?? undefined} left={<span role="alert">{t("drafts.undecided")}</span>}>
          <Button key="back" disabled={busy} onClick={() => setUndecided(false)}>
            {t("drafts.look")}
          </Button>
          <Button disabled={busy} onClick={prepare}>
            {t("drafts.leave_out")}
          </Button>
          <Button
            kind="primary"
            autoFocus
            disabled={busy}
            onClick={() => {
              useAll();
              prepare();
            }}
          >
            {t("drafts.take")}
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
              <Button kind="primary" disabled={busy || writing} onClick={() => (waiting.length ? setUndecided(true) : prepare())}>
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
