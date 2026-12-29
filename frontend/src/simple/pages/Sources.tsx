import { useEffect, useState } from "react";
import { simple } from "../api";
import { useCopy } from "../context";
import { amount as money, dateText, when, whole } from "../format";
import ActionBar from "../parts/ActionBar";
import Asleep from "../parts/Asleep";
import Button, { ButtonLink } from "../parts/Button";
import Disclosure from "../parts/Disclosure";
import { DataUseFold } from "../parts/DataUse";
import ColumnPicker, { ColumnCount, decisionsOf, peopleOf } from "../parts/ColumnPicker";
import Heading from "../parts/Heading";
import Link from "../parts/Link";
import LoadState from "../parts/LoadState";
import Mark from "../parts/Mark";
import Often from "../parts/Often";
import SourceName from "../parts/SourceName";
import type { Decisions, Home, ReviewTable, SeenByPeople, Source, SourceTable, TableContents } from "../types";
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
  const [people, setPeople] = useState<SeenByPeople>({});
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    if (!data) return;
    setDecisions(decisionsOf(data.tables));
    setPeople(peopleOf(data.tables));
  }, [data]);
  if (!data || !decisions) return <LoadState failure={failure} retry={reload} />;

  const changed =
    JSON.stringify(decisions) !== JSON.stringify(decisionsOf(data.tables)) ||
    JSON.stringify(people) !== JSON.stringify(peopleOf(data.tables));
  const undecided = data.tables.flatMap((x) => x.columns).filter((c) => c.undecided).length;
  const save = async () => {
    setSaving(true);
    setProblem(null);
    try {
      setData(await simple.saveVisibility(source, decisions, people, locale));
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
        people={people}
        onPeople={(p) => {
          setSaved(false);
          setPeople(p);
        }}
      />
      <DataUseFold />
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

/** The figures somebody ticks off against the system or the file the source came from. */
function Contents({ source }: { source: string }) {
  const { locale, t } = useCopy();
  const { data, failure, reload } = useLoad(() => simple.contents(source, locale), [source, locale], () => pageKey("contents", locale, source));
  if (!data) return <LoadState failure={failure} retry={reload} />;
  const amount = (n: number) => money(locale, n, "DECIMAL", 2);
  const line = (x: TableContents) =>
    x.withheld
      ? [t("contents.withheld")]
      : [
          x.rows != null && t("contents.rows", { rows: whole(locale, x.rows) }),
          x.vouchers != null && t("contents.vouchers", { count: whole(locale, x.vouchers) }),
          x.first && x.last && t(x.first === x.last ? "contents.one_date" : "contents.dates", { first: dateText(locale, x.first), last: dateText(locale, x.last) }),
          x.debit != null && x.credit != null && t("contents.ledger", { debit: amount(x.debit), credit: amount(x.credit) }),
          ...(x.sums ?? []).map((s) => t("contents.sum", { column: s.label, sum: amount(s.sum) })),
        ].filter(Boolean);
  return (
    <dl className="sv-came-in">
      {data.tables.map((x) => (
        <div key={x.name}>
          <dt>{x.label}</dt>
          <dd>{line(x).join(" ")}</dd>
        </div>
      ))}
    </dl>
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
              <SourceName source={s} can={data.can_connect && !s.outside} saved={reload} />
              <span className="sv-line">
                <Mark tone={s.status === "ok" ? "pass" : s.status === "failed" ? "fail" : "wait"} />
                <span>
                  {t(s.status === "ok" ? "sources.loaded" : s.status === "failed" ? "sources.failed" : "sources.never", {
                    when: when(locale, s.last_sync_at),
                  })}
                </span>
              </span>
              <Often source={s} can={!!(data.can_connect || s.mine) && !s.outside} saved={reload} />
              {s.company && <span>{s.company}</span>}
              {s.test_server && <b>{t("sources.test_server", { source: s.label })}</b>}
              <span className="sv-small">
                {s.sample && `${t("sources.sample")}. `}
                {s.rows == null
                  ? t("sources.table_count", { tables: s.tables.length })
                  : t("sources.rows", { tables: s.tables.length, rows: whole(locale, s.rows) })}
              </span>
              {s.tables.length > 0 && (
                <Disclosure label={t("contents.open")}>
                  <Contents source={s.name} />
                </Disclosure>
              )}
              {s.problem && <p className="sv-why">{s.problem}</p>}
              {data.can_load && !data.can_connect && !s.mine && (
                <span className="sv-choices">
                  <LoadNow source={s} starting={starting} start={start} />
                </span>
              )}
              {(data.can_connect || s.mine) && (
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
                  {s.has_tables && data.can_connect && (
                    <Button
                      small
                      disabled={starting}
                      aria-label={t("sources.tables_named", { source: s.label })}
                      onClick={() => start("source_tables", { source: s.name })}
                    >
                      {t("sources.tables")}
                    </Button>
                  )}
                  {data.can_connect && (
                    <ButtonLink
                      small
                      href={`/simple/sources?columns=${encodeURIComponent(s.name)}`}
                      aria-label={t("sources.columns_named", { source: s.label })}
                    >
                      {t("sources.columns")}
                    </ButtonLink>
                  )}
                  {!s.outside && (
                    <Button
                      small
                      kind="quiet"
                      disabled={starting}
                      aria-label={t("sources.remove_named", { source: s.label })}
                      onClick={() => start("remove_source", { source: s.name })}
                    >
                      {t("sources.remove")}
                    </Button>
                  )}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {data.sources.some((s) => s.often?.asleep && s.often.selected !== "manual") && <Asleep />}
      {loose.length > 0 && <LooseTables tables={loose} canDecide={!!all.data?.can_decide} />}
      <p className="sv-section">
        <Link className="sv-textlink" href="/simple/data">
          {t("datause.title")}
        </Link>
      </p>
      <ActionBar note={problem ?? undefined}>
        <ButtonLink kind={data.can_upload || data.can_connect ? undefined : "primary"} href="/simple">
          {t("action.home")}
        </ButtonLink>
        {(data.can_upload || data.can_connect) && (
          <Button kind="primary" disabled={starting} onClick={() => start("new_source")}>
            {t("action.connect")}
          </Button>
        )}
      </ActionBar>
    </div>
  );
}
