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
