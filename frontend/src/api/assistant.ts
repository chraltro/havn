import { request } from "./request";

export const assistant = {
  // Coding agents
  listAgents: () => request<any[]>("/agents"),
  /** The models an agent says it has. An empty id is its own choice. */
  listAgentModels: () => request<Record<string, { id: string; name: string; older: boolean }[]>>("/agents/models"),

  // Ask the warehouse (semantic-layer questions)
  getAskStatus: () => request<Record<string, unknown>>("/ask/status"),
  ask: (
    question: string,
    history: { question: string; spec: Record<string, unknown> | null }[] = [],
    options: { exploratory?: boolean; summarize?: boolean; conversation?: string } = {},
  ) =>
    request<Record<string, any>>("/ask", {
      method: "POST",
      body: JSON.stringify({ question, history, ...options }),
    }),
  /** What this person asked in the last days: how each was answered, and not the numbers. */
  getAskConversations: () =>
    request<{ conversations: { id: string; at: string; turns: { question: string; answer: Record<string, any> }[] }[]; days: number }>("/ask/conversations"),
  clearAskConversations: () => request("/ask/conversations", { method: "DELETE" }),
  acceptSuggestedMetric: (definition: Record<string, unknown>, path: string | null = null) =>
    request<{ path: string }>("/ask/accept-metric", {
      method: "POST",
      body: JSON.stringify({ definition, path }),
    }),
  getChangeSet: (id: string) => request<Record<string, any>>(`/changesets/${encodeURIComponent(id)}`),
  verifyChangeSet: (id: string) =>
    request<Record<string, any>>(`/changesets/${encodeURIComponent(id)}/verify`, { method: "POST" }),
  applyChangeSet: (id: string, force: boolean = false) =>
    request<Record<string, any>>(`/changesets/${encodeURIComponent(id)}/apply`, {
      method: "POST",
      body: JSON.stringify({ force }),
    }),
  discardChangeSet: (id: string) =>
    request<Record<string, any>>(`/changesets/${encodeURIComponent(id)}/discard`, { method: "POST" }),
};
