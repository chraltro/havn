import { SECTION_DEFAULT, pathToTab } from "../navigation";
import { lazyWithPreload, preloadAll } from "../lazyLoad";
import { readAhead } from "../api";
import { together } from "../parts";

/* ------------------------------------------------------------------ */
/* Code-split pages                                                    */
/* ------------------------------------------------------------------ */

// The shell (header, nav rail, sidebar, output panel, command palette) and
// the Home page are in the first download. Every other page, the editor and
// the agent sidebar are fetched the first time they are needed; see
// lazyLoad.jsx for how they are preloaded before that.
export const Editor = lazyWithPreload(() => import("../editor/Editor"));
export const ModelWorkbench = lazyWithPreload(() => import("../ModelWorkbench"));
export const NotebookPanel = lazyWithPreload(() => import("../NotebookPanel"));
export const ModelNotebookView = lazyWithPreload(() => import("../ModelNotebookView"));
export const NewModelDialog = lazyWithPreload(() => import("../NewModelDialog"));
export const SortableTable = lazyWithPreload(() => import("../SortableTable"));
export const QueryPanel = lazyWithPreload(() => import("../query/QueryPanel"));
export const TablesPanel = lazyWithPreload(() => import("../TablesPanel"));
export const HistoryPanel = lazyWithPreload(() => import("../HistoryPanel"));
export const DAGPanel = lazyWithPreload(() => import("../dag/DAGPanel"));
export const SentinelPanel = lazyWithPreload(() => import("../SentinelPanel"));
export const DiffPanel = lazyWithPreload(() => import("../DiffPanel"));
export const DocsPanel = lazyWithPreload(() => import("../DocsPanel"));
export const DataSourcesPanel = lazyWithPreload(() => import("../datasources/DataSourcesPanel"));
export const ShipPanel = together.tabs?.Ship ?? lazyWithPreload(() => import("../OwnShip"));
export const SettingsPanel = lazyWithPreload(() => import("../SettingsPanel"));
export const MaskingPanel = lazyWithPreload(() => import("../MaskingPanel"));
export const GovernancePanel = together.tabs?.Governance;
export const TidyPanel = lazyWithPreload(() => import("../tidy/TidyPanel"));
export const WhyPanel = lazyWithPreload(() => import("../why/WhyPanel"));
export const QualityPanel = lazyWithPreload(() => import("../QualityPanel"));
export const UnitTestsPanel = lazyWithPreload(() => import("../UnitTestsPanel"));
export const PerformancePanel = lazyWithPreload(() => import("../PerformancePanel"));
export const LivePanel = lazyWithPreload(() => import("../LivePanel"));
export const AskPanel = lazyWithPreload(() => import("../AskPanel"));
export const WikiPanel = lazyWithPreload(() => import("../WikiPanel"));
export const GitReviewsPanel = lazyWithPreload(() => import("../GitReviewsPanel"));
export const OrchestrationPanel = lazyWithPreload(() => import("../orchestration/OrchestrationPanel"));
export const ResourcePanel = lazyWithPreload(() => import("../ResourcePanel"));
export const ReportsPanel = lazyWithPreload(() => import("../ReportsPanel"));
export const DashboardsPage = lazyWithPreload(() => import("../DashboardsSection"));
export const AgentSidebar = lazyWithPreload(() => import("../agent/AgentSidebar"));

// What each tab renders, so its chunks can be fetched before it is shown.
// The Editor tab lists everything it can show at once: fetched together, the
// workbench and the editor inside it arrive in parallel, not one after the
// other.
const TAB_CHUNKS = {
  Editor: [Editor, ModelWorkbench, NotebookPanel, SortableTable],
  Query: [QueryPanel],
  Tables: [TablesPanel],
  Runs: [HistoryPanel],
  DAG: [DAGPanel],
  "Schema drift": [SentinelPanel],
  Diff: [DiffPanel],
  Docs: [DocsPanel],
  "Data Sources": [DataSourcesPanel],
  Ship: [ShipPanel],
  Settings: [SettingsPanel],
  Masking: [MaskingPanel],
  ...(GovernancePanel && { Governance: [GovernancePanel] }),
  Quality: [QualityPanel],
  "Tidy up models": [TidyPanel],
  "What havn did": [WhyPanel],
  "Unit Tests": [UnitTestsPanel],
  Performance: [PerformancePanel],
  Live: [LivePanel],
  Ask: [AskPanel],
  Wiki: [WikiPanel],
  Git: [GitReviewsPanel, ...(together.Reviews ? [together.Reviews] : [])],
  Orchestration: [OrchestrationPanel],
  Resources: [ResourcePanel],
  Reports: [ReportsPanel],
  Dashboards: [DashboardsPage],
};

// What each page asks the server for first. Read while the pointer is still on
// its way to the click, so that the page opens with its contents. A path that
// is not here only means that the page asks for it itself.
const TAB_READS = {
  Overview: ["/home"],
  Query: ["/tables"],
  Tables: ["/masking/policies", "/docs/structured"],
  Runs: ["/history/runs?limit=100", "/history?limit=500"],
  DAG: ["/dag"],
  Docs: ["/docs/structured"],
  "Data Sources": ["/connectors/available", "/connectors", "/connectors/health"],
  Ship: together.tabs?.Ship ? ["/prs", "/branch"] : ["/branch"],
  Settings: ["/lint/config", "/scheduler/starts", "/config/database"],
  Masking: ["/masking/methods", "/masking/policies"],
  Governance: ["/governance/row-policies", "/governance", "/tables"],
  Quality: ["/freshness?max_hours=24", "/profiles", "/assertions?limit=100", "/contracts", "/contracts/history", "/anomalies?limit=100"],
  "Unit Tests": ["/unit-tests"],
  Performance: ["/perf/summary?days=7"],
  Live: ["/live/status"],
  Ask: ["/ask/status"],
  Wiki: ["/wiki"],
  Git: ["/git/status", "/git/branches"],
  Orchestration: ["/jobs"],
  Reports: ["/reports", "/reports/capabilities"],
  Dashboards: ["/dashboards", "/dashboards/templates"],
};

/** What only some roles may read. */
const NEEDS = { "/masking/policies": "write", "/governance/row-policies": "manage_users" };

/** Start fetching what `tab` shows and what it will ask for: the pointer or the focus is on its way there. */
export function prepareTab(tab, can) {
  const reads = TAB_READS[String(tab || "").split(":")[0]] || [];
  readAhead(reads.filter((path) => !NEEDS[path] || can?.(NEEDS[path])));
  return preloadTab(tab);
}

/** Start fetching the page a nav-rail destination opens on, with its contents. */
export function prepareSection(id, can) {
  if (id === "agent") preloadAll([AgentSidebar]);
  else prepareTab(SECTION_DEFAULT[id], can);
}

/** Start fetching every page's code. */
export function preloadEverything() {
  return preloadAll(Object.values(TAB_CHUNKS).flat());
}

/** Start fetching what `tab` shows ("Quality:Contracts" counts as Quality). */
export function preloadTab(tab) {
  return preloadAll(TAB_CHUNKS[String(tab || "").split(":")[0]]);
}

// Opened straight on a page (/observe/quality, a bookmark, a reload): start
// fetching it now, while the auth check runs, instead of after it.
if (typeof window !== "undefined") {
  if (new URLSearchParams(window.location.hash.replace(/^#/, "")).get("embed") === "true") preloadAll([DashboardsPage]);
  else prepareTab(pathToTab(window.location.pathname));
}
