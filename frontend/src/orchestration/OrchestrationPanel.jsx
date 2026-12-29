import React, { useState } from "react";
import { s } from "./styles";
import { PlanJobsTab } from "./PlanJobsTab";
import StartsList from "./StartsList";
import { JobResultsTab } from "./JobResultsTab";
import PlannedNotRun from "../PlannedNotRun";

/* =====================================================================
 * OrchestrationPanel — Plan Jobs (with inline row form, cron wizard,
 * DAG picker) + Job Results.
 *
 * NOTE: JSX text cannot contain \uXXXX escape sequences — they render
 * literally. For special characters, use actual UTF-8 chars or wrap in
 * {'\uXXXX'} expressions. We use literal chars throughout.
 * ================================================================= */

export default function OrchestrationPanel({ showConfirm, onOpenFile }) {
  const [subTab, setSubTab] = useState("plan-jobs");
  return (
    <div style={s.container}>
      <div style={s.header}>
        <div className="havn-tabs" style={s.tabs} role="tablist" aria-label="Orchestration views">
          {[
            { id: "plan-jobs", label: "Plan Jobs" },
            { id: "job-results", label: "Job Results" },
            { id: "starts", label: "Schedules" },
          ].map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={subTab === t.id}
              style={{ ...s.tab, ...(subTab === t.id ? s.tabActive : {}) }}
              onClick={() => setSubTab(t.id)}
            >
              {t.label}
            </button>
          ))}
        </div>
      </div>
      <PlannedNotRun />
      {subTab === "plan-jobs" && <PlanJobsTab onOpenFile={onOpenFile} onSwitchToResults={() => setSubTab("job-results")} showConfirm={showConfirm} />}
      {subTab === "starts" && <div style={{ padding: 16 }}><StartsList /></div>}
      {subTab === "job-results" && <JobResultsTab showConfirm={showConfirm} />}
    </div>
  );
}
