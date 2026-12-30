/* What both views need to send someone into Power BI, Tableau or Excel. */
import { request, signedFetch } from "../api";
import { saveFile } from "../csv";

export interface BiPostgres {
  enabled: boolean;
  host?: string;
  port?: number;
  database?: string;
  /** A connection from another machine is encrypted. */
  encrypted?: boolean;
  tls?: "required" | "proxy" | "off";
  /** Only the machine havn runs on may connect. */
  local_only?: boolean;
}

export interface BiConnection {
  username: string;
  postgres: BiPostgres;
  odata: { url: string };
}

export interface BiTable {
  schema: string;
  name: string;
  /** What the model says it holds; empty where nobody wrote that down. */
  description: string;
  /** What the saved answers that show it are called, in each language. */
  answers?: Partial<Record<"nb" | "en", string>>[];
}

/** What stands between a person and the PostgreSQL endpoint: nothing, or one thing to say. */
export type BiState = "ready" | "off" | "local" | "open";

export function biState({ postgres }: BiConnection): BiState {
  if (!postgres.enabled) return "off";
  if (postgres.local_only) return "local";
  return postgres.encrypted ? "ready" : "open";
}

/** The switch in Settings, for administrators. */
export interface BiEndpoint {
  on: boolean;
  port: number;
  cert: string;
  key: string;
  /** Why the switch cannot be used here, where it cannot. */
  fixed_by: string | null;
  postgres: BiPostgres;
}

export const biEndpoint = () => request<BiEndpoint>("/bi/endpoint");
export const switchBiEndpoint = (body: { on: boolean; port?: number; cert?: string; key?: string }) =>
  request<BiEndpoint>("/bi/endpoint", { method: "PUT", body: JSON.stringify(body) });

/** Someone the server refuses is told so in its own words. */
export const biConnection = () => request<BiConnection>("/bi/connection", { accept: [403] });

const LAYERS = ["gold", "silver", "bronze", "landing"];
const layer = (schema: string) => {
  const at = LAYERS.indexOf(schema.toLowerCase());
  return at < 0 ? LAYERS.length : at;
};
const own = (schema: string) => !/^(_havn|information_schema$)/i.test(schema) && !schema.includes(".");

/**
 * The tables of `tables` a BI tool can open: havn's own bookkeeping and the
 * database's catalog are left out. Finished models first, raw tables last, each layer by name.
 */
export function openable<T extends { schema: string; name: string }>(tables: T[]): T[] {
  return tables
    .filter((t) => own(t.schema))
    .sort((a, b) => layer(a.schema) - layer(b.schema) || a.schema.localeCompare(b.schema) || a.name.localeCompare(b.name));
}

/** The tables a BI tool can open, with each model's description where it has one, and how many hold numbers about people and are left out. */
export async function biTables(): Promise<{ tables: BiTable[]; kept: number }> {
  const { tables, kept } = await request<{ tables: BiTable[]; kept?: number }>("/bi/tables");
  return { tables: openable(tables), kept: kept ?? 0 };
}

export const powerBiPath = (mode: "DirectQuery" | "Import" = "DirectQuery") => `/bi/powerbi.pbids?mode=${mode}`;
export const tableauPath = (schema: string, table: string) => `/bi/tableau.tds?${new URLSearchParams({ schema, table })}`;

/** Fetch a file as the signed-in user and hand it to the browser under the name the server gave it. */
export async function downloadBiFile(path: string, fallbackName: string): Promise<void> {
  const res = await signedFetch(path);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail || detail;
    } catch {
      /* not JSON */
    }
    throw new Error(detail);
  }
  const named = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "");
  const file = await res.blob();
  saveFile(named?.[1] ?? fallbackName, file, file.type);
}
