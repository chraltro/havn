import type { Choices } from "./filters/words";
import { viewAs } from "./viewAs";

// ---- Type definitions ----

export interface AuthStatus {
  auth_enabled: boolean;
  needs_setup?: boolean;
  /** Creating the first account also takes the code the server was started with. */
  setup_code_required?: boolean;
}

export interface UserInfo {
  username: string;
  role: string;
  display_name?: string;
  attributes?: Record<string, unknown>;
}

export interface LoginResult {
  token: string;
  username: string;
  role: string;
}

export interface TableInfo {
  schema: string;
  name: string;
  type: string;
  column_count?: number;
  row_count?: number;
}

export interface TableDescription {
  schema: string;
  name: string;
  columns: ColumnInfo[];
  row_count?: number;
}

export interface ColumnInfo {
  name: string;
  type: string;
  nullable?: boolean;
}

/** One declared model unit test, from GET /api/unit-tests. */
export interface UnitTestInfo {
  name: string;
  model: string;
  description?: string;
  source_path?: string;
  given?: { ref: string; columns: Record<string, string>; row_count: number }[];
  expected_row_count?: number;
  ordered?: boolean;
}

/** One test outcome from POST /api/unit-tests/run. */
export interface UnitTestResult {
  name: string;
  model: string;
  status: "pass" | "fail" | "error";
  duration_ms: number;
  message: string;
  source_path?: string;
  columns: string[];
  missing_rows: Record<string, unknown>[];
  unexpected_rows: Record<string, unknown>[];
  missing_count: number;
  unexpected_count: number;
  warnings: string[];
}

export interface UnitTestRunResult {
  results: UnitTestResult[];
  load_errors: string[];
  duration_ms: number;
  passed: number;
  failed: number;
  errored: number;
  ok: boolean;
}

/** A model as listed by GET /api/models. */
export interface ModelInfo {
  name: string;
  schema: string;
  full_name: string;
  materialized?: string;
  depends_on?: string[];
  path?: string;
}

/** One diagnostic from POST /api/bind. Coordinates are 1-based file positions. */
export interface BindError {
  severity: "error" | "warning";
  message: string;
  /** null means the diagnostic applies to the whole file. */
  line: number | null;
  col: number | null;
  end_line: number | null;
  end_col: number | null;
  source: "bind" | "validate";
}

/** Result of a shadow bind of an unsaved buffer against the warehouse catalog. */
export interface BindResult {
  model: string | null;
  ok: boolean;
  errors: BindError[];
  /** Inferred output schema of the model. */
  columns: ColumnInfo[];
  /** Schema of each upstream relation, keyed by "schema.table". */
  upstream: Record<string, ColumnInfo[]>;
  duration_ms: number;
}

/**
 * One place a column is written, from the rename index.
 *
 * `start` and `end` are 0-based character offsets into the file, `end`
 * exclusive, so `content.slice(start, end)` is the identifier.
 */
export interface RenameSite {
  /** Model full_name, or "" for a YAML site that belongs to no model. */
  model: string;
  path: string;
  line: number;
  col: number;
  start: number;
  end: number;
  /** select, where, join, group, order, having, qualify, window or yaml. */
  clause: string;
  /** definition, reference, alias or yaml. */
  kind: string;
  /** False when the index could not attribute the mention to one relation. */
  resolved: boolean;
  text: string;
  needs_alias: boolean;
}

/** Something the rename index saw and refuses to rename around. */
export interface RenameBlocker {
  reason: string;
  model: string;
  path: string;
  message: string;
  line: number | null;
}

export interface RenameReferences {
  model: string;
  column: string;
  sites: RenameSite[];
  blocked: RenameBlocker[];
  models: string[];
}

/** One splice: replace `old_text` at [start, end) with `new_text`. */
export interface RenameEdit {
  path: string;
  start: number;
  end: number;
  old_text: string;
  new_text: string;
  kind: string;
  model: string;
  line: number;
}

/** A file the rename touches, with the content it would get. */
export interface RenameFileContent {
  path: string;
  content: string;
  /** Hash of what is on disk now, handed back to /apply as the conflict check. */
  file_hash: string;
}

export interface RenamePlan {
  model: string;
  column: string;
  new_name: string;
  sites: RenameSite[];
  blocked: RenameBlocker[];
  edits: RenameEdit[];
  files: RenameFileContent[];
  /** Set when the rename was refused; `edits` is then empty. */
  error?: string;
}

export interface RenameApplyResult {
  status: string;
  model: string;
  column: string;
  new_name: string;
  blocked: RenameBlocker[];
  files: { path: string; file_hash: string }[];
}

/** One CTE found in a buffer by POST /api/sql/ctes. */
export interface CteInfo {
  name: string;
  start_line: number;
  end_line: number;
  /** Complete "WITH ... SELECT * FROM <name>" query, without a LIMIT. */
  preview_sql: string;
}

export interface CteListResult {
  ctes: CteInfo[];
  /** Index into `ctes` of the CTE containing the requested line, if any. */
  active: number | null;
}

export interface QueryResult {
  columns: string[];
  rows: unknown[][];
  row_count?: number;
  truncated?: boolean;
  column_types?: string[];
  limit?: number;
  offset?: number;
}

/** Named values bound to $name placeholders via DuckDB prepared statements. */
export interface SavedQuery { name: string; sql: string; saved_at: string }
export interface QueryStore {
  history: { sql: string; ts: string; status: "ok" | "failed" | "stopped" | "kept"; params?: QueryParams; duration_ms?: number; rows?: number; error?: string }[];
  saved: SavedQuery[];
  days: number;
}
export type QueryParams = Record<string, string | number | boolean | null>;

export interface TransformResult {
  results: Record<string, string>;
}

export interface ScriptResult {
  status: string;
  duration_ms: number;
  log_output?: string;
  error?: string;
  rows_affected?: number;
}

export interface StreamStep {
  action: string;
  results?: Record<string, string> | ScriptResult[];
}

export interface StreamResult {
  steps: StreamStep[];
  duration_seconds?: number;
}

export interface LintViolation {
  file: string;
  line: number;
  col: number;
  code: string;
  description: string;
  fixable?: boolean;
}

export interface LintResult {
  violations: LintViolation[];
  count: number;
  fixed?: number;
  content?: string;
}

// ---- Dashboard types ----

export interface Dashboard {
  id: string;
  name: string;
  description: string;
  created_by: string;
  updated_by?: string;
  created_at: string;
  updated_at: string;
  is_template: boolean;
  widget_count: number;
}

export interface DashboardWidget {
  id: string;
  widget_type: string;
  chart_type: string | null;
  title: string;
  sql_query: string | null;
  source?: "sql" | "answer" | "metric";
  source_ref?: string | null;
  config: Record<string, unknown>;
  position: { x: number; y: number; w: number; h: number };
  filters: unknown[];
  cache_ttl: number;
  sort_order: number;
  created_at: string;
}

export interface DashboardFull extends Dashboard {
  layout: Record<string, unknown>;
  filters: unknown[];
  settings: Record<string, unknown>;
  widgets: DashboardWidget[];
  /** Whether somebody has decided where each widget stands; otherwise they stand beside each other as they fit. */
  arranged?: boolean;
  theme?: Record<string, string> | null;
  /** Widgets whose page is gone. Nobody sees them. */
  on_no_page?: string[];
  /** What a new widget begins with, after the others. */
  look?: Record<string, unknown>;
  steps?: DashboardSteps;
}

/** How many changes can be taken back and made again, and what the next one was. */
export interface DashboardSteps {
  undo: number;
  redo: number;
  undo_what?: string;
  redo_what?: string;
}

export interface DashboardExport {
  dashboard: Record<string, unknown>;
  widgets: Record<string, unknown>[];
  version: number;
}

/** A mark that is pressed in a chart. */
export type Pressed = { widget: string; column: string; value: unknown };

export interface WidgetQueryResult {
  columns: string[];
  rows: unknown[][];
  row_count: number;
  error?: string;
}

/** A published-dashboard link (GET/POST /api/dashboards/{id}/shares). */
export interface DashboardShare {
  id: string;
  dashboard_id: string;
  dashboard_name?: string | null;
  mode: "signed_in" | "public";
  label: string;
  token_hint?: string | null;
  view_as_user?: string | null;
  view_as_role?: string | null;
  expires_at?: string | null;
  revoked_at?: string | null;
  created_by: string;
  created_at?: string | null;
  last_viewed_at?: string | null;
  view_count: number;
  status: "active" | "expired" | "revoked";
  /** Path of the published page; only known for signed-in links and at public-link creation. */
  path?: string | null;
  url?: string;
  /** Present once, in the response that creates a public link. */
  token?: string;
  embed_html?: string;
}

export interface ShareCreate {
  mode: "signed_in" | "public";
  label?: string;
  expires_in_days?: number;
  view_as_user?: string;
  view_as_role?: "viewer" | "editor" | "admin";
}

export interface Freshness {
  as_of: string | null;
  newest: string | null;
  models: { name: string; last_built_at: string | null }[];
  unknown: string[];
  model_count?: number;
}

/** The SQL-free definition a published page renders. */
export interface PublishedDashboard {
  dashboard: {
    id: string;
    name: string;
    description: string;
    layout: Record<string, unknown>;
    filters: { id: string; label: string; type: string; column: string; has_options?: boolean; options?: string[] }[];
    settings: { parameters: { name: string; label?: string; type?: string; default?: unknown }[] };
    widgets: { id: string; widget_type: string; chart_type?: string; title: string; config: Record<string, unknown>; position: Record<string, number>; sort_order: number; has_query: boolean }[];
  };
  share: { mode: "signed_in" | "public"; label: string; expires_at: string | null };
  viewer: { username: string | null };
  freshness: Freshness;
}

export interface ReportCondition {
  widget_id: string;
  op: "gt" | "gte" | "lt" | "lte" | "eq" | "ne" | "has_rows" | "no_rows";
  column?: string;
  value?: number;
}

export interface Report {
  id: string;
  name: string;
  dashboard_id: string;
  dashboard_name?: string | null;
  widget_id?: string | null;
  schedule?: string | null;
  enabled: boolean;
  owner: string;
  recipients: { email: string[]; slack: string[] };
  formats: ("pdf" | "png" | "csv")[];
  filters: Record<string, unknown>;
  parameters: Record<string, unknown>;
  condition?: ReportCondition | null;
  subject: string;
  message: string;
  last_run_at?: string | null;
  last_status?: "sent" | "skipped" | "failed" | "partial" | null;
  last_error?: string | null;
  next_run_at?: string | null;
}

