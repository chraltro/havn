import type { ColumnInfo } from "./data";

/** One declared model unit test, from GET /api/unit-tests. */
export interface UnitTestInfo {
  name: string;
  model: string;
  description?: string;
  source_path?: string;
  given?: { ref: string; columns: Record<string, string>; row_count: number }[];
  expected_row_count?: number;
  ordered?: boolean;
}

/** One test outcome from POST /api/unit-tests/run. */
export interface UnitTestResult {
  name: string;
  model: string;
  status: "pass" | "fail" | "error";
  duration_ms: number;
  message: string;
  source_path?: string;
  columns: string[];
  missing_rows: Record<string, unknown>[];
  unexpected_rows: Record<string, unknown>[];
  missing_count: number;
  unexpected_count: number;
  warnings: string[];
}

export interface UnitTestRunResult {
  results: UnitTestResult[];
  load_errors: string[];
  duration_ms: number;
  passed: number;
  failed: number;
  errored: number;
  ok: boolean;
}

/** A model as listed by GET /api/models. */
export interface ModelInfo {
  name: string;
  schema: string;
  full_name: string;
  materialized?: string;
  depends_on?: string[];
  path?: string;
}

/** One diagnostic from POST /api/bind. Coordinates are 1-based file positions. */
export interface BindError {
  severity: "error" | "warning";
  message: string;
  /** null means the diagnostic applies to the whole file. */
  line: number | null;
  col: number | null;
  end_line: number | null;
  end_col: number | null;
  source: "bind" | "validate";
}

/** Result of a shadow bind of an unsaved buffer against the warehouse catalog. */
export interface BindResult {
  model: string | null;
  ok: boolean;
  errors: BindError[];
  /** Inferred output schema of the model. */
  columns: ColumnInfo[];
  /** Schema of each upstream relation, keyed by "schema.table". */
  upstream: Record<string, ColumnInfo[]>;
  duration_ms: number;
}

/**
 * One place a column is written, from the rename index.
 *
 * `start` and `end` are 0-based character offsets into the file, `end`
 * exclusive, so `content.slice(start, end)` is the identifier.
 */
export interface RenameSite {
  /** Model full_name, or "" for a YAML site that belongs to no model. */
  model: string;
  path: string;
  line: number;
  col: number;
  start: number;
  end: number;
  /** select, where, join, group, order, having, qualify, window or yaml. */
  clause: string;
  /** definition, reference, alias or yaml. */
  kind: string;
  /** False when the index could not attribute the mention to one relation. */
  resolved: boolean;
  text: string;
  needs_alias: boolean;
}

/** Something the rename index saw and refuses to rename around. */
export interface RenameBlocker {
  reason: string;
  model: string;
  path: string;
  message: string;
  line: number | null;
}

export interface RenameReferences {
  model: string;
  column: string;
  sites: RenameSite[];
  blocked: RenameBlocker[];
  models: string[];
}

/** One splice: replace `old_text` at [start, end) with `new_text`. */
export interface RenameEdit {
  path: string;
  start: number;
  end: number;
  old_text: string;
  new_text: string;
  kind: string;
  model: string;
  line: number;
}

/** A file the rename touches, with the content it would get. */
export interface RenameFileContent {
  path: string;
  content: string;
  /** Hash of what is on disk now, handed back to /apply as the conflict check. */
  file_hash: string;
}

export interface RenamePlan {
  model: string;
  column: string;
  new_name: string;
  sites: RenameSite[];
  blocked: RenameBlocker[];
  edits: RenameEdit[];
  files: RenameFileContent[];
  /** Set when the rename was refused; `edits` is then empty. */
  error?: string;
}

export interface RenameApplyResult {
  status: string;
  model: string;
  column: string;
  new_name: string;
  blocked: RenameBlocker[];
  files: { path: string; file_hash: string }[];
}

/** One CTE found in a buffer by POST /api/sql/ctes. */
export interface CteInfo {
  name: string;
  start_line: number;
  end_line: number;
  /** Complete "WITH ... SELECT * FROM <name>" query, without a LIMIT. */
  preview_sql: string;
}

export interface CteListResult {
  ctes: CteInfo[];
  /** Index into `ctes` of the CTE containing the requested line, if any. */
  active: number | null;
}

export interface TransformResult {
  results: Record<string, string>;
}

export interface LintViolation {
  file: string;
  line: number;
  col: number;
  code: string;
  description: string;
  fixable?: boolean;
}

export interface LintResult {
  violations: LintViolation[];
  count: number;
  fixed?: number;
  content?: string;
}
