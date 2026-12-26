/* What both views need to send someone into Power BI, Tableau or Excel. */
import { api, request } from "./api";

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
}

/** What stands between a person and the PostgreSQL endpoint: nothing, or one thing to say. */
export type BiState = "ready" | "off" | "local" | "open";

export function biState({ postgres }: BiConnection): BiState {
  if (!postgres.enabled) return "off";
  if (postgres.local_only) return "local";
  return postgres.encrypted ? "ready" : "open";
}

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

/** The tables a BI tool can open, with each model's description where it has one. */
export async function biTables(): Promise<BiTable[]> {
  return openable((await request<{ tables: BiTable[] }>("/bi/tables")).tables);
}

export const powerBiPath = (mode: "DirectQuery" | "Import" = "DirectQuery") => `/bi/powerbi.pbids?mode=${mode}`;
export const tableauPath = (schema: string, table: string) => `/bi/tableau.tds?${new URLSearchParams({ schema, table })}`;

/** Fetch a file as the signed-in user and hand it to the browser under the name the server gave it. */
export async function downloadBiFile(path: string, fallbackName: string): Promise<void> {
  const token = api.getToken();
  const res = await fetch(`/api${path}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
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
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = named?.[1] ?? fallbackName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/**
 * Copy `text`. Without a secure page there is no clipboard: `from` is then
 * selected, so the reader's own keys copy it. Resolves to whether it was copied.
 */
export async function copyText(text: string, from?: HTMLElement | null): Promise<boolean> {
  if (from instanceof HTMLInputElement) from.select();
  else if (from) window.getSelection?.()?.selectAllChildren(from);
  if (!navigator.clipboard) return false;
  return navigator.clipboard.writeText(text).then(
    () => true,
    () => false,
  );
}
