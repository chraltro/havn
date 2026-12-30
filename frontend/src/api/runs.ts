import { request, signedFetch } from "./request";
import type { PipelineRun, RunComparison, StreamConfig, StreamResult } from "./types/runs";

export const runs = {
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

  // History
  getHistory: (limit: number = 50) => request(`/history?limit=${limit}`),
  getPipelineRuns: (limit: number = 50) => request<PipelineRun[]>(`/history/runs?limit=${limit}`),
  getPipelineRunDetail: (pipelineRunId: string) => request(`/history/runs/${pipelineRunId}`),
  getRunComparison: (pipelineRunId: string) => request<RunComparison>(`/history/runs/${pipelineRunId}/comparison`),

  // Rewind (Pipeline Time Travel)
  getRewindRuns: (limit: number = 100) => request(`/rewind/runs?limit=${limit}`),
  getRewindSnapshots: (limit: number = 5000) => request(`/rewind/snapshots?limit=${limit}`),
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
};
