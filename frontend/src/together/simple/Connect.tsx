import { useState } from "react";
import { useMe } from "../../AuthContext";
import { copyText } from "../../clipboard";
import { biConnection, biState, biTables, downloadBiFile, powerBiPath, tableauPath, type BiConnection, type BiTable } from "../bi";
import { useCopy } from "../../simple/context";
import ActionBar from "../../simple/parts/ActionBar";
import Button, { ButtonLink } from "../../simple/parts/Button";
import Disclosure from "../../simple/parts/Disclosure";
import Heading from "../../simple/parts/Heading";
import LoadState from "../../simple/parts/LoadState";
import Waiting from "../../Waiting";
import Mark from "../../simple/parts/Mark";
import type { StringId } from "../../simple/strings";
import { pageKey } from "../../simple/seen";
import { useLoad } from "../../simple/pages/useLoad";

/** More tables than this are too many to read through: the finished models stand first and the rest fold away. */
const SHOWN_WHOLE = 6;

function Steps({ ids }: { ids: StringId[] }) {
  const { t } = useCopy();
  return (
    <ol className="sv-rows sv-numbered sv-connect-steps">
      {ids.map((id) => (
        <li key={id}>{t(id)}</li>
      ))}
    </ol>
  );
}

/** A table by the answers that show it, else by what its model says it holds. */
function Named({ table }: { table: BiTable }) {
  const { locale } = useCopy();
  const name = `${table.schema}.${table.name}`;
  const said = table.answers?.map((a) => a[locale] ?? a.nb ?? a.en).filter(Boolean).join(". ") || table.description;
  return (
    <span>
      {said || name}
      {said && <span className="sv-small sv-below">{name}</span>}
    </span>
  );
}

function TableRows({ tables, busy, open }: { tables: BiTable[]; busy: boolean; open: (table: BiTable) => void }) {
  const { t } = useCopy();
  return (
    <ul className="sv-rows sv-connect-rows">
      {tables.map((table) => {
        const name = `${table.schema}.${table.name}`;
        return (
          <li key={name}>
            <Named table={table} />
            <Button small disabled={busy} aria-label={t("connect.tableau_open_named", { table: name })} onClick={() => open(table)}>
              {t("connect.tableau_open")}
            </Button>
          </li>
        );
      })}
    </ul>
  );
}

/** A phone or a tablet: the programs these ways lead to run on a computer. */
const onTouch = () => !!window.matchMedia?.("(hover: none) and (pointer: coarse)").matches;

const DETAILS = ["server", "port", "database", "username"] as const;

