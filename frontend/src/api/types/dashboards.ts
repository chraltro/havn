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

export interface Freshness {
  as_of: string | null;
  newest: string | null;
  models: { name: string; last_built_at: string | null }[];
  unknown: string[];
  model_count?: number;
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
