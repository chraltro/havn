export interface TableInfo {
  schema: string;
  name: string;
  type: string;
  column_count?: number;
  row_count?: number;
}

export interface TableDescription {
  schema: string;
  name: string;
  columns: ColumnInfo[];
  row_count?: number;
}

export interface ColumnInfo {
  name: string;
  type: string;
  nullable?: boolean;
}

export interface QueryResult {
  columns: string[];
  rows: unknown[][];
  row_count?: number;
  truncated?: boolean;
  column_types?: string[];
  limit?: number;
  offset?: number;
}

/** Named values bound to $name placeholders via DuckDB prepared statements. */
export interface SavedQuery { name: string; sql: string; saved_at: string }

export interface QueryStore {
  history: { sql: string; ts: string; status: "ok" | "failed" | "stopped" | "kept"; params?: QueryParams; duration_ms?: number; rows?: number; error?: string }[];
  saved: SavedQuery[];
  days: number;
}

export type QueryParams = Record<string, string | number | boolean | null>;

/** One figure of a file in `metrics/`. */
export interface MetricFigure {
  name: string;
  label: string;
  description: string;
  model: string;
  unit: string;
  dimensions: string[];
  time_dimension: string | null;
  source_path: string | null;
}

/** `relations.yml`: what lets a press in one chart reach a chart on another table. */
export interface RelationFile {
  relations: { many: string; one: string; active: boolean }[];
  /** Columns that are another table's column, also when they are called something else. */
  columns: Record<string, string>;
  problems: string[];
  file: string;
  stamp: string;
}

export interface FoundRelation {
  many: string;
  one: string;
  why: "join" | "made" | "name";
  rows: number;
  filled: number;
  values: number;
  missing: number;
  columns: Record<string, string>;
}
