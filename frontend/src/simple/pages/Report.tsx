import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Kept, theirsIn } from "../../api";
import { simple, StatusError } from "../api";
import { LocaleContext, useCopy } from "../context";
import ActionBar from "../parts/ActionBar";
import OpenMonth from "../parts/OpenMonth";
import Button, { ButtonLink } from "../parts/Button";
import Link from "../parts/Link";
import MovedSheet from "../parts/MovedSheet";
import LoadState from "../parts/LoadState";
import Mark from "../parts/Mark";
import { useWriting } from "../parts/Explanation";
import Disclosure from "../parts/Disclosure";
import DrillPanel, { type DrillAt } from "../parts/DrillPanel";
import ReportBody, { SUMMARY, reportName, type Opens, type Writer } from "../parts/ReportBody";
import ReportSchedule from "../parts/ReportSchedule";
import { brought } from "../brought";
import { reducedMotion } from "../motion";
import { fileName, saveFile } from "../download";
import { numbersMoved, ofReport } from "../numbersMoved";
import { moment } from "../format";
import NumbersMoved from "../parts/NumbersMoved";
import { navigate } from "../route";
import type { StringId } from "../strings";
import { useZoom } from "../textSize";
import type { DrillParams, Report as ReportData, ReportWords } from "../types";
import { useSaving } from "../useSaving";
import { pageKey } from "../seen";
import { useLoad } from "./useLoad";

const SHARE_ID = "sv-share";

type Words = Record<string, ReportWords & { text: string }>;

/** Every box of words in the report, with what the language model has to say to it. */
const boxes = (r: ReportData): Words => ({
  [SUMMARY]: { ...r.summary_text, text: r.summary },
  ...Object.fromEntries(r.sections.map((s) => [s.slug, { draft: s.draft, outdated: s.outdated, text: s.comment }])),
});

/** What stands in each box, by the name it is saved under. */
const standing = (r: ReportData): Record<string, string> => ({ summary: r.summary, ...Object.fromEntries(r.sections.map((s) => [`comment:${s.slug}`, s.comment])) });

/** `report` after a person wrote `text` in a box: it is theirs, and about the figures on the page. */
function written(report: ReportData, box: string, text: string): ReportData {
  const theirs = { draft: null, outdated: false, skipped: null };
  if (box === SUMMARY) return { ...report, summary: text, summary_text: theirs };
  return { ...report, sections: report.sections.map((s) => (s.slug === box ? { ...s, ...theirs, comment: text } : s)) };
}

/** `report` with `text` beside the line called `key` in a part's table. */
const noted = (report: ReportData, slug: string, key: string, text: string): ReportData => ({
  ...report,
  sections: report.sections.map((s) => (s.slug === slug ? { ...s, notes: s.keys?.map((k, i) => (k === key ? text : (s.notes?.[i] ?? ""))) } : s)),
});

/** The version to hold what is shown against: the last one prepared for a draft, else the one before. */
function useEarlier(id: string, data: ReportData | null, locale: "nb" | "en"): ReportData | null {
  const [earlier, setEarlier] = useState<ReportData | null>(null);
  const versions = data?.versions ?? [];
  const at = data?.version ?? (data?.state === "draft" ? Infinity : versions[0]?.version);
  const before = versions.find((v) => v.version < (at ?? 0))?.version;
  useEffect(() => {
    if (!before) return setEarlier(null);
    let here = true;
    // Who cannot be told what changed still has the report.
    simple.report(id, locale, before).then((r) => here && setEarlier(r), () => {});
    return () => {
      here = false;
    };
  }, [id, before, locale]);
  return before ? earlier : null;
}

