import { many } from "../plural";
import { useState, useEffect, useCallback, useRef } from "react";
import Waiting from "../Waiting";
import { api } from "../api";
import { GIT_CHECKOUT_EVENT } from "../EnvironmentSwitcher";
import { useAuth, useCan } from "../AuthContext";
import { timeAgo } from "../timeAgo";
import NumbersFrom from "../NumbersFrom";
import DeployCard from "../DeployCard";
import BranchDataChanges, { SampleRows } from "../BranchDataChanges";
import NewPullRequest from "./NewPullRequest";
import { keyProblem, sayChanged } from "../changedRows";
import ChangeFiles, { Comment, CommentForm } from "../ChangeFiles";
import { btn } from "../buttonStyle";
import { UseList, useUsedBy } from "../UsedBy";

/*
 * Ship: should this change go in? A pull request is a git branch with a
 * build, data diff and reviews. The page shows what the change touches, how
 * the data moves, and a merge gate that mirrors exactly what merge enforces.
 */

const POLL_MS = 2000;

/** `selected` value for the checked-out branch's data changes (not a PR id). */
export const BRANCH_VIEW = "__branch__";

/** Column for each node: upstream 0, changed from 1, downstream after its parents. */
export function layoutColumns(nodes, edges) {
  const role = Object.fromEntries(nodes.map((n) => [n.name, n.role]));
  const depth = Object.fromEntries(nodes.map((n) => [n.name, n.role === "upstream" ? 0 : 1]));
  // Longest-path relaxation; the graph is a DAG, so |nodes| passes suffice.
  for (let pass = 0; pass < nodes.length; pass++) {
    let moved = false;
    for (const [from, to] of edges) {
      if (role[to] === "upstream" || !(from in depth) || !(to in depth)) continue;
      if (depth[to] < depth[from] + 1) { depth[to] = depth[from] + 1; moved = true; }
    }
    if (!moved) break;
  }
  const cols = [];
  for (const n of nodes) (cols[depth[n.name]] ||= []).push(n);
  return cols.filter(Boolean);
}

