import { SECTION_DEFAULT, pathToTab } from "../navigation";
import { lazyWithPreload, preloadAll } from "../lazyLoad";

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
export const ShipPanel = lazyWithPreload(() => import("../ShipPanel"));
export const SettingsPanel = lazyWithPreload(() => import("../SettingsPanel"));
export const MaskingPanel = lazyWithPreload(() => import("../MaskingPanel"));
export const GovernancePanel = lazyWithPreload(() => import("../GovernancePanel"));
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
  Sentinel: [SentinelPanel],
  Diff: [DiffPanel],
  Docs: [DocsPanel],
  "Data Sources": [DataSourcesPanel],
  Ship: [ShipPanel],
  Settings: [SettingsPanel],
  Masking: [MaskingPanel],
  Governance: [GovernancePanel],
  Quality: [QualityPanel],
  "Unit Tests": [UnitTestsPanel],
  Performance: [PerformancePanel],
  Live: [LivePanel],
  Ask: [AskPanel],
  Wiki: [WikiPanel],
  Git: [GitReviewsPanel],
  Orchestration: [OrchestrationPanel],
  Resources: [ResourcePanel],
  Reports: [ReportsPanel],
  Dashboards: [DashboardsPage],
};

/** Start fetching what `tab` shows ("Quality:Contracts" counts as Quality). */
export function preloadTab(tab) {
  return preloadAll(TAB_CHUNKS[String(tab || "").split(":")[0]]);
}

/** Start fetching the page a nav-rail destination opens on. */
export function preloadSection(id) {
  if (id === "agent") preloadAll([AgentSidebar]);
  else preloadTab(SECTION_DEFAULT[id]);
}

// Opened straight on a page (/observe/quality, a bookmark, a reload): start
// fetching it now, while the auth check runs, instead of after it.
if (typeof window !== "undefined") {
  if (new URLSearchParams(window.location.hash.replace(/^#/, "")).get("embed") === "true") preloadAll([DashboardsPage]);
  else preloadTab(pathToTab(window.location.pathname));
}
