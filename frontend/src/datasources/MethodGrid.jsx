import { rememberView } from "../simple/entry";
import { st } from "./styles";

/** The ways data comes in. */
export const METHODS = [
  { to: "file", label: "Upload file", desc: "Import an Excel, CSV, Parquet, or JSON file as a one-time load." },
  { to: "database", label: "Database Import", desc: "Import a table from PostgreSQL, MySQL or SQLite, or go on to Snowflake, BigQuery, Databricks or Redshift." },
  { to: "connector-catalog", label: "Recurring Connector", desc: "Set up a scheduled sync from databases, APIs, or other sources." },
];

/** For an account without Python: a file goes through the simple view, and what connects a system is not for them. */
function FileOnly({ simpleView }) {
  return (
    <p style={{ ...st.methodDesc, maxWidth: 560, marginBottom: 16 }}>
      {simpleView && <>
        <a href="/simple/sources" style={{ color: "var(--havn-accent)" }} onClick={() => rememberView("simple")}>Upload a file in the simple view</a>{" "}
      </>}
      This account cannot run Python, so an administrator connects databases and other systems.
    </p>
  );
}

/** What an empty page offers. With something connected the same stands under Add data. */
export function MethodGrid({ setView, noPython, simpleView }) {
  if (noPython) return <FileOnly simpleView={simpleView} />;
  return (
    <div style={st.methods}>
      <p style={st.homeDesc}>Bring data into your warehouse from files, databases, or recurring connectors.</p>
      {METHODS.map((m) => (
        <button key={m.to} type="button" className="havn-line-button" aria-label={m.label} onClick={() => setView(m.to)}>
          <b>{m.label}</b><span>{m.desc}</span>
        </button>
      ))}
    </div>
  );
}
