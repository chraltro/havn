import { request } from "./request";
import type { ScheduleFire } from "./types/runs";
import type { JobPlan, JobRun, OrchestrationDag, OrchestrationJob } from "./types/jobs";

export const jobs = {
  // Scheduler
  getScheduler: () => request("/scheduler"),
  getStarts: () => request("/scheduler/starts"),
  /** What on a dashboard no schedule refreshes. */
  getStandingStill: (id: string) =>
    request<{ tables: { name: string; script: string | null }[]; reads: string[]; scheduler_runs: boolean }>(
      `/dashboards/${encodeURIComponent(id)}/standing-still`,
    ),
  /** Planned times that no run came of, or not yet: waiting, skipped, missed or stopped before they started. */
  getPlannedNotRun: () => request<{ history: ScheduleFire[] }>("/scheduler/history?not_run=true&limit=200"),

  // Orchestration Jobs
  /** `streams`: the streams of project.yml after the jobs, as `kind: "stream"`. */
  listJobs: ({ streams = false }: { streams?: boolean } = {}) => request<OrchestrationJob[]>(streams ? "/jobs?streams=true" : "/jobs"),
  /** What a job with these targets would run now, before it is saved. */
  planJob: (data: { targets: string[]; resolve?: string; exclude?: string[] }) =>
    request<JobPlan>("/jobs/plan", { method: "POST", body: JSON.stringify(data), retryable: true }),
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
};