export interface ReportDelivery {
  id: string;
  report_id: string;
  trigger: string;
  status: "sent" | "skipped" | "failed" | "partial";
  condition_met: boolean | null;
  channels: { channel: string; target: string; status: string; error?: string }[];
  summary: { kpis?: { label: string; display: string }[]; condition?: string | null };
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface ReportPreview {
  subject: string;
  html: string;
  text: string;
  condition_met: boolean;
  condition: { met: boolean; description: string } | null;
  attachments: { filename: string; type: string; bytes: number }[];
  notes: string[];
}

export interface ReportCapabilities {
  charts: boolean;
  email_configured: boolean;
  slack_default_configured: boolean;
  base_url: string | null;
  allowed_recipient_domains: string[];
  formats: string[];
}

export interface FileEntry {
  path: string;
  type: string;
  children?: FileEntry[];
}

export interface FileContent {
  content: string;
  language: string;
  path?: string;
  /** Hash of the content on disk; send it back as saveFile's expectedHash. */
  file_hash?: string;
}

export interface FileVersion {
  id: string;
  at: string;
  by: string | null;
  how: "saved" | "outside" | "deleted" | "commit";
  message?: string;
  lines: number | null;
  /** It held a password or a token, so its text was not kept. */
  withheld: boolean;
  current: boolean;
}

export interface OutputEntry {
  type: "info" | "error" | "warn" | "log" | "success";
  message: string;
  ts: string;
}

export interface ModelResult {
  name: string;
  result: string;
}

export interface RunSummary {
  type: "transform" | "stream" | "lint" | "script" | "contracts";
  status: "success" | "failed";
  models: ModelResult[];
  totalRows: number;
  /** The checks the built models have, all together. Left out when none ran. */
  checks?: { passed: number; failed: number };
  duration: number;
  errors: number;
  /** What went wrong, in the order it was reported: a model or script by name, or no name for the run itself. */
  failures?: RunFailure[];
  pipelineRunId?: string | null;
  /** The model or selector that was built, when one was. */
  asked?: string;
  /** The run itself, the same for everybody who sees it. */
  key?: string;
  /** Its failures were on the server's list of what fails now. */
  seen?: boolean;
}

export interface RunFailure {
  name: string;
  error: string;
  line?: number;
  /** The file to open for it, when the name alone does not say. */
  file?: string;
}

export interface PipelineRun {
  pipeline_run_id: string;
  run_type: string;
  target: string;
  started_at: string | null;
  status: string;
  total_duration_ms: number;
  model_count: number;
  success_count: number;
  error_count: number;
  skipped_count: number;
  total_rows: number;
  /** The job or stream it was, when it was one. */
  name?: string | null;
  trigger?: string | null;
  started_by?: string | null;
  planned_for?: string | null;
}

/** A run or a query at this moment. */
export interface RunningItem {
  id: string;
  kind: "run" | "query";
  label: string;
  trigger: string;
  started_by: string | null;
  planned_for: string | null;
  seconds: number;
  can_stop: boolean;
  stopping: boolean;
  /** A planned run that waits until another one has ended. */
  waiting?: boolean;
}

/** One planned time of a stream, a job or a report, and what came of it. */
export interface ScheduleFire {
  id: string;
  kind: string;
  name: string;
  scheduled_for: string;
  status: string;
  error: string | null;
}

export interface RunComparison {
  models: RunComparisonModel[];
  previous_run_id: string | null;
}

export interface RunComparisonModel {
  target: string;
  duration_ms: number | null;
  rows_affected: number | null;
  status: string;
  prev_duration_ms: number | null;
  prev_rows_affected: number | null;
  prev_status: string | null;
  is_new: boolean;
}

export interface SecretEntry {
  key: string;
  is_set: boolean;
  masked_value: string;
  /** Null for one written straight into the file. */
  changed_by?: string | null;
  changed_at?: string | null;
}

export interface UserEntry {
  username: string;
  role: string;
  display_name?: string;
  created_at?: string;
  last_login?: string;
  attributes?: Record<string, unknown>;
}

export interface StreamConfig {
  description?: string;
  schedule?: string;
  steps: { ingest?: string[]; transform?: string[]; export?: string[] }[];
}

// ---- Orchestration job types ----

/** Who is told when a run fails. An address is only the machine it is on. */
export interface AlertSettings {
  told: string[];
  addresses: { slack: string | null; webhook: string | null; heartbeat: string | null };
  on_success: boolean;
  on_failure: boolean;
  on_assertion_failure: boolean;
  not_started_minutes: number;
  heartbeat: { minutes: number; internal: boolean; last_ok: string | null; problem: string | null };
  mail_ready: boolean;
  email_count: number;
  email_to?: string[];       // for those who may write
  mail?: MailServer & { password_saved: boolean };   // for those who may set secrets
}

/** What may be saved: what is left out stays, and an empty address takes the channel away. */
export interface AlertChanges {
  slack_webhook_url?: string;
  webhook_url?: string;
  on_success?: boolean;
  on_failure?: boolean;
  on_assertion_failure?: boolean;
  email_to?: string[];
  not_started_minutes?: number;
  heartbeat_url?: string;
  heartbeat_minutes?: number;
  heartbeat_internal?: boolean;
}

export interface MailServer {
  host: string;
  port: number;
  encryption: "starttls" | "tls" | "none";
  username: string;
  from_address: string;
}

export interface OrchestrationJob {
  name: string;
  target: string;            // legacy single-target (= targets[0])
  targets: string[];         // preferred multi-target list
  resolve: string;
  cron: string;              // legacy single-schedule (= schedules[0])
  schedules: string[];       // preferred multi-schedule list
  tags: string[];
  enabled: boolean;
  notify: string[];          // alert channels, or "none"; empty = the project's
  told: string[];            // the channels a failure reaches
  timezone: string | null;   // as the file says; null = the project's
  runs_in: string;           // the one that holds
  retry: number | null;      // null = loads in a scheduled run are tried twice more
  retry_delay: number;
  timeout_minutes: number;
  description: string;
  file: string;
  last_run: {
    status: string;
    started_at: string | null;
    duration_ms: number | null;
    steps_completed?: number;
    steps_total?: number;
    steps_skipped?: number;
    steps_failed?: number;
  } | null;
  next_run: string | null;
  sparkline: Array<{
    status: string;
    duration_ms: number | null;
    started_at: string | null;
  }>;
}

export interface OrchestrationDagNode {
  id: string;
  kind: "ingest" | "transform" | "export";
  label: string;
  schema: string;
  path?: string | null;
  materialized?: string;
  depends_on?: string[];
  row_count?: number | null;
  last_run_at?: string | null;
  duration_ms?: number | null;
}

export interface OrchestrationDag {
  nodes: OrchestrationDagNode[];
  edges: { source: string; target: string; kind: string }[];
  schemas: string[];
}

export interface JobStepDetail {
  step: number;
  type: string;
  target: string;
  status: string;
  duration_ms?: number;
  rows_affected?: number;
  error?: string;
}

export interface JobRun {
  id: string;
  job_name: string;
  status: string;
  steps_total: number;
  steps_completed: number;
  steps_failed: number;
  steps_skipped: number;
  duration_ms: number | null;
  trigger: string;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  step_details: JobStepDetail[];
}

export interface JobPlanStep {
  step: number;
  type: string;
  target: string;
  estimated_duration_ms: number;
}

export interface JobPlan {
  steps: JobPlanStep[];
  total_steps: number;
  total_estimated_ms: number;
  ingest_count: number;
  transform_count: number;
  export_count: number;
}

// ---- Pull request types ----

export interface PRComment {
  id: string;
  author: string;
  body: string;
  created_at: string;
  comment_type: string;
  file: string | null;
  line: number | null;
}

export interface PullRequest {
  id: string;
  title: string;
  description: string;
  base_ref: string;
  head_ref: string;
  author: string;
  status: string;
  created_at: string;
  updated_at: string;
  comments: PRComment[];
  approvers: string[];
  change_requesters: string[];
  require_approval: boolean;
  merged_by: string | null;
  merged_at: string | null;
  closed_by: string | null;
  closed_at: string | null;
}

export interface PrBuildDiffEntry {
  status: string;
  main_rows: number;
  pr_rows: number;
  added_rows: number;
  removed_rows: number;
  schema_changes: Array<{
    type: string;
    column: string;
    from?: string;
    to?: string;
    data_type?: string;
  }>;
}

export interface PrBuild {
  id: string;
  pr_id: string;
  branch_head: string | null;
  status: string;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  data_diff: Record<string, PrBuildDiffEntry> | null;
  lineage_impact: { changed: string[]; impacted: string[] } | null;
  contract_results: Array<Record<string, unknown>> | null;
  error: string | null;
}

export interface PrStateStatus {
  is_git_repo: boolean;
  dirty: boolean;
  unpushed_count: number;
}

// ---- API client ----

const BASE = "/api";
const REQUEST_TIMEOUT_MS = 30000;
const MAX_RETRIES = 3;
const RETRY_BACKOFF = [1000, 2000, 4000];

let authToken: string | null = localStorage.getItem("havn_token") || null;

const SIGNED_OUT = "Authentication required";
/** ``ended``: somebody was signed in, and the server no longer knows them. */
let session: "none" | "open" | "ended" = "none";
let back: { again: Promise<void>; signedIn: () => void } | null = null;

/** Resolves when the person whose session ended has signed in again. Rejects when the caller gives up first. */
function signedInAgain(signal?: AbortSignal | null): Promise<void> {
  if (!back) {
    let signedIn = () => {};
    back = { again: new Promise<void>((resolve) => (signedIn = resolve)), signedIn };
  }
  const { again } = back;
  if (!signal) return again;
  return new Promise((resolve, reject) => {
    const stop = () => reject(new DOMException("Aborted", "AbortError"));
    if (signal.aborted) return stop();
    signal.addEventListener("abort", stop, { once: true });
    again.then(() => {
      signal.removeEventListener("abort", stop);
      resolve();
    });
  });
}

/** What every request carries: who is signed in, and whom they look as. */
const credentials = (token: string | null): Record<string, string> => ({
  ...(token && { Authorization: `Bearer ${token}` }),
  ...(viewAs() && { "X-Havn-View-As": encodeURIComponent(viewAs()!) }),
});

/** The server refused ``sent``. Whoever signed in after it was sent keeps their session. */
function refused(sent: string | null) {
  if (authToken !== sent) return;
  authToken = null;
  localStorage.removeItem("havn_token");
  if (session === "open") session = "ended";
  window.dispatchEvent(new Event("havn_auth_required"));
}

/** ``fetch`` of a path under /api as whoever is signed in. A session that ends holds it until they are back. */
export async function signedFetch(path: string, init: RequestInit = {}): Promise<Response> {
  for (;;) {
    if (session === "ended") await signedInAgain(init.signal);
    const sent = authToken;
    const res = await fetch(`${BASE}${path}`, {
      ...init,
      headers: { ...(init.headers as Record<string, string>), ...credentials(sent) },
    });
    if (res.status !== 401) return res;
    refused(sent);
    if (session === "none") throw new Error(SIGNED_OUT);
  }
}

/** Parse an error response into a human-readable message */
async function parseErrorResponse(res: Response, path: string): Promise<string> {
  const status = res.status;
  let text = "";
  try {
    text = await res.text();
  } catch {
    // ignore read errors
  }

  // Try JSON first
  if (text) {
    try {
      const json = JSON.parse(text);
      // FastAPI/Pydantic validation errors (422)
      if (status === 422 && json.detail) {
        if (Array.isArray(json.detail)) {
          const msgs = json.detail.map((d: { loc?: string[]; msg?: string }) => {
            const loc = d.loc ? d.loc.join(" > ") : "";
            return loc ? `${loc}: ${d.msg}` : d.msg || "Validation error";
          });
          return `Validation error (422): ${msgs.join("; ")}`;
        }
        return `Validation error (422): ${typeof json.detail === "string" ? json.detail : JSON.stringify(json.detail)}`;
      }
      // Standard error/detail fields
      const said = json.error || (typeof json.detail === "string" ? json.detail : json.detail && JSON.stringify(json.detail)) || json.message;
      // A refusal in words needs no number in front of it. One without any, like a missing address, is told below.
      if (said && status < 500 && !(status === 404 && said === "Not Found")) return `${said}`;
      if (said && status >= 500) return `Error (${status}): ${said}`;
    } catch {
      // Not JSON — check if HTML
    }
  }

  // HTML response — don't show raw HTML to users
  if (text && (text.includes("<html") || text.includes("<!DOCTYPE") || text.includes("<!doctype"))) {
    if (status >= 500) return `Server error (${status}). The server may be restarting.`;
    return `Server error (${status})`;
  }

  // Specific status code messages
  if (status === 404) return `Not found: ${path}`;
  if (status === 429) return "Rate limited. Please wait and try again.";
  if (status >= 500) return `Server error (${status}). The server may be restarting.`;

  // Fallback
  return text ? `Error (${status}): ${text}` : `Error (${status}): ${res.statusText}`;
}

/** Determine if a request is safe to retry (GET, or explicitly marked retryable) */
function isRetryable(method: string | undefined, retryable: boolean | undefined): boolean {
  if (retryable !== undefined) return retryable;
  const m = (method || "GET").toUpperCase();
  return m === "GET" || m === "HEAD" || m === "OPTIONS";
}

/** A 4xx a caller asked to handle itself (see `RequestOptions.accept`), with its parsed body. */
export class StatusError extends Error {
  constructor(public status: number, public body: any) {
    super(typeof body?.detail === "string" ? body.detail : `Error (${status})`);
  }
}

/** One thing somebody else has saved since the page read it. */
export interface Clash {
  changes: { what: string; of?: string | null; theirs: unknown; yours: unknown }[];
  who: string | null;
  at: string | null;
  /** Sent back to write over the version that was shown, and no later one. */
  token: string;
}
/** What was not saved, because the person chose the version that stood there. */
export class Kept extends StatusError {
  constructor(public clash: Clash) {
    super(409, { detail: "The other version was kept" });
  }
}
/** What stands there instead, by its name: what the page is to show now. */
export const theirsIn = (e: Kept): Record<string, unknown> => Object.fromEntries(e.clash.changes.map((c) => [c.what, c.theirs]));
let askAboutClash: ((clash: Clash) => Promise<boolean>) | null = null;
/** Who shows the two versions, and answers whether the person's own is to be used. Returns how to stop. */
export function onClash(ask: (clash: Clash) => Promise<boolean>): () => void {
  askAboutClash = ask;
  return () => void (askAboutClash === ask && (askAboutClash = null));
}

/** This page, to tell what was saved here from what was saved from another one. */
export const PAGE = Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join("");
/** How much of each dashboard's history the page shows. Anything newer that somebody else did is not on it yet. */
const seenOf = new Map<string, number>();
export interface Steps {
  rev?: number;
  /** What somebody else did last that this page does not show. */
  others?: { who: string; what: string; undone: boolean };
}
export function sawDashboard(id: string, steps?: Steps | null) {
  if (steps?.rev !== undefined) seenOf.set(id, steps.rev);
}
const dashboardIn = (path: string) => {
  const id = /^\/(?:simple\/)?dashboards\/([^/?]+)/.exec(path)?.[1];
  return id ? decodeURIComponent(id) : null;
};

interface RequestOptions extends RequestInit {
  /** 4xx statuses to throw as a StatusError carrying the body, instead of a plain message. */
  accept?: number[];
  /** Whether this request can be retried on transient failure. Default: true for GET, false for POST/PUT/DELETE. */
  retryable?: boolean;
  /** For a request that takes longer than most, such as sending a file. */
  timeoutMs?: number;
}

/** Endpoints that need a longer timeout (e.g. diff can scan many models). */
const LONG_TIMEOUT_PATHS = ["/diff", "/transform", "/stream/", "/query", "/contracts", "/docs/", "/unit-tests", "/ask", "/changesets"];

const LONG_TIMEOUT_MS = 300000; // 5 minutes

/**
 * How long to wait for an answer. What changes something is waited for: the
 * server goes on with an import or a sync whether or not anyone listens, and
 * "timed out" would be told of work that then succeeds.
 */
function timeoutFor(method: string | undefined, path: string): number {
  if (!isRetryable(method, undefined) && !path.startsWith("/auth/")) return LONG_TIMEOUT_MS;
  if (LONG_TIMEOUT_PATHS.some((p) => path.startsWith(p) || path === p)) {
    return LONG_TIMEOUT_MS;
  }
  return REQUEST_TIMEOUT_MS;
}

export interface ExportPreviewFile {
  name: string;
  size: number;
  kind: string;
  columns?: string[];
  rows?: unknown[][];
  row_count?: number;
  text?: string;
  unreadable?: string;
  page_count?: number | null;
  /** A file that is looked at: how, and where the preview keeps it. */
  view?: { kind: "pdf" | "image" | "page"; token: string; file: string; pages?: string[] };
}

export interface ExportPreviewResult {
  ok: boolean;
  error: string | null;
  output: string;
  files: ExportPreviewFile[];
  notes: string[];
  duration_ms: number;
}

/** How long an answer read ahead of its page may wait for it. */
const READ_AHEAD_MS = 8000;
const ahead = new Map<string, { at: number; got: Promise<unknown> }>();

/**
 * Ask for what a page will ask for, before it is opened. The page's own
 * request for the same path takes the answer over; one that failed is asked
 * again there, so nothing goes wrong here.
 */
export function readAhead(paths: string[]) {
  for (const path of paths) {
    const waiting = ahead.get(path);
    if (waiting && Date.now() - waiting.at < READ_AHEAD_MS) continue;
    const got = fetch(`${BASE}${path}`, { headers: credentials(authToken) }).then((res) => {
      if (!res.ok) throw new Error(`Error (${res.status})`);
      return res.json();
    });
    got.catch(() => {});
    ahead.set(path, { at: Date.now(), got });
  }
}

/** The answer read ahead for ``path``, once. */
function takeAhead(path: string): Promise<unknown> | undefined {
  const waiting = ahead.get(path);
  ahead.delete(path);
  return waiting && Date.now() - waiting.at < READ_AHEAD_MS ? waiting.got : undefined;
}

/** Called around every request that may change something: what was read before it may no longer be so. */
export const onWrite = new Set<() => void>([() => ahead.clear()]);

export async function request<T = unknown>(path: string, options: RequestOptions = {}): Promise<T> {
  if (!options.method || options.method.toUpperCase() === "GET") return asked<T>(path, options);
  const tell = () => onWrite.forEach((f) => f());
  tell();
  return written<T>(path, options).finally(tell);
}

async function written<T>(path: string, options: RequestOptions): Promise<T> {
  const id = dashboardIn(path);
  const headers: Record<string, string> = { ...(options.headers as Record<string, string>), "X-Havn-Page": PAGE };
  for (;;) {
    if (id && seenOf.has(id)) headers["X-Havn-Seen"] = String(seenOf.get(id));
    try {
      const got = await asked<T>(path, { ...options, headers });
      const steps = (got as { steps?: Steps } | null)?.steps;
      // With something of somebody else's in between, the page has not seen it all before it is read again.
      if (id && steps && !steps.others) sawDashboard(id, steps);
      return got;
    } catch (e) {
      if (!(e instanceof Kept)) throw e;
      if (!askAboutClash || !(await askAboutClash(e.clash))) throw e;
      headers["X-Havn-Over"] = e.clash.token;
    }
  }
}

/* Reads asked for while nobody is signed in. A page that asks every few seconds is to ask once when they are back. */
const held = new Map<string, Promise<unknown>>();

function asked<T>(path: string, options: RequestOptions): Promise<T> {
  const own = path.startsWith("/auth/") || path === "/simple/config";
  const reads = !options.method || options.method.toUpperCase() === "GET";
  if (session !== "ended" || own || !reads || options.signal) return whileSignedIn<T>(path, options, own);
  let waiting = held.get(path);
  if (!waiting) {
    waiting = whileSignedIn<T>(path, options, own);
    held.set(path, waiting);
    const done = () => held.delete(path);
    waiting.then(done, done);
  }
  return waiting as Promise<T>;
}

/** Ask, and where the session ends meanwhile, ask again when the same person is back. ``own`` is for what the sign-in itself asks. */
async function whileSignedIn<T>(path: string, options: RequestOptions, own: boolean): Promise<T> {
  for (;;) {
    if (session === "ended" && !own) await signedInAgain(options.signal);
    try {
      return await askedOnce<T>(path, options);
    } catch (e) {
      if (own || session === "none" || (e as Error).message !== SIGNED_OUT) throw e;
    }
  }
}

async function askedOnce<T>(path: string, options: RequestOptions): Promise<T> {
  if (!options.signal && !options.accept && (!options.method || options.method.toUpperCase() === "GET")) {
    const early = takeAhead(path);
    if (early) {
      try {
        return (await early) as T;
      } catch {
        /* asked again below, where a refusal is handled */
      }
    }
  }
  const { retryable, accept, timeoutMs: ownTimeout, ...fetchOptions } = options;
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(fetchOptions.headers as Record<string, string> || {}),
  };
  const sentToken = authToken;
  Object.assign(headers, credentials(authToken));