export default function ShipPanel({ running, showConfirm, addOutput, onOpenFile, onNavigate, onMerged }) {
  const auth = useAuth();
  const user = auth?.currentUser?.username || "local";
  const can = useCan();
  const [prs, setPrs] = useState(null);
  const [listError, setListError] = useState(null);
  const [creating, setCreating] = useState(false);
  const [selected, setSelected] = useState(null);
  const [review, setReview] = useState(null);
  const [reviewError, setReviewError] = useState(null);
  const [busy, setBusy] = useState(null); // "build" | "approve" | "changes" | "merge"
  // The change that action belongs to. One page-wide flag made a build on
  // change A show "Building..." on every other change and disable all of
  // their actions; the flag now only applies to the change it was started on.
  const [busyPr, setBusyPr] = useState(null);
  const [merged, setMerged] = useState(null);
  const [reasonOpen, setReasonOpen] = useState(false);
  const [reason, setReason] = useState("");
  const selectedRef = useRef(selected);
  selectedRef.current = selected;

  const loadList = useCallback(async () => {
    try {
      const list = await api.listPrs();
      setPrs(list);
      setListError(null);
      setSelected((cur) => cur || list.find((p) => p.status === "open")?.id || null);
    } catch (e) {
      setListError(e.message);
    }
  }, []);

  const loadReview = useCallback(async (id) => {
    if (!id || id === BRANCH_VIEW) return;
    try {
      const r = await api.getPrReview(id);
      if (selectedRef.current !== id) return;
      setReview(r);
      setReviewError(null);
    } catch (e) {
      if (selectedRef.current !== id) return;
      setReview(null);
      setReviewError(e.message);
    }
  }, []);

  useEffect(() => { loadList(); }, [loadList]);

  // navigateToTab("Ship:pr-1234") opens that change, and a review kept from the agent shows at once.
  useEffect(() => {
    const open = (e) => { if (e.detail?.tab === "Ship" && e.detail.subTab) setSelected(e.detail.subTab); };
    const again = (e) => { if (e.detail?.prId === selectedRef.current) loadReview(selectedRef.current); };
    window.addEventListener("havn-subtab", open);
    window.addEventListener("havn-change-updated", again);
    return () => { window.removeEventListener("havn-subtab", open); window.removeEventListener("havn-change-updated", again); };
  }, [loadReview]);

  // With branch warehouses on, the checked-out branch has data of its own,
  // and its diff against the base is a view here before any PR exists.
  const [branch, setBranch] = useState(null);
  const loadBranch = useCallback(() => {
    Promise.resolve(api.getBranch?.()).then((b) => setBranch(b || null)).catch(() => setBranch(null));
  }, []);
  useEffect(() => { loadBranch(); }, [loadBranch]);
  const branchView = !!branch?.enabled && !!branch?.active;

  // Changes and deploys are git branches and commits. Without a repository
  // the deploy box could only show the server's 400, so offer git init instead.
  const [isRepo, setIsRepo] = useState(null);
  const [gitInitError, setGitInitError] = useState(null);
  const loadGit = useCallback(() => {
    api.getGitStatus().then((g) => setIsRepo(!!g?.is_git_repo)).catch(() => setIsRepo(true));
  }, []);
  useEffect(() => { loadGit(); }, [loadGit]);
  async function initGit() {
    setGitInitError(null);
    try {
      await api.initGit("main");
      window.dispatchEvent(new Event(GIT_CHECKOUT_EVENT));
      loadGit();
      loadList();
    } catch (e) {
      setGitInitError(e.message || "Could not initialize git");
    }
  }
  useEffect(() => {
    setReview(null);
    setCreating(false);
    setReviewError(null);
    setMerged(null);
    setReasonOpen(false);
    loadReview(selected);
  }, [selected, loadReview]);

  const busyHere = busyPr === selected ? busy : null;

  // Poll while a build is running.
  const buildRunning = review?.build?.status === "running" || busyHere === "build";
  useEffect(() => {
    if (!buildRunning || !selected) return;
    const t = setInterval(() => loadReview(selected), POLL_MS);
    return () => clearInterval(t);
  }, [buildRunning, selected, loadReview]);
  // The build starts on a background thread, so the first poll can still
  // return the previous record; stay busy until a different one has finished.
  const buildBeforeRef = useRef(null);
  useEffect(() => {
    const b = review?.build;
    if (busyHere === "build" && b && b.status !== "running" && b.started_at !== buildBeforeRef.current) setBusy(null);
  }, [busyHere, review]);

  async function act(kind, fn, done) {
    setBusy(kind);
    setBusyPr(selected);
    try {
      await fn();
      if (done) done();
      await Promise.all([loadReview(selected), loadList()]);
    } catch (e) {
      addOutput?.("error", e.message);
      setReviewError(e.message);
      setBusy(null);
      return;
    }
    if (kind !== "build") setBusy(null);
  }

  async function waiveApproval() {
    const ok = await showConfirm(
      "Merge without review",
      "Turn off the approval requirement for this pull request? It can then merge without anyone else reviewing it. With sign-in on, only an admin can do this.",
      "Turn off approval",
      true,
    );
    if (!ok) return;
    await act("approve", () => api.updatePr(review.pr.id, { require_approval: false }));
  }

  async function merge() {
    if (!review) return;
    const title = "Merge pull request";
    const msg = review.build_current
      ? `Merge "${review.pr.title}" into ${review.pr.base_ref}?`
      : `The latest commit on ${review.pr.head_ref} has no passing build, so its checks have not run. Merge "${review.pr.title}" into ${review.pr.base_ref} anyway?`;
    const ok = await showConfirm(title, msg, review.build_current ? "Merge" : "Merge anyway", !review.build_current);
    if (!ok) return;
    setBusy("merge");
    setBusyPr(selected);
    try {
      const res = await api.mergePr(review.pr.id, user);
      setMerged(res);
      addOutput?.("info", `Merged ${review.pr.head_ref} into ${review.pr.base_ref} (${(res.merge_commit || "").slice(0, 7)})`);
      onMerged?.();
      window.dispatchEvent(new Event(GIT_CHECKOUT_EVENT));
      await Promise.all([loadReview(review.pr.id), loadList()]);
    } catch (e) {
      setReviewError(e.message);
    } finally {
      setBusy(null);
    }
  }

  async function undoMerge() {
    const { pr } = review;
    const ok = await showConfirm(
      "Undo merge",
      `Take "${pr.title}" out of ${pr.base_ref} again? A new commit takes its lines back, and what came after it stays. The tables change at the next build or deploy.`,
      "Undo merge", true,
    );
    if (!ok) return;
    await act("undo", async () => {
      const res = await api.undoMerge(pr.id, user);
      setMerged(null);
      addOutput?.("info", `Undid the merge of ${pr.head_ref} in ${res.base_ref} (${res.commit.slice(0, 7)})`);
      onMerged?.();
    });
  }

  async function closeChange() {
    const ok = await showConfirm("Close pull request", `Close "${review.pr.title}" without merging? It cannot be opened again.`, "Close", true);
    if (ok) await act("close", () => api.closePr(review.pr.id, user));
  }

  async function askAgent() {
    try {
      const prompt = await api.getPrReviewPrompt(review.pr.id);
      // The agent sidebar listens for this, and offers to keep the answer with the change.
      window.dispatchEvent(new CustomEvent("havn-agent-send", { detail: { prompt, source: "pr-review", prId: review.pr.id } }));
    } catch (e) {
      setReviewError(e.message || "Could not make the question for the agent");
    }
  }

  /** False when it was not saved, so that what was written stays in the field. */
  async function comment(data) {
    try {
      await api.addPrComment(review.pr.id, { ...data, author: user });
      setReviewError(null);
      await loadReview(review.pr.id);
      return true;
    } catch (e) {
      setReviewError(e.message);
      return false;
    }
  }

  const isAuthor = !!review && user.toLowerCase() === (review.pr.author || "").toLowerCase();
  const open = (prs || []).filter((p) => p.status === "open");
  const done = (prs || []).filter((p) => p.status !== "open").slice(0, 8);

  return (
    <div style={s.page}>
    <div style={s.from}><NumbersFrom showConfirm={showConfirm} onChanged={() => { loadBranch(); onMerged?.(); }} /></div>
    <div style={!selected || selected === BRANCH_VIEW ? { ...s.layout, gridTemplateColumns: "250px minmax(0, 1fr)" } : s.layout} className="havn-ship">
      <aside style={s.list} aria-label="Pull requests">
        <div style={s.listHead}>
          <h2 style={s.h2}>Pull requests</h2>
          {isRepo && <button style={s.link} aria-label="New pull request" onClick={() => setCreating(true)}>+ New</button>}
        </div>
        {branchView && (
          <>
            <button type="button" style={{ ...s.item, ...(selected === BRANCH_VIEW ? s.itemOn : null), marginTop: 8 }}
                    onClick={() => setSelected(BRANCH_VIEW)} aria-current={selected === BRANCH_VIEW ? "true" : undefined}
                    data-testid="branch-view-item">
              <span style={s.itemTitle}>Data changes on this branch</span>
              <span style={s.itemMeta}><span style={{ fontFamily: "var(--havn-font-mono)" }}>{branch.branch}</span> vs {branch.base?.label}</span>
            </button>
            <div style={{ borderBottom: "1px solid var(--havn-border)", margin: "8px 6px 10px" }} />
          </>
        )}
        {listError && <div style={s.err}>{listError}</div>}
        {prs && open.length === 0 && (
          <div style={s.dim}>No open pull requests.</div>
        )}
        {open.map((p) => <ListItem key={p.id} pr={p} selected={selected === p.id} onClick={() => setSelected(p.id)} />)}
        {done.length > 0 && <h2 style={{ ...s.h2, marginTop: 18 }}>Recent</h2>}
        {done.map((p) => <ListItem key={p.id} pr={p} selected={selected === p.id} onClick={() => setSelected(p.id)} />)}
      </aside>

      <section style={s.center} aria-label="Pull request">
        {creating && (
          <NewPullRequest onCancel={() => setCreating(false)}
                          onCreated={(made) => { setCreating(false); loadList(); if (made?.id) setSelected(made.id); }} />
        )}
        {!selected && !creating && prs && (
          <div style={s.emptyHero}>
            <h1 style={{ ...s.h1, marginBottom: 10 }}>Ship a change</h1>
            <p style={{ ...s.dim, marginBottom: 14 }}>
              A pull request is a branch you want to merge. havn builds it in isolation, shows how the
              data moves, and checks it can merge cleanly before anything reaches {`main`}.
            </p>
            {isRepo === false ? (
              <>
                <p style={{ ...s.dim, marginBottom: 14 }}>This project is not a git repository yet, so there are no branches to ship or deploy, and nobody can see who changed what. One press starts both. Passwords, warehouses and the data folder are left out.</p>
                <button style={s.btnPrimary} onClick={initGit}>Initialize git</button>
                {gitInitError && <div style={{ ...s.err, marginTop: 12 }}>{gitInitError}</div>}
              </>
            ) : isRepo && (
              <>
                <button style={s.btnPrimary} onClick={() => setCreating(true)}>New pull request</button>
                <p style={{ ...s.dim, marginTop: 28 }}>Or deploy what is already on the base branch:</p>
                <DeployCard showConfirm={showConfirm} onDeployed={onMerged} />
              </>
            )}
          </div>
        )}
        {reviewError && <div style={{ ...s.err, marginBottom: 12 }}>{reviewError}</div>}
        {selected === BRANCH_VIEW && <BranchDataChanges addOutput={addOutput} />}
        {selected && selected !== BRANCH_VIEW && !review && !reviewError && <div style={s.dim}><Waiting label="Loading the pull request" /></div>}
        {review && (
          <ChangeDetail review={review} busy={busyHere} buildRunning={buildRunning} onOpenFile={onOpenFile}
                        canWrite={can("write")} onComment={comment}
                        onBuild={() => {
                          buildBeforeRef.current = review.build?.started_at ?? null;
                          act("build", () => api.buildPr(review.pr.id));
                        }} />
        )}
      </section>

      {review && (
        <aside style={s.gate} aria-label="Merge gate">
          <h2 style={s.h2}>{review.pr.status === "open" ? "Ready to ship?" : "Shipped?"}</h2>
          {review.pr.status === "open" && review.gate.map((g) => <GateRow key={g.key} g={g} />)}
          {review.pr.status === "closed" && (
            <div style={s.dim}>Closed{review.pr.closed_by ? ` by ${review.pr.closed_by}` : ""}{review.pr.closed_at ? ` ${timeAgo(review.pr.closed_at)}` : ""} without merging.</div>
          )}

          {review.pr.status === "open" && isAuthor && review.pr.require_approval && (
            <div style={s.authorNote}>
              You opened this pull request, so someone else has to approve it.
              {" "}
              <button style={s.link} disabled={!!busyHere} onClick={waiveApproval}>Merge without review</button>
            </div>
          )}
          {review.pr.status === "open" && (
            <div style={s.reviewActs}>
              <button style={s.btn} disabled={!!busyHere || isAuthor}
                      title={isAuthor ? "You can't approve your own pull request" : undefined}
                      onClick={() => act("approve", () => api.approvePr(review.pr.id, user))}>
                Approve
              </button>
              <button style={s.btn} disabled={!!busyHere} onClick={() => setReasonOpen((v) => !v)} aria-expanded={reasonOpen}>
                Request changes
              </button>
              <button style={s.btn} onClick={askAgent} title="Ask the agent to read the change. You choose whether to keep its answer here">AI review</button>
            </div>
          )}
          {reasonOpen && (
            <div style={{ marginTop: 8 }}>
              <textarea
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="What needs to change? (optional)"
                aria-label="What needs to change"
                style={s.textarea}
              />
              <button style={{ ...s.btn, marginTop: 6 }} disabled={!!busyHere}
                      onClick={() => act("changes", () => api.requestPrChanges(review.pr.id, user, reason.trim()),
                                         () => { setReason(""); setReasonOpen(false); })}>
                Send
              </button>
            </div>
          )}

          {review.pr.status === "open" && (
            <>
              <button
                style={review.ready ? s.merge : s.mergeOff}
                disabled={!review.ready || !!busyHere || running}
                onClick={merge}
              >
                {busyHere === "merge" ? "Merging…" : `Merge into ${review.pr.base_ref}`}
              </button>
              <div style={s.why}>
                {!review.ready
                  ? `Waiting on: ${review.gate.filter((g) => g.required && g.state !== "pass").map((g) => g.label.toLowerCase()).join(", ")}`
                  : !review.build_current ? "Ready, but the latest commit has no passing build" : "Ready to merge"}
              </div>
              <div style={s.plan}>
                <b style={{ fontWeight: 500, color: "var(--havn-text)" }}>On merge</b>
                <ol style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                  {review.plan.map((step) => <li key={step}>{step}</li>)}
                </ol>
                <div style={{ marginTop: 6 }}>{review.after_merge}</div>
              </div>
              <button style={{ ...s.link, marginTop: 14, color: "var(--havn-red)" }} disabled={!!busyHere} onClick={closeChange}>Close without merging</button>
            </>
          )}
          {(merged || review.pr.status === "merged") && (
            <div style={{ ...s.mergedBox, marginTop: 0 }} role="status">
              <div><span style={s.ok}>{"✓"}</span> Merged{review.pr.merged_by ? ` by ${review.pr.merged_by}` : ""}{review.pr.merged_at ? ` ${timeAgo(review.pr.merged_at)}` : ""}{review.pr.merge_commit ? <> as <span style={s.mono}>{review.pr.merge_commit.slice(0, 7)}</span></> : null}.</div>
              {review.pr.undo_commit ? (
                <div style={{ marginTop: 6 }}>
                  <span style={s.warn}>{"\u21A9"}</span> Undone by {review.pr.undone_by} {timeAgo(review.pr.undone_at)} as <span style={s.mono}>{review.pr.undo_commit.slice(0, 7)}</span>. To bring the change back, undo that commit under Git, History.
                </div>
              ) : (
                <>
                  <div style={{ marginTop: 4 }}>{review.after_merge}</div>
                  {review.pr.merge_commit && can("execute") && <button style={{ ...s.btn, marginTop: 10 }} disabled={!!busyHere || running} onClick={undoMerge}>{busyHere === "undo" ? "Undoing" : "Undo merge"}</button>}
                </>
              )}
            </div>
          )}
          {(merged || review.pr.status === "merged") && (
            <DeployCard key={review.pr.undo_commit || review.pr.merge_commit} refName={review.pr.base_ref} prId={review.pr.id} showConfirm={showConfirm} onDeployed={onMerged} />
          )}
        </aside>
      )}
    </div>
    </div>
  );
}

