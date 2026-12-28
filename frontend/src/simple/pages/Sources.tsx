import { useEffect, useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { when, whole } from "../format";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import ColumnPicker, { ColumnCount, decisionsOf } from "../parts/ColumnPicker";
import Heading from "../parts/Heading";
import LoadState from "../parts/LoadState";
import Mark from "../parts/Mark";
import type { Decisions, Home, ReviewTable, Source, SourceTable } from "../types";
import { readHome } from "../home";
import { homeKey, pageKey } from "../seen";
import { useLoad } from "./useLoad";
import { useStart } from "./useStart";

function Visibility({ source, label }: { source: string; label: string }) {
  const { locale, t, why } = useCopy();
  const { data, setData, failure, reload } = useLoad<{ tables: ReviewTable[] }>(
    () => simple.visibility(source, locale),
    [source, locale],
    () => pageKey("visibility", locale, source),
    { once: true },
  );
  const [decisions, setDecisions] = useState<Decisions | null>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    if (data) setDecisions(decisionsOf(data.tables));
  }, [data]);
  if (!data || !decisions) return <LoadState failure={failure} retry={reload} />;

  const changed = JSON.stringify(decisions) !== JSON.stringify(decisionsOf(data.tables));
  const undecided = data.tables.flatMap((x) => x.columns).filter((c) => c.undecided).length;
  const save = async () => {
    setSaving(true);
    setProblem(null);
    try {
      setData(await simple.saveVisibility(source, decisions, locale));
      setSaved(true);
    } catch (e) {
      setProblem(why(e));
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className="sv-page">
      <Heading name={t("sources.columns_title", { source: label })} />
      {undecided > 0 && <p className="sv-lead">{t("sources.suggested", { count: undecided })}</p>}
      <ColumnPicker
        tables={data.tables}
        decisions={decisions}
        disabled={saving}
        onChange={(d) => {
          setSaved(false);
          setDecisions(d);
        }}
      />
      <ActionBar
        note={problem ?? undefined}
        left={saved && !changed ? <span role="status">{t("sources.saved")}</span> : <ColumnCount decisions={decisions} />}
      >
        <ButtonLink href="/simple/sources">{t("sources.back")}</ButtonLink>
        <Button kind="primary" disabled={saving || (!changed && !undecided)} onClick={save}>
          {t(undecided && !changed ? "sources.use_suggested" : "sources.save")}
        </Button>
      </ActionBar>
    </div>
  );
}

/** Tables an engineer or a script put in the warehouse. The model can be told they exist, so they need the same choice. */
function LooseTables({ tables, canDecide }: { tables: SourceTable[]; canDecide: boolean }) {
  const { t } = useCopy();
  return (
    <section className="sv-section">
      <h2>{t("sources.loose_title")}</h2>
      <p>{t("sources.loose_text")}</p>
      <ul className="sv-rows sv-sources">
        {tables.map((table) => {
          const name = `${table.schema}.${table.name}`;
          return (
            <li key={name}>
              <span className="sv-col">{name}</span>
              <span className="sv-line">
                <Mark tone={table.undecided ? "warn" : "pass"} />
                <span>{t(table.undecided ? "sources.loose_undecided" : "sources.loose_decided", {
                    undecided: table.undecided,
                    columns: table.columns,
                  })}</span>
              </span>
              {canDecide && (
                <ButtonLink
                  small
                  href={`/simple/sources?columns=${encodeURIComponent(name)}`}
                  aria-label={t("sources.columns_named", { source: name })}
                >
                  {t("sources.columns")}
                </ButtonLink>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function LoadNow({ source, starting, start }: { source: Source; starting: boolean; start: ReturnType<typeof useStart>["start"] }) {
  const { t } = useCopy();
  return (
    <Button
      small
      disabled={starting}
      aria-label={t("sources.load_named", { source: source.label })}
      onClick={() => start("load_source", { source: source.name })}
    >
      {t("sources.load")}
    </Button>
  );
}

export default function Sources({ source }: { source: string | null }) {
  const { locale, t } = useCopy();
  const { data, failure, reload } = useLoad<Home>(() => readHome(locale), [locale], () => homeKey(locale));
  const all = useLoad(() => simple.tables(), [source], () => pageKey("tables", locale));
  const loose = (all.data?.tables ?? []).filter((x) => !x.source);
  const { start, starting, problem } = useStart(data);
  if (!data) return <LoadState failure={failure} retry={reload} />;
  if (source) {
    const label = data.sources.find((s) => s.name === source)?.label ?? source;
    return <Visibility key={source} source={source} label={label} />;
  }
  return (
    <div className="sv-page">
      <Heading name={t("sources.title")} />
      {data.sources.length === 0 ? (
        <p className="sv-lead">{t("home.empty")}</p>
      ) : (
        <ul className="sv-rows sv-sources">
          {data.sources.map((s) => (
            <li key={s.name}>
              <span className="sv-col">{s.label}</span>
              <span className="sv-line">
                <Mark tone={s.status === "ok" ? "pass" : s.status === "failed" ? "fail" : "wait"} />
                <span>
                  {t(s.status === "ok" ? "sources.loaded" : s.status === "failed" ? "sources.failed" : "sources.never", {
                    when: when(locale, s.last_sync_at),
                  })}
                </span>
              </span>
              {s.company && <span>{s.company}</span>}
              {s.test_server && <b>{t("sources.test_server", { source: s.label })}</b>}
              <span className="sv-small">
                {s.rows == null
                  ? t("sources.table_count", { tables: s.tables.length })
                  : t("sources.rows", { tables: s.tables.length, rows: whole(locale, s.rows) })}
              </span>
              {s.problem && <p className="sv-why">{s.problem}</p>}
              {data.can_load && !data.can_connect && (
                <span className="sv-choices">
                  <LoadNow source={s} starting={starting} start={start} />
                </span>
              )}
              {data.can_connect && (
                <span className="sv-choices">
                  <LoadNow source={s} starting={starting} start={start} />
                  {s.has_login && (
                    <Button
                      small
                      disabled={starting}
                      aria-label={t(s.replaceable ? "sources.replace_named" : "sources.login_named", { source: s.label })}
                      onClick={() => start("new_source", { source: s.name })}
                    >
                      {t(s.replaceable ? "sources.replace" : "sources.login")}
                    </Button>
                  )}
                  {s.has_tables && (
                    <Button
                      small
                      disabled={starting}
                      aria-label={t("sources.tables_named", { source: s.label })}
                      onClick={() => start("source_tables", { source: s.name })}
                    >
                      {t("sources.tables")}
                    </Button>
                  )}
                  <ButtonLink
                    small
                    href={`/simple/sources?columns=${encodeURIComponent(s.name)}`}
                    aria-label={t("sources.columns_named", { source: s.label })}
                  >
                    {t("sources.columns")}
                  </ButtonLink>
                  <Button
                    small
                    kind="quiet"
                    disabled={starting}
                    aria-label={t("sources.remove_named", { source: s.label })}
                    onClick={() => start("remove_source", { source: s.name })}
                  >
                    {t("sources.remove")}
                  </Button>
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {loose.length > 0 && <LooseTables tables={loose} canDecide={!!all.data?.can_decide} />}
      <ActionBar note={problem ?? undefined}>
        <ButtonLink kind={data.can_connect ? undefined : "primary"} href="/simple">
          {t("action.home")}
        </ButtonLink>
        {data.can_connect && (
          <Button kind="primary" disabled={starting} onClick={() => start("new_source")}>
            {t("action.connect")}
          </Button>
        )}
      </ActionBar>
    </div>
  );
}
