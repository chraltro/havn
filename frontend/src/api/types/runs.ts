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

export interface StreamConfig {
  description?: string;
  schedule?: string;
  steps: { ingest?: string[]; transform?: string[]; export?: string[] }[];
}