function ListItem({ pr, selected, onClick }) {
  const tone = pr.status === "merged" ? "var(--havn-purple)" : pr.status === "closed" ? "var(--havn-text-dim)" : "var(--havn-green)";
  return (
    <button type="button" style={{ ...s.item, ...(selected ? s.itemOn : null) }} onClick={onClick} aria-current={selected ? "true" : undefined}>
      <span style={s.itemTitle}>{pr.title}</span>
      <span style={s.itemMeta}>
        <span style={{ color: pr.undo_commit ? "var(--havn-text-dim)" : tone }}>{pr.undo_commit ? "undone" : pr.status}</span> · <span style={{ fontFamily: "var(--havn-font-mono)" }}>{pr.head_ref}</span>
        {(pr.current_approvers ?? pr.approvers)?.length ? ` · ${(pr.current_approvers ?? pr.approvers).length} ✓` : ""}
      </span>
    </button>
  );
}

function ChangeDetail({ review, busy, buildRunning, onOpenFile, onBuild, canWrite, onComment }) {
  const { pr, build, impact, files } = review;
  const general = (pr.comments || []).filter((c) => !c.file);
  const changedModels = impact.nodes.filter((n) => n.role === "changed").length;
  const downstream = impact.nodes.filter((n) => n.role === "impacted").length;
  return (
    <div>
      <div style={s.hero}>
        <div style={{ minWidth: 0 }}>
          <h1 style={s.h1}>{pr.title}</h1>
          <div style={s.refs}>
            <span style={s.ref}>{pr.head_ref}</span><span aria-hidden="true">→</span><span style={s.ref}>{pr.base_ref}</span>
            <span>· {changedModels} model{changedModels === 1 ? "" : "s"} changed, {downstream} downstream · {files.length} file{files.length === 1 ? "" : "s"}</span>
            <span>· opened by {pr.author} {timeAgo(pr.created_at)}</span>
          </div>
          {pr.description && <p style={s.desc}>{pr.description}</p>}
        </div>
        {pr.status === "open" && (
          <button style={s.btn} onClick={onBuild} disabled={buildRunning || !!busy}>
            {buildRunning ? "Building…" : build ? "Rebuild" : "Build"}
          </button>
        )}
      </div>

      {impact.nodes.length > 0 && <ImpactGraph impact={impact} onOpenFile={onOpenFile} />}

      <WhoSees impact={impact} onOpenFile={onOpenFile} />

      {build?.status === "success" && build.metric_diff?.length > 0 && (
        <>
          <h2 style={s.h2}>Metrics</h2>
          <div style={{ ...s.card, marginBottom: 20 }}>
            {build.metric_diff.map((m) => <MetricRow key={m.metric} m={m} />)}
          </div>
        </>
      )}

      <h2 style={s.h2}>Data changes</h2>
      <DataDiff build={build} buildRunning={buildRunning} onBuild={pr.status === "open" ? onBuild : null} />

      <ChangeFiles key={pr.id} pr={pr} headSha={review.head_sha} canWrite={canWrite && pr.status === "open"} onComment={onComment} />

      <h2 style={{ ...s.h2, marginTop: 24 }}>Comments{general.length ? ` (${general.length})` : ""}</h2>
      {general.length === 0 && <div style={s.dim}>No comments on the pull request as a whole.</div>}
      {general.map((c) => <Comment key={c.id} c={c} />)}
      {canWrite && pr.status === "open" && <CommentForm label="Comment on the pull request" onSend={(body) => onComment({ body })} />}
    </div>
  );
}

