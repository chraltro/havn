import { request } from "./request";

export const governance = {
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
