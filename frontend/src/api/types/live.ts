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