/** What people look at that changes with the models of the change. */
function WhoSees({ impact, onOpenFile }) {
  const used = useUsedBy(impact.nodes.filter((n) => n.role !== "upstream").map((n) => n.name));
  if (!used?.uses.length) return null;
  return (
    <>
      <h2 style={s.h2}>Used by</h2>
      <div style={{ ...s.card, marginBottom: 20, paddingTop: 12 }}><UseList uses={used.uses} onOpenFile={onOpenFile} /></div>
    </>
  );
}

const NODE_H = 28;
const ROW_GAP = 14;
const COL_GAP = 48;
const PAD = 12;
const CHAR_W = 7.2;

function ImpactGraph({ impact, onOpenFile }) {
  const cols = layoutColumns(impact.nodes, impact.edges);
  const colW = cols.map((c) => Math.max(...c.map((n) => n.name.length * CHAR_W + 24), 90));
  const xs = [];
  cols.forEach((_, i) => { xs[i] = i === 0 ? PAD : xs[i - 1] + colW[i - 1] + COL_GAP; });
  const tallest = Math.max(...cols.map((c) => c.length));
  const height = PAD * 2 + tallest * NODE_H + (tallest - 1) * ROW_GAP;
  const width = xs[xs.length - 1] + colW[colW.length - 1] + PAD;
  const pos = {};
  cols.forEach((c, i) => {
    const colH = c.length * NODE_H + (c.length - 1) * ROW_GAP;
    const y0 = (height - colH) / 2;
    c.forEach((n, j) => { pos[n.name] = { x: xs[i], y: y0 + j * (NODE_H + ROW_GAP), w: colW[i], node: n }; });
  });
  return (
    <div style={{ ...s.card, padding: 12, marginBottom: 20, overflowX: "auto" }}>
      {/* Scales down to fit the card; scrolls only once it would get too small to read. */}
      <svg viewBox={`0 0 ${width} ${height}`} role="img"
           aria-label={`Impact: ${impact.nodes.filter((n) => n.role === "changed").map((n) => n.name).join(", ")} changed; ${many(impact.nodes.filter((n) => n.role === "impacted").length, "downstream model")} to rebuild`}
           style={{ display: "block", width: "100%", minWidth: Math.min(width, 520), maxWidth: width, height: "auto" }}>
        {impact.edges.map(([a, b]) => {
          const p = pos[a], q = pos[b];
          if (!p || !q) return null;
          const x1 = p.x + p.w, y1 = p.y + NODE_H / 2, x2 = q.x, y2 = q.y + NODE_H / 2;
          const mid = (x1 + x2) / 2;
          const hot = q.node.role !== "upstream" && p.node.role !== "upstream";
          return <path key={`${a}>${b}`} d={`M${x1} ${y1} C${mid} ${y1} ${mid} ${y2} ${x2} ${y2}`}
                       fill="none" stroke={hot ? "var(--havn-accent)" : "var(--havn-border-light)"} strokeWidth="1.5" />;
        })}
        {Object.values(pos).map(({ x, y, w, node }) => {
          const changed = node.role === "changed";
          const impacted = node.role === "impacted";
          return (
            <g key={node.name} style={{ cursor: node.path ? "pointer" : "default" }}
               onClick={() => node.path && onOpenFile(node.path)}>
              <title>{`${node.name} · ${changed ? "changed in this branch" : impacted ? "rebuilt downstream" : "upstream (unchanged)"}`}</title>
              <rect x={x} y={y} width={w} height={NODE_H} rx="6"
                    fill="var(--havn-bg)"
                    stroke={changed ? "var(--havn-yellow)" : impacted ? "var(--havn-accent)" : "var(--havn-border-light)"}
                    strokeDasharray={impacted ? "4 3" : undefined} strokeWidth={changed ? 1.6 : 1.2} />
              <text x={x + 12} y={y + NODE_H / 2 + 4} fontFamily="var(--havn-font-mono)" fontSize="11.5"
                    fill={changed ? "var(--havn-text)" : "var(--havn-text-secondary)"}>{node.name}</text>
            </g>
          );
        })}
      </svg>
      <div style={s.legend}>
        <span><i style={{ ...s.key, borderColor: "var(--havn-yellow)" }} />changed</span>
        <span><i style={{ ...s.key, borderColor: "var(--havn-accent)", borderStyle: "dashed" }} />rebuilt downstream</span>
        <span><i style={s.key} />upstream</span>
      </div>
    </div>
  );
}

