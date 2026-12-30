import { request } from "./request";
import type { SecretEntry, UserEntry } from "./types/people";

export const people = {
  // Users
  listUsers: () => request<UserEntry[]>("/users"),
  /** Without a password one is made, and is in the answer. */
  createUser: (user: { username: string; password?: string; role: string; display_name?: string; no_python?: boolean; simple_only?: boolean }) =>
    request<{ username: string; role: string; display_name: string; password?: string }>("/users", { method: "POST", body: JSON.stringify(user) }),
  getAccessLog: (limit: number) =>
    request<{ id: number; user: string; action: string; resource: string; detail: string | null; timestamp: string }[]>(`/audit?access=true&limit=${limit}`),
  updateUser: (username: string, data: Partial<{ role: string; password: string; display_name: string; no_python: boolean }>) =>
    request(`/users/${username}`, { method: "PUT", body: JSON.stringify(data) }),
  deleteUser: (username: string) => request(`/users/${username}`, { method: "DELETE" }),

  // The tokens you make for programs
  listTokens: () => request<{ id: string; name: string; created_at: string; expires_at: string }[]>("/auth/tokens"),
  changePassword: (password: string, next: string) =>
    request<{ status: string }>("/auth/password", { method: "PUT", body: JSON.stringify({ password, new: next }) }),
  createToken: (name: string, days: number, password: string) =>
    request<{ id: string; name: string; token: string }>("/auth/tokens", { method: "POST", body: JSON.stringify({ name, days, password }) }),
  withdrawToken: (id: string) => request(`/auth/tokens/${id}`, { method: "DELETE" }),

  // Secrets
  listSecrets: () => request<SecretEntry[]>("/secrets"),
  setSecret: (key: string, value: string) =>
    request("/secrets", { method: "POST", body: JSON.stringify({ key, value }) }),
  deleteSecret: (key: string) => request(`/secrets/${key}`, { method: "DELETE" }),
};