  const canRetry = isRetryable(fetchOptions.method, retryable);
  let lastError: Error | null = null;
  const timeoutMs = ownTimeout ?? timeoutFor(fetchOptions.method, path);

  for (let attempt = 0; attempt <= (canRetry ? MAX_RETRIES : 0); attempt++) {
    // Wait before retry (skip first attempt)
    if (attempt > 0) {
      await new Promise((resolve) => setTimeout(resolve, RETRY_BACKOFF[attempt - 1] || 4000));
    }

    // Set up timeout via AbortController
    const timeoutController = new AbortController();
    const existingSignal = fetchOptions.signal;
    const timeoutId = setTimeout(() => timeoutController.abort(), timeoutMs);
    let detachCallerAbort: (() => void) | null = null;

    try {
      // Combine existing signal (if any) with our timeout signal
      let signal = timeoutController.signal;
      if (existingSignal) {
        const combined = new AbortController();
        const onAbort = () => combined.abort();
        if (existingSignal.aborted) combined.abort();
        existingSignal.addEventListener("abort", onAbort);
        timeoutController.signal.addEventListener("abort", onAbort);
        detachCallerAbort = () => {
          existingSignal.removeEventListener("abort", onAbort);
          timeoutController.signal.removeEventListener("abort", onAbort);
        };
        signal = combined.signal;
      }

      const res = await fetch(`${BASE}${path}`, { ...fetchOptions, headers, signal });
      clearTimeout(timeoutId);

      // 401 — auth required, don't retry
      if (res.status === 401) {
        // A wrong password ends no session.
        if (path === "/auth/login") throw new Error(await parseErrorResponse(res, path));
        refused(sentToken);
        throw new Error(SIGNED_OUT);
      }

      if (res.status === 409) {
        const clash = (await res.clone?.().json().catch(() => null))?.clash;
        if (clash) throw new Kept(clash);
      }

      if (accept?.includes(res.status)) {
        throw new StatusError(res.status, await res.json().catch(() => null));
      }

      // 4xx — client error, don't retry
      if (res.status >= 400 && res.status < 500) {
        const msg = await parseErrorResponse(res, path);
        throw Object.assign(new Error(msg), { status: res.status });
      }

      // 5xx — server error, retry if allowed
      if (res.status >= 500) {
        const told = (res.headers.get("content-type") || "").includes("json");
        const msg = await parseErrorResponse(res, path);
        lastError = Object.assign(new Error(msg), { status: res.status });
        // A server that says what is wrong says the same again in a second.
        if (canRetry && attempt < MAX_RETRIES && !(told && res.status === 500)) continue;
        throw lastError;
      }

      // Success
      return res.json() as Promise<T>;
    } catch (err: unknown) {
      clearTimeout(timeoutId);
      const error = err as Error;

      // The caller cancelled: not a timeout, and a retry would undo the cancel.
      if (existingSignal?.aborted) throw error;

      // Don't retry auth errors or client errors
      if (error.message === SIGNED_OUT || error.message === "Invalid credentials" ||
          (error.message && error.message.startsWith("Validation error")) ||
          (error.message && error.message.startsWith("Not found:")) ||
          (error.message && error.message.startsWith("Rate limited"))) {
        throw error;
      }

      // Timeout
      if (error.name === "AbortError") {
        lastError = new Error(`Request timed out after ${Math.round(timeoutMs / 1000)} seconds`);
        if (canRetry && attempt < MAX_RETRIES) continue;
        throw lastError;
      }

      // Network error (TypeError from fetch) — retry if allowed
      if (error instanceof TypeError) {
        lastError = new Error(`Network error: Unable to reach the server. Check that havn is running.`);
        if (canRetry && attempt < MAX_RETRIES) continue;
        throw lastError;
      }

      // Other errors — don't retry
      throw error;
    } finally {
      // A long-lived caller signal would otherwise collect a listener per request.
      detachCallerAbort?.();
    }
  }

  // Should not reach here, but just in case
  throw lastError || new Error("Request failed");
}

export interface BackupEntry {
  filename: string;
  path: string;
  timestamp: string;
  size_bytes: number;
  verified: boolean;
  nightly?: boolean;
  exists?: boolean;
  note?: string;
}

/** The last time somebody went back to a backup, within three days. `by` is null for an agent. */
export interface WentBack {
  at: string | null;
  by: string | null;
  backup: string | null;
  taken: string | null;
}

export interface NightlyBackup {
  supported: boolean;
  nightly: boolean;
  at: string;
  keep: number;
  running: boolean;
  next: string | null;
  problem: string | null;
}

/** One figure of a file in `metrics/`. */
export interface MetricFigure {
  name: string;
  label: string;
  description: string;
  model: string;
  unit: string;
  dimensions: string[];
  time_dimension: string | null;
  source_path: string | null;
}

/** `relations.yml`: what lets a press in one chart reach a chart on another table. */
export interface RelationFile {
  relations: { many: string; one: string; active: boolean }[];
  /** Columns that are another table's column, also when they are called something else. */
  columns: Record<string, string>;
  problems: string[];
  file: string;
  stamp: string;
}

export interface FoundRelation {
  many: string;
  one: string;
  why: "join" | "made" | "name";
  rows: number;
  filled: number;
  values: number;
  missing: number;
  columns: Record<string, string>;
}