// One formatter for every magnitude, in the viewer's locale. Large values used
// to go through toFixed (always ".") while small ones were localized, so a
// Danish reader saw "41.2M" beside "0,5" -- and "1.234" (1234) beside "12.3k".
// `locale` is for tests; the UI passes nothing and gets the browser's.
export function fmtMetric(v, locale) {
  if (v == null) return "–";
  if (Math.abs(v) >= 1e4) {
    return new Intl.NumberFormat(locale, { notation: "compact", maximumFractionDigits: 1 }).format(v);
  }
  return new Intl.NumberFormat(locale, { maximumFractionDigits: 2, signDisplay: "negative" }).format(v);
}

function MetricRow({ m }) {
  const moved = m.delta != null && m.delta !== 0;
  const arrow = !moved ? "" : m.delta > 0 ? "\u25B2 " : "\u25BC ";
  const change = m.base == null && m.pr == null
    ? ""
    : m.base == null
    ? "new on this branch"
    : m.delta_pct != null ? `${arrow}${m.delta_pct > 0 ? "+" : ""}${fmtMetric(m.delta_pct)}%` : moved ? `${arrow}${fmtMetric(m.delta)}` : "unchanged";
  return (
    <div style={s.metricRow}>
      <div style={{ minWidth: 0 }}>
        <div style={s.metricName}><span style={s.mono}>{m.metric}</span> <span style={s.dimInline}>· {m.model}</span></div>
        <div style={s.metricVals}>
          <span>{fmtMetric(m.base)}</span>
          <span aria-hidden="true" style={s.dimInline}> → </span>
          <b style={{ fontWeight: 500, color: "var(--havn-text)" }}>{fmtMetric(m.pr)}</b>
          <span style={{ marginLeft: 8, color: moved ? "var(--havn-text)" : "var(--havn-text-dim)" }}>{change}</span>
        </div>
        {m.error && <div style={{ ...s.bad, fontSize: 12 }}>{m.error}</div>}
      </div>
      {m.series?.length > 1 && <Sparkline series={m.series} name={m.metric} />}
    </div>
  );
}