/** Where the numbers can be read from outside havn, and the one press that opens each tool on them. */
export default function Connect() {
  const { locale, t } = useCopy();
  const { data, failure, reload } = useLoad<BiConnection>(biConnection, [], () => pageKey("connect", locale));
  const tables = useLoad(biTables, [], () => pageKey("connect_tables", locale));
  const admin = useMe()?.role === "admin";
  const [touch] = useState(onTouch);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  if (!data) return <LoadState failure={failure} retry={reload} />;

  const state = biState(data);
  // With no way in from other machines, only a browser on the server's own machine has them.
  const works = state !== "off" && (state !== "local" || /^(localhost|127\.|\[?::1)/.test(window.location.hostname));
  const { postgres } = data;
  const fetchFile = async (path: string, name: string) => {
    setBusy(true);
    setProblem(null);
    try {
      await downloadBiFile(path, name);
    } catch {
      setProblem(t("connect.file_failed"));
    } finally {
      setBusy(false);
    }
  };
  const copy = async (key: string, text: string, from: Element | null) => {
    const done = await copyText(text, from as HTMLElement | null);
    setCopied(done ? key : null);
    setRefused(done ? null : key);
  };
  const said = (key: string, label: StringId) => t(copied === key ? "settings.copied" : refused === key ? "settings.copy_refused" : label);

  const all = tables.data?.tables ?? [];
  const finished = all.filter((x) => x.schema.toLowerCase() === "gold");
  const first = all.length > SHOWN_WHOLE && finished.length ? finished : all;
  const rest = all.filter((x) => !first.includes(x));
  const openTable = (table: BiTable) => fetchFile(tableauPath(table.schema, table.name), `${table.schema}.${table.name}.tds`);
  const values = { server: postgres.host ?? "", port: String(postgres.port ?? ""), database: postgres.database ?? "", username: data.username };

  const ways = (
    <>
      {works && (
        <>
          <section className="sv-section">
            <h2>Power BI</h2>
            <Button disabled={busy} onClick={() => fetchFile(powerBiPath(), "havn.pbids")}>
              {t("connect.powerbi_open")}
            </Button>
            <Steps ids={["connect.powerbi_1", "connect.powerbi_2", "connect.powerbi_3"]} />
          </section>
          <section className="sv-section">
            <h2>Tableau</h2>
            {tables.data === null ? (
              tables.failure ? (
                <p role="alert">
                  {t("connect.tableau_failed")}{" "}
                  <button type="button" className="sv-textlink" onClick={tables.reload}>
                    {t("action.retry")}
                  </button>
                </p>
              ) : (
                <Waiting label={t("connect.tableau_loading")} />
              )
            ) : all.length === 0 ? (
              <p>{t("connect.tableau_none")}</p>
            ) : (
              <>
                <p>{t("connect.tableau_text")}</p>
                <TableRows tables={first} busy={busy} open={openTable} />
                {rest.length > 0 && (
                  <Disclosure label={t("connect.tableau_more", { count: rest.length })}>
                    <TableRows tables={rest} busy={busy} open={openTable} />
                  </Disclosure>
                )}
                <Steps ids={["connect.tableau_1", "connect.tableau_2"]} />
              </>
            )}
          </section>
        </>
      )}
      <section className="sv-section">
        <h2>Excel</h2>
        <div className="sv-inline sv-made">
          <div className="sv-field">
            <label htmlFor="sv-connect-odata">{t("connect.excel_address")}</label>
            <input id="sv-connect-odata" readOnly value={data.odata.url} onFocus={(e) => e.target.select()} />
          </div>
          <Button onClick={() => copy("odata", data.odata.url, document.getElementById("sv-connect-odata"))}>
            {said("odata", "connect.excel_copy")}
          </Button>
        </div>
        <Steps ids={["connect.excel_1", "connect.excel_2", "connect.excel_3"]} />
      </section>
      {works && (
        <section className="sv-section">
          <h2>{t("connect.other_title")}</h2>
          <p>{t("connect.other_text")}</p>
          <ul className="sv-rows sv-connect-rows sv-connect-details">
            {DETAILS.map((key) => (
              <li key={key}>
                <span className="sv-small">{t(`connect.${key}`)}</span>
                <span>{values[key]}</span>
                <Button
                  small
                  aria-label={t("connect.copy_named", { what: t(`connect.${key}`).toLowerCase() })}
                  onClick={(e) => copy(key, values[key], e.currentTarget.previousElementSibling)}
                >
                  {said(key, "settings.copy")}
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );

  return (
    <div className="sv-page sv-connect">
      <Heading name={t(works ? "connect.title" : "connect.title_excel")} />
      <p className="sv-lead">{t("connect.text")}</p>
      {tables.data && !tables.data.kept && <p className="sv-small">{t("connect.groups")}</p>}
      {touch && <p className="sv-lead">{t("connect.touch")}</p>}
      {/* What is closed is told to those who can open it. */}
      {state !== "ready" && (works || admin) && (
        <p className="sv-line sv-connect-state">
          <Mark tone="warn" />
          <span>{t(`connect.state_${state}`)}</span>
        </p>
      )}
      {all.length > 0 && (
        <Disclosure label={t("connect.get", { count: all.length })}>
          <p>{t("connect.get_text")}</p>
          <ul className="sv-rows">
            {[...all].sort((a, b) => Number(!a.answers?.length) - Number(!b.answers?.length)).map((table) => (
              <li key={`${table.schema}.${table.name}`}>
                <Named table={table} />
              </li>
            ))}
          </ul>
        </Disclosure>
      )}
      {!!tables.data?.kept && <p className="sv-small">{t("connect.kept", { count: tables.data.kept })}</p>}
      {touch ? <Disclosure label={t("connect.touch_steps")}>{ways}</Disclosure> : ways}
      <ActionBar note={problem ?? undefined}>
        <ButtonLink href="/simple">
          {t("action.home")}
        </ButtonLink>
      </ActionBar>
    </div>
  );
}
