import { request } from "./request";

export const governance = {
  // Governance: row policies, user attributes, preview as user
  getGovernance: () => request<any>("/governance"),
  listRowPolicies: () => request<any[]>("/governance/row-policies"),
  createRowPolicy: (policy: unknown) =>
    request("/governance/row-policies", { method: "POST", body: JSON.stringify(policy) }),
  updateRowPolicy: (id: string, updates: unknown) =>
    request(`/governance/row-policies/${encodeURIComponent(id)}`, { method: "PUT", body: JSON.stringify(updates) }),
  deleteRowPolicy: (id: string) =>
    request(`/governance/row-policies/${encodeURIComponent(id)}`, { method: "DELETE" }),
  setUserAttributes: (username: string, attributes: Record<string, unknown>) =>
    request<any>(`/users/${encodeURIComponent(username)}/attributes`, { method: "PUT", body: JSON.stringify({ attributes }) }),
  previewAsUser: (username: string, sql: string, limit = 200) =>
    request<any>("/governance/preview", { method: "POST", body: JSON.stringify({ username, sql, limit }) }),

  // Masking
  getMaskingMethods: () => request<any>("/masking/methods"),
  listMaskingPolicies: () => request("/masking/policies"),
  createMaskingPolicy: (policy: unknown) =>
    request("/masking/policies", { method: "POST", body: JSON.stringify(policy) }),
  updateMaskingPolicy: (id: number, updates: unknown) =>
    request(`/masking/policies/${id}`, { method: "PUT", body: JSON.stringify(updates) }),
  deleteMaskingPolicy: (id: number) =>
    request(`/masking/policies/${id}`, { method: "DELETE" }),
};