function Sparkline({ series, name }) {
  const [hover, setHover] = useState(null);
  const W = 180, H = 40, P = 3;
  const vals = series.flatMap((b) => [b.base, b.pr]).filter((v) => v != null);
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const x = (i) => P + (i / (series.length - 1)) * (W - 2 * P);
  const y = (v) => (hi === lo ? H / 2 : H - P - ((v - lo) / (hi - lo)) * (H - 2 * P));
  const line = (key) => series.map((b, i) => (b[key] == null ? null : `${x(i)},${y(b[key])}`)).filter(Boolean).join(" ");
  const cur = hover != null ? series[hover] : null;
  return (
    <div style={{ position: "relative", flexShrink: 0 }}>
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img"
           aria-label={`${name} by month, base and branch`} onMouseLeave={() => setHover(null)}>
        <polyline points={line("base")} fill="none" stroke="var(--havn-text-secondary)" strokeWidth="1.5" strokeDasharray="3 3" />
        <polyline points={line("pr")} fill="none" stroke="var(--havn-accent)" strokeWidth="2" />
        {hover != null && <line x1={x(hover)} x2={x(hover)} y1={0} y2={H} stroke="var(--havn-border-light)" />}
        {series.map((_, i) => (
          <rect key={i} x={x(i) - (W / series.length) / 2} y={0} width={W / series.length} height={H}
                fill="transparent" onMouseEnter={() => setHover(i)} />
        ))}
      </svg>
      <div style={s.sparkLegend}><span>- - base</span><span style={{ color: "var(--havn-accent)" }}>─ branch</span></div>
      {cur && (
        <div style={s.sparkTip} role="status">
          <div style={{ color: "var(--havn-text-dim)" }}>{String(cur.bucket).slice(0, 7)}</div>
          <div>base {fmtMetric(cur.base)} · branch {fmtMetric(cur.pr)}</div>
        </div>
      )}
    </div>
  );
}

const DIFF_ORDER = { modified: 0, added: 1, removed: 2, unchanged: 3 };

