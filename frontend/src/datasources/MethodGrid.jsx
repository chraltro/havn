import React from "react";
import { clickable } from "../a11y";
import { rememberView } from "../simple/entry";
import { st } from "./styles";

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

export function MethodGrid({ setView, noPython, simpleView }) {
  if (noPython) return <FileOnly simpleView={simpleView} />;
  return (
    <div className="havn-one-col" style={st.methodGrid}>
      <div style={st.methodCard} onClick={() => setView("file")} {...clickable(() => setView("file"), "Upload file")}
        onMouseEnter={(e) => e.currentTarget.style.borderColor = "var(--havn-accent)"}
        onMouseLeave={(e) => e.currentTarget.style.borderColor = ""}>
        <div style={st.methodIcon}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
            <path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4" />
            <polyline points="17 8 12 3 7 8" />
            <line x1="12" y1="3" x2="12" y2="15" />
          </svg>
        </div>
        <div style={st.methodName}>Upload file</div>
        <div style={st.methodDesc}>
          Import an Excel, CSV, Parquet, or JSON file as a one-time load.
        </div>
      </div>
      <div style={st.methodCard} onClick={() => setView("database")} {...clickable(() => setView("database"), "Database Import")}
        onMouseEnter={(e) => e.currentTarget.style.borderColor = "var(--havn-accent)"}
        onMouseLeave={(e) => e.currentTarget.style.borderColor = ""}>
        <div style={st.methodIcon}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
            <ellipse cx="12" cy="5" rx="9" ry="3" />
            <path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3" />
            <path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5" />
          </svg>
        </div>
        <div style={st.methodName}>Database Import</div>
        <div style={st.methodDesc}>
          Import a table from PostgreSQL, MySQL or SQLite, or go on to Snowflake, BigQuery, Databricks or Redshift.
        </div>
      </div>
      <div style={st.methodCard} onClick={() => setView("connector-catalog")} {...clickable(() => setView("connector-catalog"), "Recurring Connector")}
        onMouseEnter={(e) => e.currentTarget.style.borderColor = "var(--havn-accent)"}
        onMouseLeave={(e) => e.currentTarget.style.borderColor = ""}>
        <div style={st.methodIcon}>
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
            <polyline points="23 4 23 10 17 10" />
            <path d="M20.49 15a9 9 0 11-2.12-9.36L23 10" />
          </svg>
        </div>
        <div style={st.methodName}>Recurring Connector</div>
        <div style={st.methodDesc}>
          Set up a scheduled sync from databases, APIs, or other sources.
        </div>
      </div>
    </div>
  );
}