export default function Report({ id, version }: { id: string; version?: number }) {
  const { ReportShare } = brought();
  useZoom();
  const { locale, t, why } = useCopy();
  const { data, setData, failure, reload } = useLoad<ReportData>(
    () => simple.report(id, locale, version),
    [id, locale, version],
    () => pageKey("report", locale, version ? `${id} ${version}` : id),
    { once: true },
  );
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  /** "Prepare" was pressed while drafts nobody had taken were on the page. */
  const [undecided, setUndecided] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  /** What moved between the page somebody looked at and the one that took its place when they pressed "prepare". */
  const [since, setSince] = useState<string[]>([]);
  /** The words as they were read or last saved, so that nobody else's are written over unseen. */
  const stood = useRef<Record<string, string>>({});
  const { change, flush, trouble } = useSaving(async (text) => {
    const now = { ...(text.summary === undefined ? {} : { summary: text.summary }), ...Object.fromEntries(Object.entries(text.comments ?? {}).map(([slug, x]) => [`comment:${slug}`, x])) };
    const was = Object.fromEntries(Object.keys(now).filter((k) => k in stood.current).map((k) => [k, stood.current[k]]));
    try {
      await simple.changeReport(id, { ...text, was }, locale);
      Object.assign(stood.current, now);
    } catch (e) {
      if (!(e instanceof Kept)) throw e;
      const theirs = theirsIn(e) as Record<string, string>;
      Object.assign(stood.current, theirs);
      setData((shown) => shown && Object.entries(theirs).reduce((r, [k, v]) => written(r, k === "summary" ? SUMMARY : k.slice("comment:".length), v), shown));
      // What was written in the other boxes meanwhile is saved as it is.
      const rest = Object.fromEntries(Object.entries(text.comments ?? {}).filter(([slug]) => !(`comment:${slug}` in theirs)));
      const left = { ...text, summary: "summary" in theirs ? undefined : text.summary, comments: Object.keys(rest).length ? rest : undefined };
      if (left.summary !== undefined || left.comments || left.choices) await simple.changeReport(id, left, locale);
    }
  });
  const figures = data?.figures;
  const first = useRef<string | null>(null);
  if (data && first.current !== id) {
    first.current = id;
    stood.current = standing(data);
  }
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
    // A box that is not being written in stands as it was read.
    const read = standing(fresh);
    const typedNow = document.activeElement?.matches("textarea");
    if (!typedNow) stood.current = read;
    // What was typed while the page was read again is newer than what was read.
    setData((now) => {
      if (!now || now.state !== "draft" || fresh.state !== "draft") return fresh;
      const typed = boxes(now);
      return {
        ...fresh,
        summary: typed[SUMMARY].text,
        sections: fresh.sections.map((s) => {
          const was = now.sections.find((x) => x.slug === s.slug);
          const beside = (key: string) => was?.notes?.[was.keys?.indexOf(key) ?? -1];
          return { ...s, comment: typed[s.slug]?.text ?? s.comment, ...(s.notes && s.keys ? { notes: s.notes.map((n, i) => beside(s.keys![i]) ?? n) } : {}) };
        }),
      };
    });
  }, [flush, id, locale, setData]);
  const beside = useEarlier(id, data, locale);
  const moved = useMemo(() => {
    if (!data || !beside || beside.period.id !== data.period.id) return null;
    return numbersMoved(locale, ofReport(beside), ofReport(data));
  }, [beside, data, locale]);
  const { start, writing, failed, problem } = useWriting(id, drafted, "draft_report");
  const canDraft = !!data?.can.draft;
  const ask = useCallback(
    async (box?: string) => {
      // Else a box that was just written in would count as empty.
      if (await flush()) await start(box && `${id}/${box}`);
    },
    [flush, id, start],
  );
  const tune = useCallback<Writer["tune"]>(
    (slug, choice) => {
      change({ choices: { sections: { [slug]: choice } } });
      // The server knows what it looks like then.
      drafted().catch((e) => setNote(why(e)));
    },
    [change, drafted, why],
  );
  const noteOn = useCallback<Writer["note"]>(
    (slug, key, text) => {
      setData((now) => now && noted(now, slug, key, text));
      change({ choices: { sections: { [slug]: { notes: { [key]: text || null } } } } });
    },
    [change, setData],
  );
  const write = useMemo<Writer>(
    () => ({ change: put, propose: canDraft ? ask : undefined, writing, tune, note: noteOn, moved: (box) => (moved && (box === SUMMARY ? Object.values(moved).flat() : moved[box])) || [] }),
    [put, ask, canDraft, writing, tune, noteOn, moved],
  );

  const [opened, setOpened] = useState<{ slug: string; at: DrillAt } | null>(null);
  const open = useCallback<Opens>((slug, at) => setOpened({ slug, at }), []);
  const slug = opened?.slug;
  const loadDrill = useCallback((params: DrillParams, skip?: number, of?: string) => simple.reportDrill(id, slug!, params, locale, skip, of), [id, slug, locale]);

  /** The versions whose vouchers are held against each other, the later one left out for the numbers of now. */
  const [traced, setTraced] = useState<{ since: number; until?: number } | null>(null);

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
        setSince([]);
        window.scrollTo?.(0, 0);
      } catch (e) {
        if (!(e instanceof StatusError && e.status === 409)) return setNote(why(e));
        // Either the figures moved or another window prepared it. The page shows which.
        const fresh = await simple.report(id, locale);
        setSince(data ? Object.values(numbersMoved(locale, ofReport(data), ofReport(fresh))).flat() : []);
        setData(fresh);
        // A load that failed meanwhile is said at the top of the page.
        if (!fresh.not_loaded?.length) setNote(t("report.figures_changed"));
      } finally {
        setBusy(false);
      }
    },
    [data, id, locale, setData, t, why],
  );

  if (!data) return <LoadState failure={failure} retry={reload} />;

  const draft = data.state === "draft";
  const { edit } = data.can;
  const words = draft ? Object.entries(boxes(data)) : [];
  const waiting = words.filter(([, b]) => b.draft && !b.text.trim()) as [string, { draft: { text: string } }][];
  const bare = words.filter(([, b]) => !b.draft && !b.text.trim()).length;
  const takeAll = () => waiting.forEach(([box, b]) => put(box, b.draft.text));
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
  const excel = async () => {
    try {
      saveFile(fileName(reportName(data.locale, data), "xlsx"), await simple.reportFile(id, version));
    } catch (e) {
      setNote(why(e));
    }
  };
  const stopped = !!data.not_loaded?.length;
  const newest = data.versions?.[0]?.version;
  const at = draft ? undefined : (version ?? newest);
  const before = (data.versions ?? []).find((v) => at === undefined || v.version < at)?.version;
  const trace = (words: StringId, versions: { since: number; until?: number }) => (
    <p className="sv-noprint">
      <button type="button" className="sv-textlink" onClick={() => setTraced(versions)}>
        {t(words)}
      </button>
    </p>
  );
  const own = `/simple/reports/${encodeURIComponent(id)}`;
  const earlier = (data.versions ?? []).filter((v) => v.version !== version && (draft || version || v.prepared_at !== data.prepared_at));
  const said = trouble ? t(trouble === "refused" ? "report.locked" : "report.unsaved") : note;

  return (
    <div className="sv-page">
      <LocaleContext.Provider value={data.locale}>
        <ReportBody key={`${data.state}${data.prepared_at}`} report={data} ready={!draft} write={draft ? write : undefined} onOpen={open}>
          {draft && <p className="sv-small sv-noprint">{t("report.draft_text")}</p>}
          {!!data.version && <p className="sv-small sv-noprint">{t("report.earlier_shown")}</p>}
          {draft && (writing || waiting.length > 0 || (canDraft && bare > 0)) && (
            <div className="sv-drafts sv-noprint" role="status">
              <p className="sv-small">{t(writing ? "drafts.writing" : waiting.length ? "drafts.waiting" : "drafts.about")}</p>
              {!writing &&
                (waiting.length > 0 ? (
                  <Button small onClick={takeAll}>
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
          {data.newer_data && newest && trace("moved_by.show_new", { since: newest })}
          {moved && beside?.prepared_at && (
            <NumbersMoved
              label={t(Object.keys(moved).length ? "report.moved" : "report.not_moved")}
              said={Object.values(moved).flat()}
            />
          )}
          {moved && before && Object.keys(moved).length > 0 && trace("moved_by.show", { since: before, until: at })}
          {since.length > 0 && <NumbersMoved label={t("report.moved_now")} said={since} />}
        </ReportBody>
        {opened && <DrillPanel at={opened.at} load={loadDrill} onClose={() => setOpened(null)} />}
        {traced && <MovedSheet report={id} {...traced} parts={data.sections} onClose={() => setTraced(null)} />}
      </LocaleContext.Provider>
      {ReportShare && !version && edit && (!draft || data.links.length > 0) && <ReportShare id={SHARE_ID} report={data} onChange={reload} />}
      {!version && data.can.schedule && <ReportSchedule report={data} onChange={reload} />}
      {!version && earlier.length > 0 && (
        <section className="sv-section sv-noprint">
          <Disclosure label={t("report.versions", { count: earlier.length })}>
            <ul className="sv-rows sv-open">
              {earlier.map((v) => (
                <li key={v.version}>
                  <Link className="sv-textlink" href={`${own}?version=${v.version}`}>
                    {t("report.prepared", { when: moment(locale, v.prepared_at) })}
                  </Link>
                </li>
              ))}
            </ul>
          </Disclosure>
        </section>
      )}
      {draft && data.open_month && <OpenMonth month={data.open_month} />}
      {version ? (
        <ActionBar note={said ?? undefined} left={<button type="button" className="sv-textlink" onClick={excel}>{t("report.excel")}</button>}>
          <ButtonLink href={own}>{t("report.newest")}</ButtonLink>
          <Button kind="primary" onClick={() => window.print()}>
            {t("report.print")}
          </Button>
        </ActionBar>
      ) : asking ? (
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
              takeAll();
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
                {!draft && (
                  <button type="button" className="sv-textlink" onClick={excel}>
                    {t("report.excel")}
                  </button>
                )}
                {ReportShare && !draft && data.sharing.enabled && (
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
              <Button kind="primary" disabled={busy || writing || stopped} onClick={() => (waiting.length ? setUndecided(true) : prepare())}>
                {t(busy ? "report.preparing" : "report.prepare")}
              </Button>
            </>
          ) : (
            <>
              {!edit && <Button onClick={excel}>{t("report.excel")}</Button>}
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
