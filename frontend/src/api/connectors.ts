import { request } from "./request";

export const connectors = {
  // Connector health
  getConnectorHealth: () => request("/connectors/health"),

  // Import
  previewFile: (file_path: string, target_schema: string, target_table: string, sheet?: string) =>
    request("/import/preview-file", {
      method: "POST",
      body: JSON.stringify({ file_path, target_schema, target_table, sheet }),
    }),
  importFile: (file_path: string, target_schema: string, target_table: string, sheet?: string) =>
    request("/import/file", {
      method: "POST",
      body: JSON.stringify({ file_path, target_schema, target_table, sheet }),
    }),
  testConnection: (connection_type: string, params: Record<string, unknown>) =>
    request("/import/test-connection", {
      method: "POST",
      body: JSON.stringify({ connection_type, params }),
    }),
  importFromConnection: (connection_type: string, params: Record<string, unknown>, source_table: string, target_schema: string, target_table: string) =>
    request("/import/from-connection", {
      method: "POST",
      body: JSON.stringify({ connection_type, params, source_table, target_schema, target_table }),
    }),

  // Connectors
  listAvailableConnectors: () => request("/connectors/available"),
  listConfiguredConnectors: () => request("/connectors"),
  testConnector: (connector_type: string, config: Record<string, unknown>) =>
    request("/connectors/test", {
      method: "POST",
      body: JSON.stringify({ connector_type, config }),
    }),
  discoverConnector: (connector_type: string, config: Record<string, unknown>) =>
    request("/connectors/discover", {
      method: "POST",
      body: JSON.stringify({ connector_type, config }),
    }),
  /** The columns with their types and the first rows, before the connection is made. */
  previewConnector: (connector_type: string, config: Record<string, unknown>, table: string): Promise<{ columns: { name: string; type: string }[]; rows: unknown[][] }> =>
    request("/connectors/preview", { method: "POST", body: JSON.stringify({ connector_type, config, table }) }),
  setupConnector: (connector_type: string, connection_name: string, config: Record<string, unknown>, tables: string[], target_schema: string, schedule?: string, replace = false) =>
    request("/connectors/setup", {
      method: "POST",
      body: JSON.stringify({ connector_type, connection_name, config, tables, target_schema, schedule, replace }),
    }),
  /** Only what changes. An answer with `status` "edited" saved nothing: the script has edits, and `change` holds them. */
  editConnector: (connection_name: string, body: { config?: Record<string, unknown>; schedule?: string; overwrite?: boolean }) =>
    request(`/connectors/${connection_name}`, { method: "PUT", body: JSON.stringify(body) }),
  /** What would change in the script if it were written again. */
  previewConnectorScript: (connection_name: string) =>
    request(`/connectors/regenerate/${connection_name}?dry_run=true`, { method: "POST", body: "{}" }),
  regenerateConnector: (connection_name: string, config?: Record<string, unknown>) =>
    request(`/connectors/regenerate/${connection_name}`, {
      method: "POST",
      body: JSON.stringify(config || {}),
    }),
  syncConnector: (connection_name: string) =>
    request(`/connectors/sync/${connection_name}`, { method: "POST" }),
  removeConnector: (connection_name: string) =>
    request(`/connectors/${connection_name}`, { method: "DELETE" }),

  // CDC
  getCDCStatus: () => request("/cdc"),
  resetCDCWatermark: (name: string) =>
    request(`/cdc/${encodeURIComponent(name)}/reset`, { method: "POST" }),
};
