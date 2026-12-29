import { useEffect, useRef, useState } from "react";
import ExportFileView, { viewKind } from "../../ExportFileView";
import { simple } from "../api";
import { useCopy } from "../context";
import { moment, whole } from "../format";
import ActionBar from "../parts/ActionBar";
import Asleep from "../parts/Asleep";
import Button from "../parts/Button";
import Heading from "../parts/Heading";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import Mark from "../parts/Mark";
import Shown from "../parts/Shown";
import { navigate } from "../route";
import { start } from "../start";
import type { ExportPage, ExportPreview } from "../types";
import { useStanding } from "./Exports";
import { pageKey } from "../seen";
import { useLoad } from "./useLoad";

const POLL_MS = 1500;

function save(name: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name.split("/").pop() || name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function size(locale: "nb" | "en", bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${whole(locale, Math.round(bytes / 1024))} kB`;
  return `${(bytes / 1024 / 1024).toFixed(1).replace(".", locale === "nb" ? "," : ".")} MB`;
}

export default function Export({ name }: { name: string }) {
  const { locale, t, why } = useCopy();
  const { data, setData, failure, reload } = useLoad<ExportPage>(() => simple.exportPage(name), [name, locale], () => pageKey("export", locale, name));
  const standing = useStanding();
  const [busy, setBusy] = useState<"preview" | "run" | "change" | "remove" | "schedule" | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [preview, setPreview] = useState<ExportPreview | null>(null);
  const [asking, setAsking] = useState(false);
  const [viewing, setViewing] = useState<string | null>(null);
  const shown = useRef<HTMLElement>(null);

  // A run goes on in the background, and the page asks how it stands until it is over.
  const running = !!data?.running;

  // Straight from being made: its file is fetched without another press, once.
  const files = data?.files ?? [];
  const only = data?.can.fetch && files.length === 1 ? files[0].name : null;
  const fetched = useRef(false);
  useEffect(() => {
    if (!only || fetched.current || new URLSearchParams(window.location.search).get("made") !== "1") return;
    fetched.current = true;
    window.history.replaceState(window.history.state, "", window.location.pathname);
    simple.exportFile(name, only).then(
      (file) => {
        save(only, file);
        setSaid(t("exports.fetched"));
      },
      (e) => setSaid(why(e)),
    );
  }, [only, name, t, why]);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(reload, POLL_MS);
    return () => clearInterval(timer);
  }, [running, reload]);

  if (!data) return <LoadState failure={failure} retry={reload} />;
  const { can } = data;
  const off = busy !== null || running;

  const act = async (what: NonNullable<typeof busy>, work: () => Promise<unknown>) => {
    setBusy(what);
    setSaid(null);
    try {
      await work();
    } catch (e) {
      setSaid(why(e));
    } finally {
      setBusy(null);
    }
  };
  const look = () =>
    act("preview", async () => {
      setPreview(await simple.previewExport(name, locale));
      requestAnimationFrame(() => shown.current?.scrollIntoView?.({ behavior: "smooth", block: "start" }));
    });
  const run = () =>
    act("run", async () => {
      await simple.runExport(name);
      setPreview(null);
      setData({ ...data, running: true });
    });
  const change = () => act("change", () => start("new_export", locale, { source: name }));
  const remove = () =>
    act("remove", async () => {
      await simple.deleteExport(name);
      navigate("/simple/exports", { replace: true });
    });
  const often = (selected: string) =>
    act("schedule", async () => {
      const schedule = await simple.scheduleExport(name, selected);
      setData({ ...data, schedule });
    });
  const fetchFile = (file: string) => act("run", async () => save(file, await simple.exportFile(name, file)));
  const failed = data.last_run && data.last_run.status !== "success";

  return (
    <div className="sv-page">
      <Heading name={data.title} />
      {data.description && <p className="sv-lead">{data.description}</p>}
      <p className="sv-line" role="status">
        {failed && !running && <Mark tone="fail" />}
        <span>{standing(data, data.schedule.selected)}</span>
      </p>
      {failed && !running && data.last_run?.error && <p className="sv-small sv-typed">{data.last_run.error}</p>}

      <section className="sv-section">
        <h2>{t("exports.files")}</h2>
        {data.files.length > 0 && !can.fetch && <p className="sv-small">{t("exports.files_withheld")}</p>}
        {data.files.length > 0 ? (
          <ul className="sv-rows sv-open">
            {data.files.map((f) => {
              const kind = can.fetch ? viewKind(f.name) : null;
              return (
                <li key={f.name} className={viewing === f.name ? "sv-open-shown" : undefined}>
                  <span>
                    {f.name}
                    <span className="sv-small sv-below">
                      {size(locale, f.size)}, {moment(locale, f.made_at)}
                    </span>
                  </span>
                  {kind && (
                    <Button
                      small
                      aria-expanded={viewing === f.name}
                      aria-label={viewing === f.name ? undefined : t("exports.view_named", { name: f.name })}
                      onClick={() => setViewing(viewing === f.name ? null : f.name)}
                    >
                      {t(viewing === f.name ? "exports.view_hide" : "exports.view")}
                    </Button>
                  )}
                  {can.fetch && (
                    <Button small disabled={off} aria-label={t("exports.download_named", { name: f.name })} onClick={() => fetchFile(f.name)}>
                      {t("exports.download")}
                    </Button>
                  )}
                  {kind && viewing === f.name && (
                    <div className="sv-open-view">
                      <ExportFileView
                        kind={kind}
                        name={f.name}
                        load={() => simple.exportFile(name, f.name)}
                        pages={kind === "pdf" ? () => simple.exportFilePages(name, f.name) : undefined}
                        words={{ loading: t("exports.view_loading"), failed: t("exports.view_failed"), open: t("exports.view_open") }}
                      />
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        ) : (
          <p>{t(data.uses_out ? "exports.no_files" : "exports.own_place")}</p>
        )}
        {data.files.length > 0 && can.run && !can.fetch && <p className="sv-small">{t("exports.cannot_fetch")}</p>}
      </section>

      {can.make && (
        <section className="sv-section">
          <h2>{t("exports.often")}</h2>
          <div className="sv-field sv-often">
            <select aria-label={t("exports.often")} value={data.schedule.selected ?? "other"} disabled={off} onChange={(e) => often(e.target.value)}>
              {data.schedule.options.map((o) => (
                <option key={o} value={o}>
                  {t(`exports.choice_${o}` as "exports.choice_daily")}
                </option>
              ))}
              {!data.schedule.selected && (
                <option value="other" disabled>
                  {t("exports.choice_other")}
                </option>
              )}
            </select>
          </div>
          <p className="sv-small">{t("schedule.zone", { zone: data.schedule.timezone })}</p>
          {data.schedule.scheduler_runs === false && data.schedule.selected !== "manual" && <Asleep jobs />}
        </section>
      )}

      {preview && (
        <section className="sv-section" ref={shown} aria-live="polite">
          <h2>{t("exports.preview_title")}</h2>
          {preview.error && (
            <p className="sv-line sv-error" role="alert">
              <Mark tone="fail" />
              <span>{t("exports.preview_failed", { error: preview.error })}</span>
            </p>
          )}
          {preview.children.map((c, i) => (
            <Shown key={i} child={c} label={data.title} />
          ))}
          <p className="sv-line">
            <Mark tone="pass" />
            <span>{t("exports.preview_note")}</span>
          </p>
        </section>
      )}

      {asking ? (
        <ActionBar note={said ?? undefined} left={<span role="alert">{t("exports.remove_ask")}</span>}>
          <Button autoFocus disabled={off} onClick={() => setAsking(false)}>
            {t("action.keep")}
          </Button>
          <Button kind="danger" disabled={off} onClick={remove}>
            {t("exports.remove")}
          </Button>
        </ActionBar>
      ) : (
        <ActionBar
          note={said ?? undefined}
          left={
            <>
              <Link className="sv-textlink" href="/simple/exports">
                {t("exports.title")}
              </Link>
              {can.make && (
                <button type="button" className="sv-textlink" disabled={off} onClick={change}>
                  {t("exports.change")}
                </button>
              )}
              {can.make && can.engineer && (
                <a className="sv-textlink" href={`/build?file=${encodeURIComponent(data.path)}`}>
                  {t("exports.engineer")}
                </a>
              )}
              {can.make && (
                <button type="button" className="sv-textlink" disabled={off} onClick={() => setAsking(true)}>
                  {t("exports.remove")}
                </button>
              )}
            </>
          }
        >
          {can.run && (
            <Button disabled={off} onClick={look}>
              {t(busy === "preview" ? "exports.previewing" : "exports.preview")}
            </Button>
          )}
          {can.run && (
            <Button kind="primary" disabled={off} onClick={run}>
              {t(running ? "exports.running" : "exports.run")}
            </Button>
          )}
        </ActionBar>
      )}
    </div>
  );
}