export const api = {
  // Auth
  setToken: (token: string | null) => {
    authToken = token;
    ahead.clear();
    if (token) localStorage.setItem("havn_token", token);
    else {
      localStorage.removeItem("havn_token");
      // Links the person made are theirs, and not of whoever signs in next.
      localStorage.removeItem("havn_links");
      localStorage.removeItem("havn_question");
    }
  },
  getToken: () => authToken,
  /** Somebody is signed in: what waited for them goes on. */
  sessionOpened: () => {
    session = "open";
    back?.signedIn();
    back = null;
  },
  sessionClosed: () => {
    session = "none";
  },
  getAuthStatus: () => request<AuthStatus>("/auth/status"),
  login: (username: string, password: string) =>
    request<LoginResult>("/auth/login", { method: "POST", body: JSON.stringify({ username, password }) }),
  setup: (username: string, password: string, display_name?: string, setup_code?: string) =>
    request<LoginResult>("/auth/setup", {
      method: "POST",
      body: JSON.stringify({ username, password, display_name, setup_code }),
    }),
  /** With a link from an administrator. Without a password it only says who the link is for. */
  newPassword: (key: string, password?: string) =>
    request<{ username: string; token?: string }>("/auth/new-password", { method: "POST", body: JSON.stringify({ key, password }) }),
  getMe: () => request<UserInfo>("/auth/me"),

  // Coding agents
  listAgents: () => request<any[]>("/agents"),

  // Users
  listUsers: () => request<UserEntry[]>("/users"),
  /** Without a password one is made, and is in the answer. */
  createUser: (user: { username: string; password?: string; role: string; display_name?: string; no_python?: boolean; simple_only?: boolean }) =>
    request<{ username: string; role: string; display_name: string; password?: string }>("/users", { method: "POST", body: JSON.stringify(user) }),
  getAccessLog: (limit: number) =>
    request<{ id: number; user: string; action: string; resource: string; detail: string | null; timestamp: string }[]>(`/audit?access=true&limit=${limit}`),
  updateUser: (username: string, data: Partial<{ role: string; password: string; display_name: string; no_python: boolean }>) =>
    request(`/users/${username}`, { method: "PUT", body: JSON.stringify(data) }),
  deleteUser: (username: string) => request(`/users/${username}`, { method: "DELETE" }),

  // The tokens you make for programs
  listTokens: () => request<{ id: string; name: string; created_at: string; expires_at: string }[]>("/auth/tokens"),
  changePassword: (password: string, next: string) =>
    request<{ status: string }>("/auth/password", { method: "PUT", body: JSON.stringify({ password, new: next }) }),
  createToken: (name: string, days: number, password: string) =>
    request<{ id: string; name: string; token: string }>("/auth/tokens", { method: "POST", body: JSON.stringify({ name, days, password }) }),
  withdrawToken: (id: string) => request(`/auth/tokens/${id}`, { method: "DELETE" }),

  // Secrets
  listSecrets: () => request<SecretEntry[]>("/secrets"),
  setSecret: (key: string, value: string) =>
    request("/secrets", { method: "POST", body: JSON.stringify({ key, value }) }),
  deleteSecret: (key: string) => request(`/secrets/${key}`, { method: "DELETE" }),

  // Files
  listFiles: () => request<FileEntry[]>("/files"),
  readFile: (path: string) => request<FileContent>(`/files/${path}`),
  /**
   * `expectedHash`: the `file_hash` the edited content started from. The
   * server answers 409 when the file on disk has changed since (another tab,
   * an agent, git, a rename), and the thrown error has `conflict: true`.
   * `createOnly`: 409 when the file already exists, for "new file" flows.
   */
  saveFile: async (
    path: string,
    content: string,
    opts: { expectedHash?: string | null; createOnly?: boolean } = {},
  ) => {
    try {
      return await request<{ path: string; status: string; file_hash: string }>(`/files/${path}`, {
        method: "PUT",
        body: JSON.stringify({
          content,
          ...(opts.expectedHash ? { expected_hash: opts.expectedHash } : {}),
          ...(opts.createOnly ? { create_only: true } : {}),
        }),
      });
    } catch (e) {
      if (e instanceof Error && (e as Error & { status?: number }).status === 409) {
        (e as Error & { conflict?: boolean }).conflict = true;
      }
      throw e;
    }
  },
  /** Earlier versions of a file, newest first: each save from the page, and the commits that changed it. */
  listFileVersions: (path: string) =>
    request<{ path: string; versions: FileVersion[]; keeps: number }>(`/file-versions?path=${encodeURIComponent(path)}`),
  readFileVersion: (path: string, id: string) =>
    request<{ path: string; id: string; content: string; language: string }>(`/file-versions/${id}?path=${encodeURIComponent(path)}`),
  deleteFile: (path: string, dropObject: boolean = false) =>
    request(`/files/${path}${dropObject ? "?drop_object=true" : ""}`, { method: "DELETE" }),
  moveFile: (source: string, destination: string) =>
    request(`/files/${source}/move`, { method: "POST", body: JSON.stringify({ destination }) }),

  // Models
  /**
   * List models, optionally narrowed by a graph selector (`+gold.orders`,
   * `tag:daily`, `state:modified+`, ...). The selector is resolved server
   * side by the same code `havn ls` uses.
   */
  listModels: (select?: string) =>
    request<ModelInfo[]>(
      select ? `/models?select=${encodeURIComponent(select)}` : "/models",
    ),

  // Editor diagnostics
  /** Shadow-bind an unsaved buffer: diagnostics plus inferred output/upstream schemas. */
  bindSql: (path: string | null, content: string, signal?: AbortSignal) =>
    request<BindResult>("/bind", {
      method: "POST",
      body: JSON.stringify({ path, content }),
      signal,
    }),
  /** Enumerate the CTEs in a buffer, flagging the one containing `line`. */
  listCtes: (content: string, line: number | null = null, signal?: AbortSignal) =>
    request<CteListResult>("/sql/ctes", {
      method: "POST",
      body: JSON.stringify({ content, line }),
      signal,
    }),

  // Column rename
  /** Every place a model's column is written, plus what could not be seen. */
  columnReferences: (model: string, column: string, signal?: AbortSignal) =>
    request<RenameReferences>(
      `/rename/references?model=${encodeURIComponent(model)}&column=${encodeURIComponent(column)}`,
      { signal },
    ),
  /** The splices a rename would make. Writes nothing. */
  planColumnRename: (model: string, column: string, newName: string, force = false) =>
    request<RenamePlan>("/rename/plan", {
      method: "POST",
      body: JSON.stringify({ model, column, new_name: newName, force }),
    }),
  /**
   * Apply a rename to every file it touches, or to none of them.
   *
   * `hashes` maps each path to the hash the plan reported; a file that moved
   * since then comes back as a 409 rather than being overwritten.
   */
  applyColumnRename: (
    model: string,
    column: string,
    newName: string,
    hashes: Record<string, string>,
    force = false,
  ) =>
    request<RenameApplyResult>("/rename/apply", {
      method: "POST",
      body: JSON.stringify({ model, column, new_name: newName, force, hashes }),
    }),
  // Transform
  runTransform: (targets: string[] | null = null, force: boolean = false) =>
    request<TransformResult>("/transform", {
      method: "POST",
      body: JSON.stringify({ targets, force }),
    }),

  // Run script
  runScript: (scriptPath: string) =>
    request<ScriptResult>("/run", {
      method: "POST",
      body: JSON.stringify({ script_path: scriptPath }),
    }),

  // Streams
  listStreams: () => request<Record<string, StreamConfig>>("/streams"),
  runStream: (name: string, force: boolean = false) =>
    request<StreamResult>(`/stream/${name}?force=${force}`, { method: "POST" }),
  cancelStream: () => request("/stream/cancel", { method: "POST" }),
  getActiveStream: () => request<{ running: boolean; operation?: string | null; operation_label?: string | null; stream_name?: string | null; started_at?: number | null; total_events: number; finished: boolean; status?: string | null; duration_seconds?: number | null }>("/stream/active"),
  startStream: (name: string, force: boolean = false) =>
    request<{ status: string; stream_name: string }>(`/stream/${name}/start?force=${force}`, { method: "POST" }),
  /** What a fix would change, file for file. Changes nothing. */
  getLintFixes: () => request<{ files: { path: string; before: string; after: string }[] }>("/lint/fixes"),
  startLint: (fix: boolean = false) =>
    request<{ status: string; operation: string }>(`/lint/start?fix=${fix}`, { method: "POST" }),
  startContracts: () =>
    request<{ status: string; operation: string }>("/contracts/run/start", { method: "POST" }),
  startScript: (scriptPath: string) =>
    request<{ status: string; operation: string }>("/run/start", {
      method: "POST",
      body: JSON.stringify({ script_path: scriptPath }),
    }),
  startTransform: (targets: string[] | null = null, force: boolean = false) =>
    request<{ status: string; operation: string }>("/transform/start", {
      method: "POST",
      body: JSON.stringify({ targets, force }),
    }),
  startPipeline: (steps: string[] = ["ingest", "transform", "export"], force: boolean = false) =>
    request<{ status: string; operation: string }>("/pipeline/start", {
      method: "POST",
      body: JSON.stringify({ steps, force }),
    }),
  connectToStreamEvents: (
    fromEvent: number,
    onEvent: (event: string, data: Record<string, unknown>) => void,
  ): { abort: () => void; done: Promise<void> } => {
    const controller = new AbortController();

    const done = signedFetch(`/stream/events?from_event=${fromEvent}`, { signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) {
          const text = await res.text();
          onEvent("error", { message: text || res.statusText });
          return;
        }
        const reader = res.body?.getReader();
        if (!reader) return;
        const decoder = new TextDecoder();
        let buffer = "";
        // Outside the read loop: a frame can be split across reads, and its
        // "event:" line must survive until the "data:" line arrives.
        let currentEvent = "";
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n");
          buffer = lines.pop() || "";
          for (const line of lines) {
            if (line === "" || line === "\r") {
              currentEvent = ""; // a blank line ends the frame
            } else if (line.startsWith("event: ")) {
              currentEvent = line.slice(7).trim();
            } else if (line.startsWith("data: ") && currentEvent) {
              try {
                const data = JSON.parse(line.slice(6));
                onEvent(currentEvent, data);
              } catch { /* skip malformed */ }
              currentEvent = "";
            }
          }
        }
      })
      .catch((err) => {
        if (err.name !== "AbortError") {
          onEvent("error", { message: String(err) });
        }
      });

    return { abort: () => controller.abort(), done };
  },

  // Query
  runQuery: (sql: string, signal?: AbortSignal, extra?: { params?: QueryParams; limit?: number; remember?: boolean }) =>
    request<QueryResult>("/query", {
      method: "POST",
      body: JSON.stringify({
        sql,
        ...(extra?.params && Object.keys(extra.params).length ? { params: extra.params } : {}),
        ...(extra?.limit ? { limit: extra.limit } : {}),
        ...(extra?.remember ? { remember: true } : {}),
      }),
      signal,
    }),
  /** The answers saved in the simple view, by name. */
  listAnswers: () => request<{ answers: { slug: string; title: string }[] }>("/simple/home?quick=true").then((home) => home.answers),
  getQueryHistory: () => request<QueryStore>("/query/history"),
  getEverybodysQueries: () => request<{ history: (QueryStore["history"][number] & { who: string })[]; days: number }>("/query/history/everybody"),
  keepQueries: (queries: { sql: string; ts?: string; params?: QueryParams }[]) =>
    request<QueryStore>("/query/history", { method: "POST", body: JSON.stringify({ queries }) }),
  clearQueryHistory: () => request("/query/history", { method: "DELETE" }),
  saveQuery: (name: string, sql: string, replace = false) =>
    request<SavedQuery>("/query/saved", { method: "POST", body: JSON.stringify({ name, sql, replace }) }),
  deleteSavedQuery: (name: string) => request(`/query/saved?name=${encodeURIComponent(name)}`, { method: "DELETE" }),
  explainQuery: (sql: string, params?: QueryParams) =>
    request<{ plan: Record<string, unknown>; raw: string }>("/query/explain", {
      method: "POST",
      body: JSON.stringify({ sql, ...(params && Object.keys(params).length ? { params } : {}) }),
    }),
  profileQuery: (sql: string, params?: QueryParams) =>
    request<{ plan: Record<string, unknown>; raw: string }>("/query/profile", {
      method: "POST",
      body: JSON.stringify({ sql, ...(params && Object.keys(params).length ? { params } : {}) }),
    }),
  exportCsv: async (sql: string, params?: QueryParams) => {
    const res = await signedFetch("/query/export-csv", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sql, ...(params && Object.keys(params).length ? { params } : {}) }),
    });
    // The same readable message as every other call, not the raw JSON body.
    if (!res.ok) throw new Error(await parseErrorResponse(res, "/query/export-csv"));
    // The mark in front tells Excel the letters are UTF-8.
    const url = URL.createObjectURL(new Blob(["\uFEFF", await res.blob()], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "export.csv";
    document.body.appendChild(a);
    a.click();
    a.remove();
    // Revoking in the same tick can cancel the download before the browser
    // has read the blob (Firefox does this), so give it a moment.
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  },
  /** With `rules` only what breaks those is fixed. Writes nothing. */
  formatSql: (sql: string, rules?: string[]) =>
    request<{ formatted: string }>("/format-sql", { method: "POST", body: JSON.stringify({ sql, rules }) }),
  getSlowQueries: (limit: number = 50) =>
    request("/metrics/slow-queries?limit=" + limit),

  // Tables
  listTables: (schema: string | null = null) =>
    request<TableInfo[]>(`/tables${schema ? `?schema=${schema}` : ""}`),
  /** How much is in each table: rows, columns, dates, vouchers, and when it was built. */
  listTableContents: () => request<Record<string, any>[]>("/tables/contents"),
  describeTable: (schema: string, table: string) =>
    request<TableDescription>(`/tables/${schema}/${table}`),
  aboutDropping: (schema: string, table: string) =>
    request<{ is_view: boolean; built_by: string | null; keeps_history: boolean; loaded_by: string[]; read_by: string[] }>(`/tables/${schema}/${table}/drop`),
  dropTable: (schema: string, table: string) =>
    request<{ status: string; table: string }>(`/tables/${schema}/${table}`, { method: "DELETE" }),
  sampleTable: (schema: string, table: string, limit: number = 100) =>
    request<QueryResult>(`/tables/${schema}/${table}/sample?limit=${limit}`),

  // History
  getHistory: (limit: number = 50) => request(`/history?limit=${limit}`),
  getPipelineRuns: (limit: number = 50) => request<PipelineRun[]>(`/history/runs?limit=${limit}`),
  getPipelineRunDetail: (pipelineRunId: string) => request(`/history/runs/${pipelineRunId}`),
  getRunComparison: (pipelineRunId: string) => request<RunComparison>(`/history/runs/${pipelineRunId}/comparison`),

  // Lint
  runLint: (fix: boolean = false) =>
    request<LintResult>(`/lint?fix=${fix}`, { method: "POST" }),
  lintFile: (path: string, fix: boolean = false, content: string | null = null) =>
    request<LintResult>("/lint/file", { method: "POST", body: JSON.stringify({ path, fix, content }) }),
  getLintConfig: () => request("/lint/config"),
  saveLintConfig: (content: string) =>
    request("/lint/config", { method: "PUT", body: JSON.stringify({ content }) }),
  deleteLintConfig: () =>
    request("/lint/config", { method: "DELETE" }),

  // DAG
  getDAG: () => request("/dag"),

  // Docs
  getDocs: () => request("/docs/markdown"),
  getStructuredDocs: () => request("/docs/structured"),

  // Overview
  getOverview: () => request("/overview"),
  // Home page: health tiles, attention queue, last-24h runs, layers.
  getHome: () => request<any>("/home"),
  dismissAttention: (key: string, dismissed: boolean) =>
    request<any>("/home/dismiss", { method: "POST", body: JSON.stringify({ key, dismissed }) }),
  listBackups: () => request<BackupEntry[]>("/backups"),
  takeBackup: () => request<BackupEntry>("/backup", { method: "POST", body: JSON.stringify({}) }),
  /** The tables become what they were; people, masks and what was made since stay. `kept` is the warehouse of a moment ago. */
  putBack: (path: string) =>
    request<{ taken: string | null; kept: BackupEntry | null; alerted: string[] }>("/backup/restore", { method: "POST", body: JSON.stringify({ backup_path: path }) }),
  getWentBack: () => request<WentBack>("/backup/restored"),
  getNightlyBackup: () => request<NightlyBackup>("/backup/nightly"),
  setNightlyBackup: (body: { nightly: boolean; at: string; keep: number }) =>
    request<NightlyBackup>("/backup/nightly", { method: "PUT", body: JSON.stringify(body) }),
  clearSampleProject: () => request("/project/clear-sample", { method: "POST" }),

  // Connector health
  getConnectorHealth: () => request("/connectors/health"),

  // Scheduler
  getScheduler: () => request("/scheduler"),
  getStarts: () => request("/scheduler/starts"),
  /** What on a dashboard no schedule refreshes. */
  getStandingStill: (id: string) =>
    request<{ tables: { name: string; script: string | null }[]; reads: string[]; scheduler_runs: boolean }>(
      `/dashboards/${encodeURIComponent(id)}/standing-still`,
    ),
  getSchedulerHistory: (name: string, limit: number = 50) =>
    request(`/scheduler/history?name=${encodeURIComponent(name)}&limit=${limit}`),
  /** Planned times that no run came of, or not yet: waiting, skipped, missed or stopped before they started. */
  getPlannedNotRun: () => request<{ history: ScheduleFire[] }>("/scheduler/history?not_run=true&limit=200"),

  // Notebooks
  listNotebooks: () => request("/notebooks"),
  getNotebook: (name: string) => request(`/notebooks/open/${name}`),
  saveNotebook: (name: string, notebook: unknown, expectedHash?: string | null) =>
    request<{ status: string; file_hash?: string }>(`/notebooks/save/${name}`, {
      method: "POST",
      body: JSON.stringify({ notebook, ...(expectedHash ? { expected_hash: expectedHash } : {}) }),
    }),
  createNotebook: (name: string, title: string = "") =>
    request(`/notebooks/create/${name}?title=${encodeURIComponent(title)}`, {
      method: "POST",
    }),
  runNotebook: (name: string) => request(`/notebooks/run/${name}`, { method: "POST" }),
  runCell: (name: string, source: string, { reset = false, cell_type = "code" }: { reset?: boolean; cell_type?: string } = {}) =>
    request(`/notebooks/run-cell/${name}`, {
      method: "POST",
      body: JSON.stringify({ source, cell_type, reset }),
    }),

  // Import
  previewFile: (file_path: string, target_schema: string, target_table: string, sheet?: string) =>
    request("/import/preview-file", {
      method: "POST",
      body: JSON.stringify({ file_path, target_schema, target_table, sheet }),
    }),
  importFile: (file_path: string, target_schema: string, target_table: string, sheet?: string) =>
    request("/import/file", {
      method: "POST",
      body: JSON.stringify({ file_path, target_schema, target_table, sheet }),
    }),
  testConnection: (connection_type: string, params: Record<string, unknown>) =>
    request("/import/test-connection", {
      method: "POST",
      body: JSON.stringify({ connection_type, params }),
    }),
  importFromConnection: (connection_type: string, params: Record<string, unknown>, source_table: string, target_schema: string, target_table: string) =>
    request("/import/from-connection", {
      method: "POST",
      body: JSON.stringify({ connection_type, params, source_table, target_schema, target_table }),
    }),

  // Connectors
  listAvailableConnectors: () => request("/connectors/available"),
  listConfiguredConnectors: () => request("/connectors"),
  testConnector: (connector_type: string, config: Record<string, unknown>) =>
    request("/connectors/test", {
      method: "POST",
      body: JSON.stringify({ connector_type, config }),
    }),
  discoverConnector: (connector_type: string, config: Record<string, unknown>) =>
    request("/connectors/discover", {
      method: "POST",
      body: JSON.stringify({ connector_type, config }),
    }),
  /** The columns with their types and the first rows, before the connection is made. */
  previewConnector: (connector_type: string, config: Record<string, unknown>, table: string): Promise<{ columns: { name: string; type: string }[]; rows: unknown[][] }> =>
    request("/connectors/preview", { method: "POST", body: JSON.stringify({ connector_type, config, table }) }),
  setupConnector: (connector_type: string, connection_name: string, config: Record<string, unknown>, tables: string[], target_schema: string, schedule?: string, replace = false) =>
    request("/connectors/setup", {
      method: "POST",
      body: JSON.stringify({ connector_type, connection_name, config, tables, target_schema, schedule, replace }),
    }),
  /** Only what changes. An answer with `status` "edited" saved nothing: the script has edits, and `change` holds them. */
  editConnector: (connection_name: string, body: { config?: Record<string, unknown>; schedule?: string; overwrite?: boolean }) =>
    request(`/connectors/${connection_name}`, { method: "PUT", body: JSON.stringify(body) }),
  /** What would change in the script if it were written again. */
  previewConnectorScript: (connection_name: string) =>
    request(`/connectors/regenerate/${connection_name}?dry_run=true`, { method: "POST", body: "{}" }),
  regenerateConnector: (connection_name: string, config?: Record<string, unknown>) =>
    request(`/connectors/regenerate/${connection_name}`, {
      method: "POST",
      body: JSON.stringify(config || {}),
    }),
  syncConnector: (connection_name: string) =>
    request(`/connectors/sync/${connection_name}`, { method: "POST" }),
  removeConnector: (connection_name: string) =>
    request(`/connectors/${connection_name}`, { method: "DELETE" }),

  // Diff
  runDiff: (targets: string[] | null = null, target_schema: string | null = null, full: boolean = false, mode: string = "changed") =>
    request("/diff", {
      method: "POST",
      body: JSON.stringify({ targets, target_schema, full, mode }),
    }),

  // Git operations
  initGit: (initial_branch: string = "main") =>
    request<{ success: boolean; output?: string }>("/git/init", {
      method: "POST",
      body: JSON.stringify({ initial_branch }),
    }),
  getGitStatus: () => request("/git/status"),
  getGitLog: (limit: number = 20) => request(`/git/log?limit=${limit}`),
  getGitDiff: (file?: string, staged?: boolean) => {
    const params = new URLSearchParams();
    if (file) params.set("file", file);
    if (staged) params.set("staged", "true");
    const qs = params.toString();
    return request(`/git/diff${qs ? "?" + qs : ""}`);
  },
  getGitCommit: (hash: string) => request(`/git/commits/${encodeURIComponent(hash)}`),
  gitUndo: (commit: string) =>
    request<{ hash: string; message: string; files: string[] }>("/git/undo", { method: "POST", body: JSON.stringify({ commit }) }),
  getGitBranches: () => request("/git/branches"),
  getGitStash: () => request("/git/stash"),
  getGitRemote: () => request("/git/remote"),
  gitStage: (files: string[]) =>
    request("/git/stage", { method: "POST", body: JSON.stringify({ files }) }),
  gitUnstage: (files: string[]) =>
    request("/git/unstage", { method: "POST", body: JSON.stringify({ files }) }),
  gitCommit: (message: string) =>
    request("/git/commit", { method: "POST", body: JSON.stringify({ message }) }),
  gitPull: (remote?: string, branch?: string) =>
    request("/git/pull", { method: "POST", body: JSON.stringify({ remote: remote || "origin", branch }) }),
  gitPush: (remote?: string, branch?: string) =>
    request("/git/push", { method: "POST", body: JSON.stringify({ remote: remote || "origin", branch }) }),
  gitCreateBranch: (name: string, checkout: boolean = true) =>
    request("/git/branch", { method: "POST", body: JSON.stringify({ name, checkout }) }),
  gitCheckout: (branch: string) =>
    request("/git/checkout", { method: "POST", body: JSON.stringify({ branch }) }),
  gitDeleteBranch: (name: string) =>
    request(`/git/branch?name=${encodeURIComponent(name)}`, { method: "DELETE" }),
  gitStashSave: (message?: string) =>
    request("/git/stash", { method: "POST", body: JSON.stringify({ message }) }),
  gitStashPop: () =>
    request("/git/stash/pop", { method: "POST", body: JSON.stringify({}) }),
  gitDiscard: (files: string[]) =>
    request("/git/discard", { method: "POST", body: JSON.stringify({ files }) }),

  // Upload
  uploadFile: async (file: File) => {
    const formData = new FormData();
    formData.append("file", file);

    const timeoutController = new AbortController();
    const timeoutId = setTimeout(() => timeoutController.abort(), LONG_TIMEOUT_MS);

    try {
      const res = await signedFetch("/upload", { method: "POST", body: formData, signal: timeoutController.signal });
      clearTimeout(timeoutId);
      if (!res.ok) {
        const msg = await parseErrorResponse(res, "/upload");
        throw new Error(msg);
      }
      return res.json();
    } catch (err: unknown) {
      clearTimeout(timeoutId);
      const error = err as Error;
      if (error.name === "AbortError") {
        throw new Error(`Request timed out after ${LONG_TIMEOUT_MS / 1000} seconds`);
      }
      if (error instanceof TypeError) {
        throw new Error("Network error: Unable to reach the server. Check that havn is running.");
      }
      throw error;
    }
  },

  // Environment
  getEnvironment: () => request("/environment"),
  switchEnvironment: (envName: string) =>
    request(`/environment/${envName}`, { method: "PUT" }),

  // Branch warehouses (a warehouse per git branch)
  getBranch: () => request("/branch"),
  getBranchNumbers: () => request("/branch/numbers"),
  setBranchWarehouses: (enabled: boolean) =>
    request("/branch/own-warehouse", { method: "PUT", body: JSON.stringify({ enabled }) }),
  getBranchStatus: () => request("/branch/status"),
  buildBranch: (opts: { force?: boolean; prune?: boolean; plan?: boolean } = {}) =>
    request("/branch/build", { method: "POST", body: JSON.stringify(opts) }),
  diffBranch: (opts: { models?: string[]; full?: boolean } = {}) =>
    request("/branch/diff", { method: "POST", body: JSON.stringify(opts) }),
  listBranchWarehouses: () => request("/branch/list"),

  // Seeds
  listSeeds: () => request("/seeds"),
  runSeeds: (force: boolean = false, schema_name: string = "seeds") =>
    request("/seeds", {
      method: "POST",
      body: JSON.stringify({ force, schema_name }),
    }),

  // Sources
  listSources: () => request("/sources"),
  checkSourceFreshness: () => request("/sources/freshness"),

  // Exposures
  listExposures: () => request("/exposures"),

  // Autocomplete
  getAutocomplete: () => request("/autocomplete"),

  // Full DAG (with seeds, sources, exposures)
  getFullDAG: () => request("/dag/full"),

  // Model notebook view
  getModelNotebookView: (modelName: string) => request(`/models/${modelName}/notebook-view`),
  // Everything the editor workbench shows for the model defined in `path`.
  /** What people see of these tables: dashboards, reports, answers, metrics and exports, also through the models made from them. */
  getUsedBy: (tables: string[]) => request(`/used-by?${tables.map((t) => `table=${encodeURIComponent(t)}`).join("&")}`),
  getModelWorkbench: (path: string) => request(`/models/workbench?path=${encodeURIComponent(path)}`),

  // Run a Python model's function on the editor buffer; returns its first rows.
  previewPythonModel: (path: string, content: string, limit: number = 100) =>
    request<{ model: string; columns: string[]; rows: unknown[][]; truncated: boolean; output: string }>(
      "/models/preview-python",
      { method: "POST", body: JSON.stringify({ path, content, limit }) },
    ),

  /** What an export script would write, without writing it: the editor's text is what runs. */
  previewExport: (path: string, source: string) =>
    request<ExportPreviewResult>("/exports/preview", { method: "POST", body: JSON.stringify({ script_path: path, source }), timeoutMs: 150_000 }),

  /** A PDF, picture or web page an export preview made, as the signed-in user. */
  exportKeptFile: async (token: string, file: string) => {
    const res = await signedFetch(`/exports/previews/${encodeURIComponent(token)}/${encodeURIComponent(file)}`);
    if (!res.ok) throw new Error(await parseErrorResponse(res, "/exports/previews"));
    return res.blob();
  },

  // Create model
  createModel: (
    name: string,
    schema_name: string = "bronze",
    materialized: string = "table",
    sql: string = "",
    language: "sql" | "python" = "sql",
  ) =>
    request("/models/create", {
      method: "POST",
      body: JSON.stringify({ name, schema_name, materialized, sql, language }),
    }),

  // Check (validation + assertions + contracts)
  runCheck: () => request("/check", { method: "POST" }),

  // Unit tests (tests/unit/*.yml)
  exampleUnitTest: (model: string) => request<{ path: string; content: string }>(`/unit-tests/example?model=${encodeURIComponent(model)}`),
  getUnitTests: () =>
    request<{ tests: UnitTestInfo[]; errors: string[] }>("/unit-tests"),
  runUnitTests: (model: string | null = null) =>
    request<UnitTestRunResult>("/unit-tests/run", {
      method: "POST",
      body: JSON.stringify(model ? { model } : {}),
    }),

  // Performance advisor
  getPerfSummary: (days: number = 7) => request<any>(`/perf/summary?days=${days}`),
  getPerfModel: (model: string) => request<any>(`/perf/models/${encodeURIComponent(model)}`),
  getPerfBuild: (id: string) => request<any>(`/perf/builds/${encodeURIComponent(id)}`),
  getPerfDiff: (fast: string, slow: string) =>
    request<any>(`/perf/diff?fast=${encodeURIComponent(fast)}&slow=${encodeURIComponent(slow)}`),
  getPerfAdvice: (includeDismissed: boolean = false) =>
    request<any[]>(`/perf/advice?include_dismissed=${includeDismissed}`),
  setPerfAdviceState: (model: string, rule: string, status: string, days: number | null = null) =>
    request<any>("/perf/advice/state", {
      method: "POST",
      body: JSON.stringify(days ? { model, rule, status, days } : { model, rule, status }),
    }),
  getPerfCriticalPath: (runId: string) => request<any>(`/perf/runs/${encodeURIComponent(runId)}/critical-path`),
  // Ask the warehouse (semantic-layer questions)
  getAskStatus: () => request<Record<string, unknown>>("/ask/status"),
  ask: (
    question: string,
    history: { question: string; spec: Record<string, unknown> | null }[] = [],
    options: { exploratory?: boolean; summarize?: boolean; conversation?: string } = {},
  ) =>
    request<Record<string, any>>("/ask", {
      method: "POST",
      body: JSON.stringify({ question, history, ...options }),
    }),
  /** What this person asked in the last days: how each was answered, and not the numbers. */
  getAskConversations: () =>
    request<{ conversations: { id: string; at: string; turns: { question: string; answer: Record<string, any> }[] }[]; days: number }>("/ask/conversations"),
  clearAskConversations: () => request("/ask/conversations", { method: "DELETE" }),
  acceptSuggestedMetric: (definition: Record<string, unknown>, path: string | null = null) =>
    request<{ path: string }>("/ask/accept-metric", {
      method: "POST",
      body: JSON.stringify({ definition, path }),
    }),

  // Change sets (verified agent changes)
  listChangeSets: (openOnly: boolean = true) =>
    request<{ changesets: Record<string, any>[] }>(`/changesets?open=${openOnly ? "true" : "false"}`),
  getChangeSet: (id: string) => request<Record<string, any>>(`/changesets/${encodeURIComponent(id)}`),
  verifyChangeSet: (id: string) =>
    request<Record<string, any>>(`/changesets/${encodeURIComponent(id)}/verify`, { method: "POST" }),
  applyChangeSet: (id: string, force: boolean = false) =>
    request<Record<string, any>>(`/changesets/${encodeURIComponent(id)}/apply`, {
      method: "POST",
      body: JSON.stringify({ force }),
    }),
  discardChangeSet: (id: string) =>
    request<Record<string, any>>(`/changesets/${encodeURIComponent(id)}/discard`, { method: "POST" }),

  // Contracts
  runContracts: () => request("/contracts/run", { method: "POST" }),

  // Lineage
  getLineage: (modelName: string) => request(`/lineage/${modelName}`),
  getAllLineage: () => request("/lineage"),

  // Alerts
  getAlertHistory: (limit: number = 50) => request(`/alerts?limit=${limit}`),
  getAlertSettings: () => request<AlertSettings>("/alerts/settings"),
  saveAlertSettings: (settings: AlertChanges) =>
    request<AlertSettings>("/alerts/settings", { method: "PUT", body: JSON.stringify(settings) }),
  saveMailServer: (mail: MailServer & { password?: string }) =>
    request<AlertSettings>("/mail/settings", { method: "PUT", body: JSON.stringify(mail) }),
  testMail: (to: string) => request("/mail/test", { method: "POST", body: JSON.stringify({ to }) }),
  testHeartbeat: () => request("/alerts/heartbeat/test", { method: "POST" }),
  testAlert: (channel: string, config: { slack_webhook_url?: string; webhook_url?: string }) =>
    request("/alerts/test", { method: "POST", body: JSON.stringify({ channel, ...config }) }),

  // CDC
  getCDCStatus: () => request("/cdc"),
  resetCDCWatermark: (name: string) =>
    request(`/cdc/${encodeURIComponent(name)}/reset`, { method: "POST" }),

  // Governance: row policies, user attributes, preview as user
  getGovernance: () => request<any>("/governance"),
  listRowPolicies: () => request<any[]>("/governance/row-policies"),
  createRowPolicy: (policy: unknown) =>
    request("/governance/row-policies", { method: "POST", body: JSON.stringify(policy) }),
  updateRowPolicy: (id: string, updates: unknown) =>
    request(`/governance/row-policies/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(updates) }),
  deleteRowPolicy: (id: string) =>
    request(`/governance/row-policies/${encodeURIComponent(id)}`, { method: "DELETE" }),
  setUserAttributes: (username: string, attributes: Record<string, unknown>) =>
    request<any>(`/users/${encodeURIComponent(username)}/attributes`, { method: "PUT", body: JSON.stringify({ attributes }) }),
  previewAsUser: (username: string, sql: string, limit = 200) =>
    request<any>("/governance/preview", { method: "POST", body: JSON.stringify({ username, sql, limit }) }),

  // Masking
  getMaskingMethods: () => request<any>("/masking/methods"),
  listMaskingPolicies: () => request("/masking/policies"),
  createMaskingPolicy: (policy: unknown) =>
    request("/masking/policies", { method: "POST", body: JSON.stringify(policy) }),
  updateMaskingPolicy: (id: number, updates: unknown) =>
    request(`/masking/policies/${id}`, { method: "PUT", body: JSON.stringify(updates) }),
  deleteMaskingPolicy: (id: number) =>
    request(`/masking/policies/${id}`, { method: "DELETE" }),

  // Quality
  getFreshness: (maxHours: number = 24) => request(`/freshness?max_hours=${maxHours}`),
  getProfiles: () => request("/profiles"),
  getAssertions: (limit: number = 100) => request(`/assertions?limit=${limit}`),
  getContracts: () => request("/contracts"),
  getContractHistory: () => request("/contracts/history"),
  getContractModelHistory: (model: string) => request(`/contracts/${encodeURIComponent(model)}/history`),

  // Anomaly Detection
  getAnomalies: (limit: number = 100, model?: string) => {
    const params = model ? `?limit=${limit}&model=${encodeURIComponent(model)}` : `?limit=${limit}`;
    return request(`/anomalies${params}`);
  },
  getModelAnomalies: (model: string, limit: number = 50) =>
    request(`/anomalies/${encodeURIComponent(model)}?limit=${limit}`),
  getAnomalyConfig: () => request("/anomalies/config"),
  updateAnomalyConfig: (config: { enabled?: boolean; lookback?: number; threshold?: number }) =>
    request("/anomalies/config", { method: "PUT", body: JSON.stringify(config) }),
  getWatchedNumbers: () => request("/anomalies/watched"),
  getModelProfileHistory: (model: string, limit: number = 30) =>
    request(`/anomalies/${encodeURIComponent(model)}/history?limit=${limit}`),

  // Impact analysis
  getImpactAnalysis: (model: string, column?: string) => {
    const params = column ? `?column=${encodeURIComponent(column)}` : "";
    return request(`/impact/${encodeURIComponent(model)}${params}`);
  },

  // Wiki
  listWikiPages: () => request("/wiki"),
  getWikiPage: (slug: string) => request(`/wiki/${encodeURIComponent(slug)}`),

  // Rewind (Pipeline Time Travel)
  getRewindRuns: (limit: number = 100) => request(`/rewind/runs?limit=${limit}`),
  getRewindSnapshots: (limit: number = 5000) => request(`/rewind/snapshots?limit=${limit}`),
  getRunSnapshots: (runId: string) => request(`/rewind/snapshots/${runId}`),
  getSnapshotSample: (runId: string, modelName: string, limit: number = 100) =>
    request(`/rewind/sample/${runId}/${modelName}?limit=${limit}`),
  getHolds: () => request<Record<string, { held_at: string | null; held_by: string | null; reason: string }>>("/rewind/holds"),
  releaseModel: (modelName: string) =>
    request("/rewind/release", { method: "POST", body: JSON.stringify({ model_name: modelName }) }),
  getModelBuilders: (modelName: string) => request<{ name: string; next_run: string | null }[]>(`/rewind/builders/${modelName}`),
  restoreSnapshot: (runId: string, modelName: string, cascade: boolean = true, hold: boolean = true) =>
    request("/rewind/restore", {
      method: "POST",
      body: JSON.stringify({ run_id: runId, model_name: modelName, cascade, hold }),
    }),
  getDownstreamModels: (modelName: string) => request(`/rewind/downstream/${modelName}`),
  runRewindGC: () => request("/rewind/gc", { method: "POST" }),

  // Schema Sentinel
  runSentinelCheck: () => request("/sentinel/check", { method: "POST" }),
  getSentinelDiffs: (limit: number = 50) => request(`/sentinel/diffs?limit=${limit}`),
  getSentinelImpacts: (diffId: string) => request(`/sentinel/impacts/${diffId}`),
  getSentinelHistory: (sourceName: string, limit: number = 20) =>
    request(`/sentinel/history/${sourceName}?limit=${limit}`),
  getSentinelSources: () => request("/sentinel/sources"),
  applySentinelFix: (modelPath: string, oldName: string, newName: string) =>
    request("/sentinel/apply-fix", {
      method: "POST",
      body: JSON.stringify({ model_path: modelPath, old_name: oldName, new_name: newName }),
    }),
  resolveSentinelImpact: (diffId: string, modelName: string) =>
    request("/sentinel/resolve", {
      method: "POST",
      body: JSON.stringify({ diff_id: diffId, model_name: modelName }),
    }),

  // Dashboards
  listDashboards: (): Promise<Dashboard[]> => request("/dashboards"),
  listDashboardTemplates: () => request("/dashboards/templates"),
  createDashboard: (name: string, description: string = "", templateId?: string) =>
    request("/dashboards", {
      method: "POST",
      body: JSON.stringify({ name, description, template_id: templateId }),
    }),
  getDashboard: (id: string): Promise<DashboardFull> => request(`/dashboards/${id}`),
  updateDashboard: (id: string, updates: Record<string, unknown>) =>
    request(`/dashboards/${id}`, { method: "PUT", body: JSON.stringify(updates) }),
  /** What a filter on the page can be set to: its values, or how far a range goes. */
  dashboardFilterOptions: (id: string, filterId: string) => request<Choices>(`/dashboards/${id}/filters/${encodeURIComponent(filterId)}/options`),
  deletePage: (id: string, page: string) => request(`/dashboards/${id}/pages/${encodeURIComponent(page)}`, { method: "DELETE" }),
  /** Takes the last change back, or makes it again. One made elsewhere is asked about first: `ask` says what it is, and `sure` means it all the same. */
  stepDashboard: (id: string, way: "undo" | "redo", sure = false): Promise<{ said?: string; ask?: string; steps: DashboardSteps; dashboard: DashboardFull }> =>
    request(`/dashboards/${id}/${way}`, { method: "POST", body: JSON.stringify({ sure }) }),
  deleteDashboard: (id: string) =>
    request(`/dashboards/${id}`, { method: "DELETE" }),
  cloneDashboard: (id: string, name: string = "Copy") =>
    request(`/dashboards/${id}/clone?name=${encodeURIComponent(name)}`, { method: "POST" }),
  exportDashboard: (id: string): Promise<DashboardExport> =>
    request(`/dashboards/${id}/export`),
  importDashboard: (data: { dashboard: Record<string, unknown>; widgets: Record<string, unknown>[] }) =>
    request("/dashboards/import", {
      method: "POST",
      body: JSON.stringify(data),
    }),

  // Dashboard widgets
  addWidget: (dashboardId: string, widget: Record<string, unknown>) =>
    request(`/dashboards/${dashboardId}/widgets`, {
      method: "POST",
      body: JSON.stringify(widget),
    }),
  updateWidget: (dashboardId: string, widgetId: string, updates: Record<string, unknown>) =>
    request(`/dashboards/${dashboardId}/widgets/${widgetId}`, {
      method: "PUT",
      body: JSON.stringify(updates),
    }),
  updateWidgets: (dashboardId: string, changes: { id: string; updates: Record<string, unknown> }[]) =>
    request(`/dashboards/${dashboardId}/widgets`, { method: "PATCH", body: JSON.stringify({ changes }) }),
  updateWidgetPositions: (dashboardId: string, positions: { id: string; position: Record<string, number> }[]) =>
    request(`/dashboards/${dashboardId}/widgets/positions`, {
      method: "PATCH",
      body: JSON.stringify({ positions }),
    }),
  deleteWidget: (dashboardId: string, widgetId: string) =>
    request(`/dashboards/${dashboardId}/widgets/${widgetId}`, { method: "DELETE" }),

  // Dashboard widget queries
  // `period` is the dashboard's period for widgets that follow one: last12, this_year, last_year, all or YYYY-MM.
  /** The query behind a widget, and the files of the models it reads. */
  widgetSource: (dashboardId: string, widgetId: string): Promise<{ sql: string; models: { name: string; file: string | null }[] }> => request(`/dashboards/${dashboardId}/widgets/${widgetId}/source`),
  queryWidget: (dashboardId: string, widgetId: string, filters: Record<string, unknown> = {}, parameters: Record<string, unknown> = {}, period?: string | null, { click, drill }: { click?: Pressed[]; drill?: { column: string; value: unknown }[] } = {}): Promise<WidgetQueryResult> =>
    request(`/dashboards/${dashboardId}/widgets/${widgetId}/query`, {
      method: "POST",
      body: JSON.stringify({ filters, parameters, ...(period ? { period } : {}), ...(click ? { click } : {}), ...(drill ? { drill } : {}) }),
    }),
  /** The rows one mark of a widget is made of, with what the page shows around it. */
  markRows: (dashboardId: string, widgetId: string, body: { mark: { column: string; value: unknown }; filters?: Record<string, unknown>; parameters?: Record<string, unknown>; period?: string | null; click?: Pressed[] }): Promise<WidgetQueryResult> =>
    request(`/dashboards/${dashboardId}/widgets/${widgetId}/rows`, { method: "POST", body: JSON.stringify({ ...body, period: body.period || undefined }) }),
  /** Who has put their name to the numbers of a dashboard, and whether that still holds. */
  dashboardChecked: (dashboardId: string) => request<{ signed: { name: string; at: string; holds: boolean } | null }>(`/dashboards/${dashboardId}/checked`),
  checkDashboard: (dashboardId: string, checked: boolean) =>
    request<{ signed: { name: string; at: string; holds: boolean } | null }>(`/dashboards/${dashboardId}/checked`, { method: "PUT", body: JSON.stringify({ checked }) }),
  /** A widget that is not saved yet, read as it will be on the dashboard. */
  previewWidget: (dashboardId: string, body: { widget_id?: string; widget_type: string; chart_type?: string | null; sql_query?: string; source?: string; source_ref?: string; config: Record<string, unknown>; filters?: Record<string, unknown>; parameters?: Record<string, unknown>; period?: string | null; click?: Pressed[] }): Promise<WidgetQueryResult> =>
    request(`/dashboards/${dashboardId}/preview`, { method: "POST", body: JSON.stringify({ ...body, period: body.period || undefined }) }),
  /** The figures of `metrics/`, as a widget can show them. */
  metrics: () => request<{ metrics: MetricFigure[]; errors: string[] }>("/semantic/metrics"),
  relations: () => request<RelationFile>("/relations"),
  saveRelations: (body: Pick<RelationFile, "relations" | "columns"> & { stamp?: string }) => request<RelationFile>("/relations", { method: "PUT", body: JSON.stringify(body) }),
  suggestRelations: () => request<{ relations: FoundRelation[]; columns: { column: string; of: string }[] }>("/relations/suggest", { method: "POST" }),
  drillChoices: (sql_query: string, parameters: Record<string, unknown> = {}) =>
    request<{ columns: { column: string; type: string; timed: boolean }[]; problem?: string }>("/dashboards/drill-choices", {
      method: "POST",
      body: JSON.stringify({ sql_query, parameters }),
    }),
  queryDashboardBatch: (dashboardId: string, filters: Record<string, unknown> = {}, parameters: Record<string, unknown> = {}, period?: string | null, { widgets, fresh, click }: { widgets?: string[]; fresh?: boolean; click?: Pressed[] } = {}) =>
    request<{ results: Record<string, WidgetQueryResult> }>(`/dashboards/${dashboardId}/query-batch`, {
      method: "POST",
      body: JSON.stringify({ filters, parameters, ...(period ? { period } : {}), ...(widgets ? { widgets } : {}), ...(fresh ? { fresh } : {}), ...(click ? { click } : {}) }),
    }),
  clearDashboardCache: (dashboardId: string) =>
    request(`/dashboards/${dashboardId}/cache`, { method: "DELETE" }),

  // Published dashboards: share links (management needs an account)
  listDashboardShares: (dashboardId: string) =>
    request<DashboardShare[]>(`/dashboards/${dashboardId}/shares`),
  createDashboardShare: (dashboardId: string, body: ShareCreate) =>
    request<DashboardShare>(`/dashboards/${dashboardId}/shares`, { method: "POST", body: JSON.stringify(body) }),
  updateDashboardShare: (shareId: string, body: { expires_in_days?: number; expires_at?: string; clear_expiry?: boolean }) =>
    request<DashboardShare>(`/shares/${encodeURIComponent(shareId)}`, { method: "PATCH", body: JSON.stringify(body) }),
  revokeDashboardShare: (shareId: string) =>
    request<DashboardShare>(`/shares/${encodeURIComponent(shareId)}`, { method: "DELETE" }),

  // Published dashboards: the read-only API behind /p/<key>
  getPublished: (key: string) => request<PublishedDashboard>(`/published/${encodeURIComponent(key)}`),
  queryPublished: (key: string, filters: Record<string, unknown> = {}, parameters: Record<string, unknown> = {}, widgetIds?: string[]) =>
    request<{ results: Record<string, WidgetQueryResult>; freshness: Freshness }>(`/published/${encodeURIComponent(key)}/query`, {
      method: "POST",
      body: JSON.stringify({ filters, parameters, ...(widgetIds ? { widget_ids: widgetIds } : {}) }),
      retryable: true,
    }),
  publishedFilterOptions: (key: string, filterId: string) =>
    request<Choices>(`/published/${encodeURIComponent(key)}/filters/${encodeURIComponent(filterId)}/options`, {
      method: "POST",
      retryable: true,
    }),

  // Scheduled reports
  reportCapabilities: () => request<ReportCapabilities>("/reports/capabilities"),
  listReports: () => request<Report[]>("/reports"),
  getReport: (id: string) => request<Report & { deliveries: ReportDelivery[] }>(`/reports/${encodeURIComponent(id)}`),
  createReport: (body: Partial<Report>) =>
    request<Report>("/reports", { method: "POST", body: JSON.stringify(body) }),
  updateReport: (id: string, body: Partial<Report>) =>
    request<Report>(`/reports/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(body) }),
  deleteReport: (id: string) => request(`/reports/${encodeURIComponent(id)}`, { method: "DELETE" }),
  sendReport: (id: string, force = false) =>
    request<ReportDelivery>(`/reports/${encodeURIComponent(id)}/send?force=${force ? "true" : "false"}`, { method: "POST" }),
  previewReport: (id: string) =>
    request<ReportPreview>(`/reports/${encodeURIComponent(id)}/preview`, { method: "POST" }),
  downloadReport: async (id: string, format: "pdf" | "png" | "html") => {
    const res = await signedFetch(`/reports/${encodeURIComponent(id)}/render?format=${format}`);
    if (!res.ok) {
      let detail = res.statusText;
      try { detail = (await res.json()).detail || detail; } catch { /* not JSON */ }
      throw new Error(detail);
    }
    return res.blob();
  },

  // Orchestration Jobs
  /** `streams`: the streams of project.yml after the jobs, as `kind: "stream"`. */
  listJobs: ({ streams = false }: { streams?: boolean } = {}) => request<OrchestrationJob[]>(streams ? "/jobs?streams=true" : "/jobs"),
  getJob: (name: string) =>
    request<OrchestrationJob & { plan: JobPlan }>(`/jobs/${encodeURIComponent(name)}`),
  /** What a job with these targets would run now, before it is saved. */
  planJob: (data: { targets: string[]; resolve?: string; exclude?: string[] }) =>
    request<JobPlan>("/jobs/plan", { method: "POST", body: JSON.stringify(data), retryable: true }),
  getJobPlan: (name: string) =>
    request<JobPlan>(`/jobs/${encodeURIComponent(name)}/plan`),
  runJob: (name: string) =>
    request(`/jobs/${encodeURIComponent(name)}/run`, { method: "POST" }),
  createJob: (data: Partial<OrchestrationJob>) =>
    request("/jobs", { method: "POST", body: JSON.stringify(data) }),
  updateJob: (name: string, data: Partial<OrchestrationJob>) =>
    request(`/jobs/${encodeURIComponent(name)}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  deleteJob: (name: string) =>
    request(`/jobs/${encodeURIComponent(name)}`, { method: "DELETE" }),
  getJobHistory: (name: string, limit: number = 50) =>
    request<JobRun[]>(`/jobs/${encodeURIComponent(name)}/history?limit=${limit}`),
  listJobRuns: (limit: number = 100, job?: string) =>
    request<JobRun[]>(
      `/job-runs?limit=${limit}${job ? `&job=${encodeURIComponent(job)}` : ""}`,
    ),
  getJobRun: (id: string) => request<JobRun>(`/job-runs/${id}`),
  cancelJobRun: (id: string) =>
    request(`/job-runs/${id}/cancel`, { method: "POST" }),

  // Step data preview (inline in Job Results)
  getStepPreview: (schema: string, table: string, limit: number = 10) =>
    request<{ columns: string[]; rows: any[][]; table: string }>(
      `/step-preview/${encodeURIComponent(schema)}/${encodeURIComponent(table)}?limit=${limit}`,
    ),

  // Orchestration DAG picker
  getOrchestrationDag: () => request<OrchestrationDag>("/dag/orchestration"),

  // Pull requests
  listPrs: (status?: string) =>
    request<PullRequest[]>(`/prs${status ? `?status=${encodeURIComponent(status)}` : ""}`),
  createPr: (data: {
    title: string;
    description?: string;
    base_ref: string;
    head_ref: string;
    author?: string;
    require_approval?: boolean;
  }) => request<PullRequest>("/prs", { method: "POST", body: JSON.stringify(data) }),
  getPr: (id: string) => request<PullRequest>(`/prs/${encodeURIComponent(id)}`),
  updatePr: (
    id: string,
    data: { title?: string; description?: string; require_approval?: boolean },
  ) =>
    request<PullRequest>(`/prs/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  closePr: (id: string, user: string = "local") =>
    request<PullRequest>(`/prs/${encodeURIComponent(id)}/close`, {
      method: "POST",
      body: JSON.stringify({ user }),
    }),
  listPrComments: (id: string) =>
    request<PRComment[]>(`/prs/${encodeURIComponent(id)}/comments`),
  addPrComment: (
    id: string,
    data: {
      body: string;
      author?: string;
      comment_type?: string;
      file?: string;
      line?: number;
    },
  ) =>
    request<PRComment>(`/prs/${encodeURIComponent(id)}/comments`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  approvePr: (id: string, reviewer: string = "local") =>
    request<PullRequest>(`/prs/${encodeURIComponent(id)}/approve`, {
      method: "POST",
      body: JSON.stringify({ reviewer }),
    }),
  requestPrChanges: (id: string, reviewer: string = "local", reason: string = "") =>
    request<PullRequest>(`/prs/${encodeURIComponent(id)}/request-changes`, {
      method: "POST",
      body: JSON.stringify({ reviewer, reason }),
    }),
  buildPr: (id: string) =>
    request<{ status: string; pr_id: string }>(`/prs/${encodeURIComponent(id)}/build`, {
      method: "POST",
    }),
  getPrBuild: (id: string) =>
    request<PrBuild | { pr_id: string; status: string }>(
      `/prs/${encodeURIComponent(id)}/build`,
    ),
  mergePr: (id: string, user: string = "local") =>
    request<{ success: boolean; merge_commit?: string; base_ref?: string; head_ref?: string }>(
      `/prs/${encodeURIComponent(id)}/merge`,
      { method: "POST", body: JSON.stringify({ user }) },
    ),
  undoMerge: (id: string, user: string = "local") =>
    request<{ commit: string; base_ref: string }>(`/prs/${encodeURIComponent(id)}/undo`, { method: "POST", body: JSON.stringify({ user }) }),
  keepAiReview: (id: string, text: string, author: string) =>
    request<PRComment[]>(`/prs/${encodeURIComponent(id)}/ai-review`, { method: "POST", body: JSON.stringify({ text, author }) }),
  getPrReviewPrompt: async (id: string): Promise<string> => {
    // Plain-text endpoint — bypass the JSON wrapper
    const res = await signedFetch(`/prs/${encodeURIComponent(id)}/review-prompt`);
    if (!res.ok) throw new Error(`Failed to load review prompt: ${res.status}`);
    return await res.text();
  },
  getPrDiff: (id: string) =>
    request<{ files: string[]; changes: any[]; base_ref: string; head_ref: string }>(
      `/prs/${encodeURIComponent(id)}/diff`,
    ),
  getPrLineageImpact: (id: string) =>
    request<{ changed: string[]; impacted: string[] }>(
      `/prs/${encodeURIComponent(id)}/lineage-impact`,
    ),
  // Ship page: the change, its impact graph, build, and merge gate in one call.
  getPrReview: (id: string) => request<any>(`/prs/${encodeURIComponent(id)}/review`),
  getPrStateStatus: () => request<PrStateStatus>("/prs/state-status"),

  // Deploy a git ref to an environment (with rollback on failure)
  getDeployTargets: () => request<any>("/deploy/targets"),
  getDeployPlan: (env: string, ref: string) =>
    request<any>(`/deploy/plan?env=${encodeURIComponent(env)}&ref=${encodeURIComponent(ref)}`),
  startDeploy: (data: { env: string; ref: string; pr_id?: string }) =>
    request<any>("/deploys", { method: "POST", body: JSON.stringify(data) }),
  getDeploy: (id: string) => request<any>(`/deploys/${encodeURIComponent(id)}`),
  // Put an interrupted deploy's target back from its pre-deploy snapshot
  restoreDeploy: (id: string) =>
    request<any>(`/deploys/${encodeURIComponent(id)}/restore`, { method: "POST" }),
  listDeploys: (prId?: string) =>
    request<any[]>(`/deploys${prId ? `?pr_id=${encodeURIComponent(prId)}` : ""}`),

  // DuckDB limits in project.yml. "" / 0 clear a setting; null leaves it as is.
  getDatabaseConfig: () =>
    request<{ memory_limit: string; threads: number | null }>("/config/database"),
  updateDatabaseConfig: (body: { memory_limit?: string | null; threads?: number | null }) =>
    request<{ status: string }>("/config/database", { method: "PUT", body: JSON.stringify(body) }),

  // The currency of the project's amounts: `set` in project.yml, or read from the accounts.
  getCurrency: () => request<{ set: string | null; used: string | null }>("/config/currency"),
  updateCurrency: (currency: string) =>
    request<{ set: string | null; used: string | null }>("/config/currency", { method: "PUT", body: JSON.stringify({ currency }) }),

  getRunning: () => request<RunningItem[]>("/running"),
  stopRunning: (id: string) => request<{ status: string }>(`/running/${encodeURIComponent(id)}/stop`, { method: "POST" }),

  // Resources
  getResources: () => request<ResourceSnapshot>("/resources"),
  updateResourceAllocation: (body: ResourceAllocationUpdate) =>
    request<{ updated: string; snapshot: ResourceSnapshot }>("/resources/allocation", {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  cancelResourceTask: (taskId: string) =>
    request(`/resources/cancel/${encodeURIComponent(taskId)}`, { method: "POST" }),
  streamResources: (onSnapshot: (snap: ResourceSnapshot) => void, signal?: AbortSignal) => {
    const ctrl = new AbortController();
    if (signal) signal.addEventListener("abort", () => ctrl.abort());
    (async () => {
      try {
        const resp = await signedFetch("/resources/stream", { signal: ctrl.signal });
        if (!resp.body) return;
        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buf = "";
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += decoder.decode(value, { stream: true });
          let idx;
          while ((idx = buf.indexOf("\n\n")) !== -1) {
            const frame = buf.slice(0, idx);
            buf = buf.slice(idx + 2);
            const line = frame.startsWith("data: ") ? frame.slice(6) : frame;
            try {
              onSnapshot(JSON.parse(line));
            } catch {
              /* ignore malformed frame */
            }
          }
        }
      } catch {
        /* aborted or disconnected */
      }
    })();
    return () => ctrl.abort();
  },

  // Live models: continuous refresh from streaming ingest
  getLiveStatus: () => request<LiveStatus>("/live/status"),
  startLiveRunner: () => request<{ running: boolean }>("/live/start", { method: "POST" }),
  stopLiveRunner: () => request<{ running: boolean }>("/live/stop", { method: "POST" }),
  pauseLiveModel: (model: string) =>
    request(`/live/models/${encodeURIComponent(model)}/pause`, { method: "POST" }),
  resumeLiveModel: (model: string) =>
    request(`/live/models/${encodeURIComponent(model)}/resume`, { method: "POST" }),
  refreshLiveModel: (model: string) =>
    request(`/live/models/${encodeURIComponent(model)}/refresh`, { method: "POST" }),
  /** Follow GET /live/events (SSE). Calls onEvent(type, data); returns a stop function. */
  streamLiveEvents: (onEvent: (type: string, data: any, id?: number) => void, signal?: AbortSignal) => {
    const ctrl = new AbortController();
    if (signal) signal.addEventListener("abort", () => ctrl.abort());
    (async () => {
      let after = 0;
      // Reconnect with backoff until stopped: the stream ends when the
      // server restarts, and a live view should simply carry on.
      for (let attempt = 0; !ctrl.signal.aborted; attempt++) {
        try {
          const resp = await signedFetch(`/live/events?after=${after}`, { signal: ctrl.signal });
          if (!resp.body) return;
          attempt = 0;
          const reader = resp.body.getReader();
          const decoder = new TextDecoder();
          let buf = "";
          while (true) {
            const { value, done } = await reader.read();
            if (done) break;
            buf += decoder.decode(value, { stream: true });
            let idx;
            while ((idx = buf.indexOf("\n\n")) !== -1) {
              const frame = parseSSEFrame(buf.slice(0, idx));
              buf = buf.slice(idx + 2);
              if (!frame) continue;
              if (frame.id) after = Number(frame.id) || after;
              onEvent(frame.event, frame.data, frame.id ? Number(frame.id) : undefined);
            }
          }
        } catch {
          if (ctrl.signal.aborted) return;
        }
        await new Promise((r) => setTimeout(r, Math.min(1000 * 2 ** attempt, 15000)));
      }
    })();
    return () => ctrl.abort();
  },
};

/** One `id:`/`event:`/`data:` SSE frame, or null for a comment / keepalive. */
export function parseSSEFrame(frame: string): { id?: string; event: string; data: any } | null {
  let id: string | undefined;
  let event = "message";
  const data: string[] = [];
  for (const line of frame.split("\n")) {
    if (line.startsWith(":")) continue;
    if (line.startsWith("id: ")) id = line.slice(4);
    else if (line.startsWith("event: ")) event = line.slice(7);
    else if (line.startsWith("data: ")) data.push(line.slice(6));
  }
  if (!data.length) return null;
  try {
    return { id, event, data: JSON.parse(data.join("\n")) };
  } catch {
    return null;
  }
}

export interface LiveInput {
  source: string;
  consumed: number;
  watermark: number;
  behind: number;
}

export interface LiveModelStatus {
  model: string;
  materialized: string;
  strategy?: string | null;
  cdc?: boolean;
  live_interval?: number | null;
  status: "live" | "behind" | "waiting" | "failing" | "paused";
  waiting_on?: string | null;
  lag_seconds: number;
  events_per_second?: number;
  inputs: LiveInput[];
  paused?: boolean;
  consecutive_failures?: number;
  next_retry_at?: string | null;
  last_error?: string | null;
  last_refresh_at?: string | null;
  last_duration_ms?: number;
  last_lag_ms?: number | null;
  refreshes?: number;
  rows_total?: number;
  refreshing?: boolean;
}

export interface LiveSourceStatus {
  source: string;
  kind: "source" | "model";
  watermark: number;
  rows_total: number;
  advanced_at: string | null;
  events_per_second: number;
  consumers: string[];
}

export interface LiveStatus {
  now?: string;
  runner: {
    running: boolean;
    started_at?: string | null;
    cycles?: number;
    refreshes?: number;
    events_seen?: number;
    last_cycle_at?: string | null;
    last_cycle_ms?: number;
    discovery_error?: string | null;
  };
  settings: Record<string, number | boolean>;
  models: LiveModelStatus[];
  sources: LiveSourceStatus[];
  max_lag_seconds: number;
}

export interface ResourceCategory {
  name: string;
  memory_gb: number;
  threads: number;
  max_concurrent: number;
  active: number;
  utilization: number;
}

export interface ResourceTask {
  task_id: string;
  category: string;
  label: string;
  started_at: number;
  finished_at: number | null;
  status: string;
  rows_processed: number;
  duration_ms: number;
  error: string | null;
}

export interface ResourceSnapshot {
  categories: ResourceCategory[];
  active: ResourceTask[];
  recent: ResourceTask[];
  total_memory_gb: number;
  total_active: number;
}

export interface ResourceAllocationUpdate {
  category: "transform" | "query" | "streaming" | "system";
  memory_gb: number;
  threads: number;
  max_concurrent: number;
}

// ---- Macro types ----

export interface MacroParam {
  name: string;
  type: string;
}

export interface MacroInfo {
  name: string;
  kind: "scalar" | "table" | "sql";
  params: MacroParam[];
  return_type: string;
  docstring: string;
  source_file: string;
}

let _macrosCache: MacroInfo[] | null = null;
let _macrosCacheTime = 0;
const _MACROS_TTL_MS = 5 * 60 * 1000;

export async function getMacros(): Promise<MacroInfo[]> {
  const now = Date.now();
  if (_macrosCache && now - _macrosCacheTime < _MACROS_TTL_MS) {
    return _macrosCache;
  }
  try {
    const macros = await request<MacroInfo[]>("/macros");
    _macrosCache = macros;
    _macrosCacheTime = now;
    return macros;
  } catch {
    return _macrosCache || [];
  }
}

export function invalidateMacrosCache(): void {
  _macrosCache = null;
  _macrosCacheTime = 0;
}

if (typeof window !== "undefined") {
  window.addEventListener("focus", () => {
    const now = Date.now();
    if (_macrosCacheTime > 0 && now - _macrosCacheTime > _MACROS_TTL_MS) {
      _macrosCache = null;
    }
  });
}
