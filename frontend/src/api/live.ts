import { parseSSEFrame, request, signedFetch } from "./request";
import type { LiveStatus, ResourceAllocationUpdate, ResourceSnapshot } from "./types/live";

export const live = {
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
