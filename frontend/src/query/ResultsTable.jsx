import React from "react";
import Elapsed from "../Elapsed";
import SortableTable from "../SortableTable";
import { DEFAULT_LIMIT } from "./sqlText";
import { st } from "./styles";
import { formatElapsed } from "./format";

export function ResultsTable({ setLimitEnabled, results, runSeq, queryRunning, runQuery, since, older }) {
  return (
    <div className="havn-query-results" style={queryRunning ? { ...st.results, ...st.resultsStale } : st.results} aria-busy={queryRunning}>
      <div style={st.resultsHeader}>
        <span style={st.resultsCount}>{results.rows.length.toLocaleString()} row{results.rows.length !== 1 ? "s" : ""}</span>
        <span style={st.resultsSep}>&middot;</span>
        <span>{results.columns.length} col{results.columns.length !== 1 ? "s" : ""}</span>
        {typeof results.elapsedMs === "number" && (
          <>
            <span style={st.resultsSep}>&middot;</span>
            <span title="Time from Run to rows on screen, including the transfer">{formatElapsed(results.elapsedMs)}</span>
          </>
        )}
        {results.truncated && (
          results.autoLimited ? (
            <span style={st.resultsTruncated}>
              First {results.rows.length.toLocaleString()} rows (LIMIT {DEFAULT_LIMIT} is on)
              {!queryRunning && (
                <button
                  type="button"
                  style={st.resultsTruncatedBtn}
                  onClick={() => { setLimitEnabled(false); runQuery({ limit: false }); }}
                  title={`Turn off the automatic LIMIT ${DEFAULT_LIMIT} and run again`}
                >
                  Run without limit
                </button>
              )}
            </span>
          ) : (
            <span
              style={st.resultsTruncated}
              title="The browser shows at most this many rows. Export CSV writes every row."
            >
              First {results.rows.length.toLocaleString()} rows shown, more not loaded (Export CSV has all of them)
            </span>
          )
        )}
        {older && !queryRunning && <span style={st.resultsTruncated}>From before your last change to the query</span>}
        {queryRunning && <span style={st.resultsRunning}>Running query… {since && <Elapsed since={since} />}</span>}
      </div>
      <div style={st.resultsBody}>
        {/* Keyed per result: sort, filters and pinned columns belong to
            the result they were set on, not to the next query's columns. */}
        <SortableTable key={runSeq} fill columns={results.columns} rows={results.rows} columnTypes={results.column_types} hiddenColumns={results.masked} />
      </div>
    </div>
  );
}
