import { request } from "./request";
import type { SecretEntry } from "./types/people";

export const people = {
  // Secrets
  listSecrets: () => request<SecretEntry[]>("/secrets"),
  setSecret: (key: string, value: string) =>
    request("/secrets", { method: "POST", body: JSON.stringify({ key, value }) }),
  deleteSecret: (key: string) => request(`/secrets/${key}`, { method: "DELETE" }),
};