function DataDiff({ build, buildRunning, onBuild }) {
  if (buildRunning) return <div style={{ ...s.card, ...s.pad, ...s.dim }}>Building the branch in an isolated copy of the warehouse…</div>;
  if (!build) {
    return (
      <div style={{ ...s.card, ...s.pad }}>
        <div style={s.dim}>Build this branch to see how its data differs from the base branch.</div>
        {onBuild && <button style={{ ...s.btn, marginTop: 10 }} onClick={onBuild}>Build</button>}
      </div>
    );
  }
  if (build.status === "error") {
    return <div style={{ ...s.card, ...s.pad }}><div style={s.bad}>Build failed</div><pre style={s.pre}>{build.error}</pre></div>;
  }
  const against = build.lineage_impact?.compared_with;
  if (against?.error) {
    return (
      <div style={{ ...s.card, ...s.pad }} role="alert">
        <div style={s.warn}>Every model on the branch was built, but there is nothing to compare it with.</div>
        <div style={{ ...s.dim, marginTop: 4 }}>The database holds tables that {against.ref} would not have given, and {against.ref} could not be built beside it:</div>
        <pre style={s.pre}>{against.error}</pre>
      </div>
    );
  }
  const rows = Object.entries(build.data_diff || {})
    .map(([table, d]) => ({ table, ...d }))
    .sort((a, b) => (DIFF_ORDER[a.status] ?? 9) - (DIFF_ORDER[b.status] ?? 9) || a.table.localeCompare(b.table));
  const moving = rows.filter((r) => r.status !== "unchanged");
  const still = rows.length - moving.length;
  return (
    <div style={s.card}>
      <div style={s.diffMeta}>
        Built {timeAgo(build.finished_at)}{build.duration_ms ? ` in ${(build.duration_ms / 1000).toFixed(1)} s` : ""} · {build.branch_head ? build.branch_head.slice(0, 7) : ""} · {moving.length} table{moving.length === 1 ? "" : "s"} differ{moving.length === 1 ? "s" : ""}, {still} unchanged
      </div>
      {against?.rebuilt && <div style={s.diffMeta}>Compared with what {against.ref} gives, built for this, since the database holds {against.unlike?.length ? "tables from other work" : `an older build of ${against.ref}`}.</div>}
      {moving.length === 0 && <div style={{ ...s.pad, ...s.dim }}>No table's data differs from the base branch.</div>}
      {moving.map((r) => (
        <div key={r.table} style={s.diffRow}>
          <div style={s.diffTop}>
            <span style={s.mono}>{r.table}</span>
            <span style={{ ...s.badge, ...(r.status === "removed" ? s.badgeBad : r.status === "added" ? s.badgeOk : s.badgeWarn) }}>{r.status}</span>
            <span style={s.diffNums}>
              {r.main_rows != null && r.pr_rows != null && <span>{Number(r.main_rows).toLocaleString()} → {many(r.pr_rows, "row")}</span>}
              {r.added_rows ? <span style={s.ok}> +{Number(r.added_rows).toLocaleString()}</span> : null}
              {r.removed_rows ? <span style={s.bad}> −{Number(r.removed_rows).toLocaleString()}</span> : null}
              {r.modified_rows ? <span style={s.warn}> {Number(r.modified_rows).toLocaleString()} changed</span> : null}
            </span>
          </div>
          {r.changed_columns?.length > 0 && <div style={s.diffNote}>Changed in {sayChanged(r.changed_columns)}</div>}
          {keyProblem({ ...r, added: r.added_rows, removed: r.removed_rows }) && <div style={{ ...s.diffNote, ...s.warn }}>{keyProblem({ ...r, added: r.added_rows, removed: r.removed_rows })}</div>}
          {!r.primary_key && !r.key_problem && r.status === "modified" && r.added_rows > 0 && r.removed_rows > 0 && (
            <div style={s.diffNote}>A changed row counts as one removed and one added, since {r.table} has no key. Give it one with <span style={s.mono}>@grain</span> or a unique check.</div>
          )}
          <SampleRows e={{ ...r, added: r.added_rows, removed: r.removed_rows, modified: r.modified_rows }} />
          {r.samples_withheld && <div style={s.diffNote}>The rows are not shown, since masks or row policies apply to you.</div>}
          {(r.schema_changes || []).length > 0 && (
            <div style={s.schema}>
              {r.schema_changes.map((c, i) => (
                <div key={i}>
                  {c.type === "added" && <span style={s.ok}>+ {c.column} <span style={s.dimInline}>{c.data_type}</span></span>}
                  {c.type === "removed" && <span style={s.bad}>− {c.column} <span style={s.dimInline}>{c.data_type}</span></span>}
                  {c.type === "type_changed" && <span style={s.warn}>~ {c.column} <span style={s.dimInline}>{c.from} → {c.to}</span></span>}
                </div>
              ))}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

const GATE_ICON = { pass: "✓", fail: "✗", warn: "!", pending: "○" };
const GATE_COLOR = { pass: "var(--havn-green)", fail: "var(--havn-red)", warn: "var(--havn-yellow)", pending: "var(--havn-text-dim)" };

function GateRow({ g }) {
  return (
    <div style={s.gateRow}>
      <span style={{ color: GATE_COLOR[g.state], fontWeight: 600, textAlign: "center" }} aria-label={g.state}>{GATE_ICON[g.state]}</span>
      <div style={{ minWidth: 0 }}>
        <div>{g.label}{!g.required && <span style={s.optional}>recommended</span>}</div>
        <div style={s.gateDetail}>{g.detail}</div>
      </div>
    </div>
  );
}

const s = {
  page: { display: "flex", flexDirection: "column", height: "100%", minHeight: 0 },
  from: { padding: "12px 16px 0" },
  layout: { display: "grid", gridTemplateColumns: "250px minmax(0, 1fr) 300px", flex: 1, minHeight: 0 },
  list: { borderRight: "1px solid var(--havn-border)", padding: "16px 10px", overflow: "auto" },
  listHead: { display: "flex", justifyContent: "space-between", alignItems: "baseline", padding: "0 6px" },
  center: { padding: "20px 24px 40px", overflow: "auto", minWidth: 0 },
  gate: { borderLeft: "1px solid var(--havn-border)", padding: "18px 16px", background: "var(--havn-bg-tertiary)", overflow: "auto" },
  h1: { fontSize: 20, fontWeight: 500, margin: 0 },
  h2: { fontSize: 12, fontWeight: 500, color: "var(--havn-text-secondary)", textTransform: "uppercase", letterSpacing: ".06em", margin: "0 0 10px" },
  dim: { color: "var(--havn-text-secondary)", fontSize: 13, lineHeight: 1.5 },
  dimInline: { color: "var(--havn-text-dim)" },
  ok: { color: "var(--havn-green)" },
  warn: { color: "var(--havn-yellow)" },
  bad: { color: "var(--havn-red)" },
  err: { color: "var(--havn-red)", fontSize: 13 },
  mono: { fontFamily: "var(--havn-font-mono)", fontSize: 12.5, overflowWrap: "anywhere" },
  card: { background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius-lg)" },
  pad: { padding: "14px 16px" },
  item: {
    display: "flex", flexDirection: "column", gap: 2, width: "100%", textAlign: "left", padding: "8px 10px",
    border: "none", background: "none", borderRadius: "var(--havn-radius)", cursor: "pointer", color: "var(--havn-text)", fontFamily: "inherit",
  },
  itemOn: { background: "color-mix(in srgb, var(--havn-accent) 13%, transparent)" },
  itemTitle: { fontSize: 13, fontWeight: 500, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
  itemMeta: { fontSize: 11.5, color: "var(--havn-text-secondary)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
  emptyHero: { maxWidth: 520, padding: "40px 0" },
  hero: { display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 16, marginBottom: 18 },
  refs: { display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8, marginTop: 8, fontSize: 12.5, color: "var(--havn-text-secondary)" },
  ref: { fontFamily: "var(--havn-font-mono)", fontSize: 12, padding: "1px 9px", borderRadius: 20, border: "1px solid var(--havn-border-light)", color: "var(--havn-text)" },
  desc: { fontSize: 13, color: "var(--havn-text-secondary)", margin: "10px 0 0", whiteSpace: "pre-wrap" },
  legend: { display: "flex", gap: 16, fontSize: 11.5, color: "var(--havn-text-secondary)", marginTop: 8 },
  key: { display: "inline-block", width: 14, height: 10, borderRadius: 3, border: "1.5px solid var(--havn-border-light)", marginRight: 6, verticalAlign: "-1px" },
  metricRow: { display: "flex", alignItems: "center", gap: 16, padding: "12px 16px", borderBottom: "1px solid var(--havn-border)" },
  metricName: { fontSize: 13 },
  metricVals: { fontSize: 18, marginTop: 2, fontVariantNumeric: "tabular-nums", color: "var(--havn-text-secondary)" },
  sparkLegend: { display: "flex", justifyContent: "flex-end", gap: 10, fontSize: 10.5, color: "var(--havn-text-secondary)" },
  sparkTip: {
    position: "absolute", bottom: "100%", right: 0, marginBottom: 4, whiteSpace: "nowrap", fontSize: 11.5, padding: "4px 8px",
    background: "var(--havn-bg-tertiary)", border: "1px solid var(--havn-border-light)", borderRadius: "var(--havn-radius)", zIndex: 5,
  },
  diffMeta: { fontSize: 12, color: "var(--havn-text-secondary)", padding: "10px 16px", borderBottom: "1px solid var(--havn-border)" },
  diffRow: { padding: "10px 16px", borderBottom: "1px solid var(--havn-border)" },
  diffNote: { fontSize: 12, color: "var(--havn-text-secondary)", marginTop: 4 },
  diffTop: { display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" },
  diffNums: { marginLeft: "auto", fontSize: 12.5, color: "var(--havn-text-secondary)", fontVariantNumeric: "tabular-nums" },
  schema: { fontFamily: "var(--havn-font-mono)", fontSize: 12, marginTop: 6, lineHeight: 1.7 },
  badge: { fontSize: 10.5, padding: "0 7px", borderRadius: 4, border: "1px solid" },
  badgeOk: { color: "var(--havn-green)", borderColor: "var(--havn-green)" },
  badgeBad: { color: "var(--havn-red)", borderColor: "var(--havn-red)" },
  badgeWarn: { color: "var(--havn-yellow)", borderColor: "var(--havn-yellow)" },
  pre: { fontFamily: "var(--havn-font-mono)", fontSize: 12, whiteSpace: "pre-wrap", color: "var(--havn-text-secondary)", margin: "8px 0 0" },
  gateRow: { display: "grid", gridTemplateColumns: "18px minmax(0, 1fr)", gap: 8, padding: "10px 0", borderBottom: "1px solid var(--havn-border)", fontSize: 13 },
  gateDetail: { fontSize: 12, color: "var(--havn-text-secondary)", marginTop: 1, overflowWrap: "anywhere" },
  optional: { marginLeft: 6, fontSize: 10.5, color: "var(--havn-text-dim)", border: "1px solid var(--havn-border-light)", borderRadius: 4, padding: "0 5px" },
  authorNote: { fontSize: 12.5, color: "var(--havn-text-secondary)", marginTop: 14, lineHeight: 1.5 },
  reviewActs: { display: "flex", flexWrap: "wrap", gap: 8, marginTop: 14 },
  textarea: {
    width: "100%", boxSizing: "border-box", minHeight: 64, padding: 8, fontSize: 13, fontFamily: "inherit",
    background: "var(--havn-bg)", color: "var(--havn-text)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius)",
  },
  merge: { ...btn, width: "100%", marginTop: 16, padding: "9px 12px", background: "var(--havn-accent)", borderColor: "var(--havn-accent)", color: "var(--havn-on-accent)", fontWeight: 500, fontSize: 14 },
  mergeOff: { ...btn, width: "100%", marginTop: 16, padding: "9px 12px", background: "none", borderStyle: "dashed", color: "var(--havn-text-dim)", cursor: "not-allowed", fontSize: 14 },
  why: { fontSize: 12, color: "var(--havn-text-secondary)", marginTop: 8, textAlign: "center" },
  plan: { marginTop: 16, fontSize: 12.5, lineHeight: 1.6, color: "var(--havn-text-secondary)", background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius)", padding: "10px 12px" },
  mergedBox: { marginTop: 16, fontSize: 13, color: "var(--havn-text-secondary)", border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius)", padding: "10px 12px" },
  link: { background: "none", border: "none", padding: 0, color: "var(--havn-accent)", cursor: "pointer", fontSize: 12.5, fontFamily: "inherit" },
  btn,
  btnPrimary: { ...btn, background: "var(--havn-accent)", borderColor: "var(--havn-accent)", color: "var(--havn-on-accent)", fontWeight: 500 },
};
