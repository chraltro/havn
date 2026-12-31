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

/** The language model that works out answers. `models` is empty where its names are not known, as with another service. */
export interface ModelChoice {
  model: string;
  effort: string;
  models: { id: string; name: string }[];
  efforts: string[];
}
