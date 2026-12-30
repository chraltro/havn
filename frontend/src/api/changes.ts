import { request, signedFetch } from "./request";
import type { PRComment, PrStateStatus, PullRequest } from "./types/pullRequests";

export const changes = {
  // Diff
  runDiff: (targets: string[] | null = null, target_schema: string | null = null, full: boolean = false, mode: string = "changed") =>
    request("/diff", {
      method: "POST",
      body: JSON.stringify({ targets, target_schema, full, mode }),
    }),

  // Git operations
  initGit: (initial_branch: string = "main") =>
    request<{ success: boolean; output?: string }>("/git/init", {
      method: "POST",
      body: JSON.stringify({ initial_branch }),
    }),
  getGitStatus: () => request("/git/status"),
  getGitLog: (limit: number = 20) => request(`/git/log?limit=${limit}`),
  getGitDiff: (file?: string, staged?: boolean) => {
    const params = new URLSearchParams();
    if (file) params.set("file", file);
    if (staged) params.set("staged", "true");
    const qs = params.toString();
    return request(`/git/diff${qs ? "?" + qs : ""}`);
  },
  getGitCommit: (hash: string) => request(`/git/commits/${encodeURIComponent(hash)}`),
  gitUndo: (commit: string) =>
    request<{ hash: string; message: string; files: string[] }>("/git/undo", { method: "POST", body: JSON.stringify({ commit }) }),
  getGitBranches: () => request("/git/branches"),
  getGitStash: () => request("/git/stash"),
  getGitRemote: () => request("/git/remote"),
  gitStage: (files: string[]) =>
    request("/git/stage", { method: "POST", body: JSON.stringify({ files }) }),
  gitUnstage: (files: string[]) =>
    request("/git/unstage", { method: "POST", body: JSON.stringify({ files }) }),
  gitCommit: (message: string) =>
    request("/git/commit", { method: "POST", body: JSON.stringify({ message }) }),
  gitPull: (remote?: string, branch?: string) =>
    request("/git/pull", { method: "POST", body: JSON.stringify({ remote: remote || "origin", branch }) }),
  gitPush: (remote?: string, branch?: string) =>
    request("/git/push", { method: "POST", body: JSON.stringify({ remote: remote || "origin", branch }) }),
  gitCreateBranch: (name: string, checkout: boolean = true) =>
    request("/git/branch", { method: "POST", body: JSON.stringify({ name, checkout }) }),
  gitCheckout: (branch: string) =>
    request("/git/checkout", { method: "POST", body: JSON.stringify({ branch }) }),
  gitDeleteBranch: (name: string) =>
    request(`/git/branch?name=${encodeURIComponent(name)}`, { method: "DELETE" }),
  gitStashSave: (message?: string) =>
    request("/git/stash", { method: "POST", body: JSON.stringify({ message }) }),
  gitStashPop: () =>
    request("/git/stash/pop", { method: "POST", body: JSON.stringify({}) }),
  gitDiscard: (files: string[]) =>
    request("/git/discard", { method: "POST", body: JSON.stringify({ files }) }),

  // Environment
  getEnvironment: () => request("/environment"),
  switchEnvironment: (envName: string) =>
    request(`/environment/${envName}`, { method: "PUT" }),

  // Branch warehouses (a warehouse per git branch)
  getBranch: () => request("/branch"),
  getBranchNumbers: () => request("/branch/numbers"),
  setBranchWarehouses: (enabled: boolean) =>
    request("/branch/own-warehouse", { method: "PUT", body: JSON.stringify({ enabled }) }),
  getBranchStatus: () => request("/branch/status"),
  buildBranch: (opts: { force?: boolean; prune?: boolean; plan?: boolean } = {}) =>
    request("/branch/build", { method: "POST", body: JSON.stringify(opts) }),
  diffBranch: (opts: { models?: string[]; full?: boolean } = {}) =>
    request("/branch/diff", { method: "POST", body: JSON.stringify(opts) }),

  // Pull requests
  listPrs: (status?: string) =>
    request<PullRequest[]>(`/prs${status ? `?status=${encodeURIComponent(status)}` : ""}`),
  createPr: (data: {
    title: string;
    description?: string;
    base_ref: string;
    head_ref: string;
    author?: string;
    require_approval?: boolean;
  }) => request<PullRequest>("/prs", { method: "POST", body: JSON.stringify(data) }),
  updatePr: (
    id: string,
    data: { title?: string; description?: string; require_approval?: boolean },
  ) =>
    request<PullRequest>(`/prs/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(data),
    }),
  closePr: (id: string, user: string = "local") =>
    request<PullRequest>(`/prs/${encodeURIComponent(id)}/close`, {
      method: "POST",
      body: JSON.stringify({ user }),
    }),
  addPrComment: (
    id: string,
    data: {
      body: string;
      author?: string;
      comment_type?: string;
      file?: string;
      line?: number;
    },
  ) =>
    request<PRComment>(`/prs/${encodeURIComponent(id)}/comments`, {
      method: "POST",
      body: JSON.stringify(data),
    }),
  approvePr: (id: string, reviewer: string = "local") =>
    request<PullRequest>(`/prs/${encodeURIComponent(id)}/approve`, {
      method: "POST",
      body: JSON.stringify({ reviewer }),
    }),
  requestPrChanges: (id: string, reviewer: string = "local", reason: string = "") =>
    request<PullRequest>(`/prs/${encodeURIComponent(id)}/request-changes`, {
      method: "POST",
      body: JSON.stringify({ reviewer, reason }),
    }),
  buildPr: (id: string) =>
    request<{ status: string; pr_id: string }>(`/prs/${encodeURIComponent(id)}/build`, {
      method: "POST",
    }),
  mergePr: (id: string, user: string = "local") =>
    request<{ success: boolean; merge_commit?: string; base_ref?: string; head_ref?: string }>(
      `/prs/${encodeURIComponent(id)}/merge`,
      { method: "POST", body: JSON.stringify({ user }) },
    ),
  undoMerge: (id: string, user: string = "local") =>
    request<{ commit: string; base_ref: string }>(`/prs/${encodeURIComponent(id)}/undo`, { method: "POST", body: JSON.stringify({ user }) }),
  keepAiReview: (id: string, text: string, author: string) =>
    request<PRComment[]>(`/prs/${encodeURIComponent(id)}/ai-review`, { method: "POST", body: JSON.stringify({ text, author }) }),
  getPrReviewPrompt: async (id: string): Promise<string> => {
    // Plain-text endpoint — bypass the JSON wrapper
    const res = await signedFetch(`/prs/${encodeURIComponent(id)}/review-prompt`);
    if (!res.ok) throw new Error(`Failed to load review prompt: ${res.status}`);
    return await res.text();
  },
  getPrDiff: (id: string) =>
    request<{ files: string[]; changes: any[]; base_ref: string; head_ref: string }>(
      `/prs/${encodeURIComponent(id)}/diff`,
    ),

  // Ship page: the change, its impact graph, build, and merge gate in one call.
  getPrReview: (id: string) => request<any>(`/prs/${encodeURIComponent(id)}/review`),
  getPrStateStatus: () => request<PrStateStatus>("/prs/state-status"),

  // Deploy a git ref to an environment (with rollback on failure)
  getDeployTargets: () => request<any>("/deploy/targets"),
  getDeployPlan: (env: string, ref: string) =>
    request<any>(`/deploy/plan?env=${encodeURIComponent(env)}&ref=${encodeURIComponent(ref)}`),
  startDeploy: (data: { env: string; ref: string; pr_id?: string }) =>
    request<any>("/deploys", { method: "POST", body: JSON.stringify(data) }),
  getDeploy: (id: string) => request<any>(`/deploys/${encodeURIComponent(id)}`),

  // Put an interrupted deploy's target back from its pre-deploy snapshot
  restoreDeploy: (id: string) =>
    request<any>(`/deploys/${encodeURIComponent(id)}/restore`, { method: "POST" }),
  listDeploys: (prId?: string) =>
    request<any[]>(`/deploys${prId ? `?pr_id=${encodeURIComponent(prId)}` : ""}`),
};
