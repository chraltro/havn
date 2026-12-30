import { request } from "./request";
import type { UnitTestInfo, UnitTestRunResult } from "./types/models";
import type { AlertChanges, AlertSettings, MailServer } from "./types/jobs";

export const quality = {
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
  getPerfAdvice: (includeDismissed: boolean = false) =>
    request<any[]>(`/perf/advice?include_dismissed=${includeDismissed}`),
  setPerfAdviceState: (model: string, rule: string, status: string, days: number | null = null) =>
    request<any>("/perf/advice/state", {
      method: "POST",
      body: JSON.stringify(days ? { model, rule, status, days } : { model, rule, status }),
    }),
  getPerfCriticalPath: (runId: string) => request<any>(`/perf/runs/${encodeURIComponent(runId)}/critical-path`),

  // Contracts
  runContracts: () => request("/contracts/run", { method: "POST" }),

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

  // Quality
  getFreshness: (maxHours: number = 24) => request(`/freshness?max_hours=${maxHours}`),
  getProfiles: () => request("/profiles"),
  getAssertions: (limit: number = 100) => request(`/assertions?limit=${limit}`),
  getContracts: () => request("/contracts"),
  getContractHistory: () => request("/contracts/history"),

  // Anomaly Detection
  getAnomalies: (limit: number = 100, model?: string) => {
    const params = model ? `?limit=${limit}&model=${encodeURIComponent(model)}` : `?limit=${limit}`;
    return request(`/anomalies${params}`);
  },
  getWatchedNumbers: () => request("/anomalies/watched"),
  getModelProfileHistory: (model: string, limit: number = 30) =>
    request(`/anomalies/${encodeURIComponent(model)}/history?limit=${limit}`),

  // Schema Sentinel
  runSentinelCheck: () => request("/sentinel/check", { method: "POST" }),
  getSentinelDiffs: (limit: number = 50) => request(`/sentinel/diffs?limit=${limit}`),
  getSentinelImpacts: (diffId: string) => request(`/sentinel/impacts/${diffId}`),
  getSentinelHistory: (sourceName: string, limit: number = 20) =>
    request(`/sentinel/history/${sourceName}?limit=${limit}`),
  getSentinelSources: () => request("/sentinel/sources"),
  resolveSentinelImpact: (diffId: string, modelName: string) =>
    request("/sentinel/resolve", {
      method: "POST",
      body: JSON.stringify({ diff_id: diffId, model_name: modelName }),
    }),
};
