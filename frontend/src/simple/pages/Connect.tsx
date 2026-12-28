import { useState } from "react";
import { copyText } from "../../clipboard";
import { biConnection, biState, biTables, downloadBiFile, powerBiPath, tableauPath, type BiConnection, type BiTable } from "../../bi";
import { useCopy } from "../context";
import ActionBar from "../parts/ActionBar";
import Button, { ButtonLink } from "../parts/Button";
import Disclosure from "../parts/Disclosure";
import Heading from "../parts/Heading";
import LoadState from "../parts/LoadState";
import Waiting from "../../Waiting";
import Mark from "../parts/Mark";
import type { StringId } from "../strings";
import { pageKey } from "../seen";
import { useLoad } from "./useLoad";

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

function TableRows({ tables, busy, open }: { tables: BiTable[]; busy: boolean; open: (table: BiTable) => void }) {
  const { t } = useCopy();
  return (
    <ul className="sv-rows sv-connect-rows">
      {tables.map((table) => {
        const name = `${table.schema}.${table.name}`;
        return (
          <li key={name}>
            <span>
              {table.description || name}
              {table.description && <span className="sv-small sv-below">{name}</span>}
            </span>
            <Button small disabled={busy} aria-label={t("connect.tableau_open_named", { table: name })} onClick={() => open(table)}>
              {t("connect.tableau_open")}
            </Button>
          </li>
        );
      })}
    </ul>
  );
}

const DETAILS = ["server", "port", "database", "username"] as const;

/** Where the numbers can be read from outside havn, and the one press that opens each tool on them. */
export default function Connect() {
  const { locale, t } = useCopy();
  const { data, failure, reload } = useLoad<BiConnection>(biConnection, [], () => pageKey("connect", locale));
  const tables = useLoad<BiTable[]>(biTables, [], () => pageKey("connect_tables", locale));
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  if (!data) return <LoadState failure={failure} retry={reload} />;

  const state = biState(data);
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

  const all = tables.data ?? [];
  const finished = all.filter((x) => x.schema.toLowerCase() === "gold");
  const first = all.length > SHOWN_WHOLE && finished.length ? finished : all;
  const rest = all.filter((x) => !first.includes(x));
  const openTable = (table: BiTable) => fetchFile(tableauPath(table.schema, table.name), `${table.schema}.${table.name}.tds`);
  const values = { server: postgres.host ?? "", port: String(postgres.port ?? ""), database: postgres.database ?? "", username: data.username };

  return (
    <div className="sv-page sv-connect">
      <Heading name={t("connect.title")} />
      <p className="sv-lead">{t("connect.text")}</p>
      {state !== "ready" && (
        <p className="sv-line sv-connect-state">
          <Mark tone="warn" />
          <span>
            {t(`connect.state_${state}`)
              .split(/(--[a-z-]+)/)
              .map((part, i) => (part.startsWith("--") ? <code key={i}>{part}</code> : part))}
          </span>
        </p>
      )}
      {state !== "off" && (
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
      {state !== "off" && (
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
      <ActionBar note={problem ?? undefined}>
        <ButtonLink kind="primary" href="/simple">
          {t("action.home")}
        </ButtonLink>
      </ActionBar>
    </div>
  );
}
