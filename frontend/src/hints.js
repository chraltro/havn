/**
 * Contextual hint definitions.
 *
 * Each hint has:
 *   id          - Unique, stable string used as localStorage key
 *   text        - One sentence, max ~120 chars
 *   action      - Optional { label, navigate } or { label, callback }
 *   target      - CSS selector for positioning (data-havn-hint attribute)
 *   priority    - Lower number = higher priority in the queue
 *   condition   - Function(hintState) => boolean
 *   repeatable  - If true, uses timestamp cooldown instead of permanent dismiss
 *   autoDismissMs - Override auto-dismiss timeout (default 15000)
 */
export const HINTS = [
  {
    id: "first-pipeline-complete",
    text: "Pipeline complete. Use the Diff tab next time to preview what changes before you run.",
    action: { label: "Open diff", navigate: "Diff" },
    target: "[data-havn-hint='run-summary']",
    priority: 5,
    condition: (s) => !!s.pipelineJustCompleted,
  },
  {
    id: "first-editor-save",
    text: "Nice. For a SQL model, Build model under the editor rebuilds just that model, and Build + downstream also rebuilds everything that reads from it.",
    action: null,
    target: "[data-havn-hint='editor-toolbar']",
    priority: 8,
    condition: (s) => !!s.firstFileEdited,
  },
  {
    id: "query-panel-intro",
    text: "Use the schema sidebar on the left to browse tables. Click any table name to insert it into your query.",
    action: null,
    target: "[data-havn-hint='query-sidebar']",
    priority: 7,
    condition: (s) => !!s.queryPanelOpened && !!s.warehouseHasTables,
  },
  {
    id: "first-connector-done",
    text: "Connector ready. It will sync on the schedule you set. You can also trigger a manual sync anytime from Data Sources.",
    action: null,
    target: "[data-havn-hint='connector-list']",
    priority: 6,
    condition: (s) => !!s.firstConnectorDone,
  },
  {
    id: "connector-stale",
    text: "One or more connectors haven't synced in over a week. Check the scheduler or run a manual sync.",
    action: { label: "View connectors", navigate: "Data Sources" },
    target: "[data-havn-hint='connector-health']",
    priority: 3,
    repeatable: true,
    condition: (s) => !!s.connectorStale,
  },
  {
    id: "git-detected",
    text: "havn detected a git repo. Try `havn status` in your terminal or check the Diff tab to see data changes across branches.",
    action: { label: "Open diff", navigate: "Diff" },
    target: "[data-havn-hint='git-status']",
    priority: 9,
    condition: (s) => !!s.gitDetected,
  },
  {
    id: "uncommitted-changes",
    text: "You have uncommitted changes. Run `havn checkpoint` to commit with an auto-generated message.",
    action: null,
    target: "[data-havn-hint='git-status']",
    priority: 4,
    condition: (s) => !!s.gitDirty && !!s.pipelineRanThisSession,
  },
  {
    id: "diff-has-changes",
    text: "These are the rows that would change. Review them before running the pipeline to catch issues early.",
    action: null,
    target: "[data-havn-hint='diff-results']",
    priority: 8,
    condition: (s) => !!s.hasDiffChanges,
  },
  {
    id: "dag-intro",
    text: "This shows how your models depend on each other. Click a node to see its columns and lineage, double-click it to open its file.",
    action: null,
    target: "[data-havn-hint='dag-canvas']",
    priority: 10,
    condition: (s) => !!s.dagOpened,
  },
  {
    id: "tables-click-columns",
    text: "Click any column chip to sort the preview. Use 'Query this table' to explore further.",
    action: null,
    target: "[data-havn-hint='columns-bar']",
    priority: 9,
    condition: (s) => !!s.firstTableSelected,
  },
  {
    id: "keyboard-shortcuts",
    text: "Tip: use Alt+1 through Alt+6 to switch between sections quickly.",
    action: null,
    target: "[data-havn-hint='tab-bar']",
    priority: 12,
    condition: (s) => (s.tabSwitchCount || 0) >= 5,
  },
  {
    id: "overview-no-runs",
    text: "You have data in the warehouse but haven't run a pipeline yet. Set up transforms to build your silver and gold layers.",
    action: { label: "Open editor", navigate: "Editor" },
    target: "[data-havn-hint='pipeline-health']",
    priority: 6,
    condition: (s) => !!s.overviewNoRuns && !!s.warehouseHasTables,
  },
];
