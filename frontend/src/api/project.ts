import { request } from "./request";
import type { BackupEntry, ModelChoice, WentBack } from "./types/files";
import type { RunningItem } from "./types/runs";

export const project = {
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
  clearSampleProject: () => request("/project/clear-sample", { method: "POST" }),

  // DuckDB limits in project.yml. "" / 0 clear a setting; null leaves it as is.
  getDatabaseConfig: () =>
    request<{ memory_limit: string; threads: number | null }>("/config/database"),
  updateDatabaseConfig: (body: { memory_limit?: string | null; threads?: number | null }) =>
    request<{ status: string }>("/config/database", { method: "PUT", body: JSON.stringify(body) }),

  // The currency of the project's amounts: `set` in project.yml, or read from the accounts.
  getCurrency: () => request<{ set: string | null; used: string | null }>("/config/currency"),
  updateCurrency: (currency: string) =>
    request<{ set: string | null; used: string | null }>("/config/currency", { method: "PUT", body: JSON.stringify({ currency }) }),

  // The language model that works out answers in the simple view.
  getModel: () => request<ModelChoice>("/config/model"),
  updateModel: (choice: { model: string; effort: string }) => request<ModelChoice>("/config/model", { method: "PUT", body: JSON.stringify(choice) }),

  getRunning: () => request<RunningItem[]>("/running"),
  stopRunning: (id: string) => request<{ status: string }>(`/running/${encodeURIComponent(id)}/stop`, { method: "POST" }),
};
