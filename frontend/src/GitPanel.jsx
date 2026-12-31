import React, { useState, useEffect, useCallback, useRef } from "react";
import Waiting from "./Waiting";
import { notifyFilesChanged } from "./filesChanged";
import { api } from "./api";
import { GIT_CHECKOUT_EVENT } from "./EnvironmentSwitcher";
import NumbersFrom from "./NumbersFrom";
import { useCan } from "./AuthContext";
import { clickable, inWindow } from "./a11y";
import { timeAgo, clockText } from "./timeAgo";
import ChangedFiles, { LayoutChoice, useDiffLayout } from "./ChangedFiles";
import LineDiff from "./LineDiff";
import { btn } from "./buttonStyle";
import Name, { FOLDS } from "./Name";

/* ------------------------------------------------------------------ */
/* Helpers                                                             */
/* ------------------------------------------------------------------ */

/** A file by its name, with the folder it is in under it. */
function FileName({ path }) {
  const cut = path.lastIndexOf("/") + 1;
  return (
    <>
      <Name>{path.slice(cut)}</Name>
      {cut > 0 && <span style={st.fileFolder}><Name>{path.slice(0, cut - 1)}</Name></span>}
    </>
  );
}

const STATUS_LABELS = { M: "Modified", A: "Added", D: "Deleted", R: "Renamed", C: "Copied", U: "Untracked" };
const STATUS_COLORS = {
  M: "var(--havn-yellow, #eab308)",
  A: "var(--havn-green)",
  D: "var(--havn-red)",
  R: "var(--havn-purple)",
  C: "var(--havn-purple)",
  U: "var(--havn-text-dim)",
};

/* ------------------------------------------------------------------ */
/* GitPanel                                                            */
/* ------------------------------------------------------------------ */

export default function GitPanel({ showConfirm }) {
  // Data state
  const [status, setStatus] = useState(null);
  const [branches, setBranches] = useState([]);
  const [remoteUrl, setRemoteUrl] = useState(null);
  const [log, setLog] = useState([]);
  const [stashes, setStashes] = useState([]);
  // The file whose lines are shown: { path, staged }, and what git says of it.
  const [diffFile, setDiffFile] = useState(null);
  const [diff, setDiff] = useState(null);
  const layout = useDiffLayout();
  const [openCommit, setOpenCommit] = useState(null);
  // What the last commit, push, pull or undo did: { text, hash? }.
  const [done, setDone] = useState(null);

  // UI state
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [commitMsg, setCommitMsg] = useState("");
  const [pulling, setPulling] = useState(false);
  const [pushing, setPushing] = useState(false);
  const [committing, setCommitting] = useState(false);
  const [branchDropdown, setBranchDropdown] = useState(false);
  const [newBranchName, setNewBranchName] = useState("");
  const [creatingBranch, setCreatingBranch] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [showStash, setShowStash] = useState(false);
  const [stashMsg, setStashMsg] = useState("");
  const [actionError, setActionError] = useState(null);
  const [initializing, setInitializing] = useState(false);
  // Only the latest diff request may fill the viewer; a slow earlier one
  // would otherwise land under the newer file's name.
  const diffRequestRef = useRef(0);

  // Load all data
  const refresh = useCallback(async () => {
    setError(null);
    setActionError(null);
    setDone(null);
    try {
      const [s, b, r, l, st] = await Promise.all([
        api.getGitStatus(),
        api.getGitBranches(),
        api.getGitRemote(),
        api.getGitLog(30),
        api.getGitStash(),
      ]);
      setStatus(s);
      setBranches(b);
      setRemoteUrl(r?.url || null);
      setLog(l);
      setStashes(st);
    } catch (e) {
      setError(e.message || "Failed to load git status");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { refresh(); }, [refresh]);

  // Derived data
  const stagedFiles = (status?.files || []).filter((f) => f.staged);
  // What the reviews write as they go. The merge commits them, so they are no work of yours that waits.
  const isRecord = (f) => !f.staged && /(^|\/)\.havn\/prs\//.test(f.path);
  const records = (status?.files || []).filter(isRecord);
  const unstagedFiles = (status?.files || []).filter((f) => !f.staged && !isRecord(f));
  const localBranches = branches.filter((b) => !b.is_remote);
  const currentBranch = status?.branch || "unknown";

  // Actions
  /** Values a mask hides would be open to everybody who reads the repository, also after the file is removed again. */
  async function handleStageAll() {
    const masked = unstagedFiles.filter((f) => f.masked).map((f) => f.path);
    const all = unstagedFiles.map((f) => f.path);
    if (!masked.length) return handleStage(all);
    const message = `${masked.join(", ")}: ${masked.length === 1 ? "this file holds" : "these files hold"} masked columns. What is committed stays in the history, and everybody who reads the repository can read it. They are left out, and you can stage them one at a time.`;
    const others = all.filter((path) => !masked.includes(path));
    const ok = showConfirm ? await showConfirm("Stage all but the files with masked columns?", message, "Stage the others") : window.confirm(message);
    if (ok && others.length) handleStage(others);
  }

  async function handleStage(files) {
    setActionError(null);
    try {
      await api.gitStage(files);
      await refresh();
    } catch (e) { setActionError(e.message); }
  }

  async function handleUnstage(files) {
    setActionError(null);
    try {
      await api.gitUnstage(files);
      await refresh();
    } catch (e) { setActionError(e.message); }
  }

  async function handleDiscard(files) {
    // `git checkout --`: the uncommitted edits are gone for good.
    const message = `Discard uncommitted changes to ${files.join(", ")}? This cannot be undone.`;
    const ok = showConfirm
      ? await showConfirm("Discard Changes", message, "Discard", true)
      : window.confirm(message);
    if (!ok) return;
    setActionError(null);
    try {
      await api.gitDiscard(files);
      notifyFilesChanged(files);
      await refresh();
    } catch (e) { setActionError(e.message); }
  }

  async function handleCommit() {
    if (!commitMsg.trim() || stagedFiles.length === 0) return;
    setCommitting(true);
    setActionError(null);
    try {
      const n = stagedFiles.length;
      const made = await api.gitCommit(commitMsg.trim());
      setCommitMsg("");
      closeDiff();
      await refresh();
      setDone({ text: `Committed ${files(n)}: ${firstLine(made.message)}`, hash: made.hash });
    } catch (e) { setActionError(e.message); }
    finally { setCommitting(false); }
  }

  async function handlePull() {
    setPulling(true);
    setActionError(null);
    try {
      const r = await api.gitPull();
      if (!r.success) setActionError(r.error || "Pull failed");
      else {
        notifyFilesChanged();
        await refresh();
        setDone({ text: r.commits === 0 ? "Nothing new to pull" : r.commits ? `Pulled ${commits(r.commits)} into ${currentBranch}` : `Pulled into ${currentBranch}` });
      }
    } catch (e) { setActionError(e.message); }
    finally { setPulling(false); }
  }

  async function handlePush() {
    setPushing(true);
    setActionError(null);
    try {
      const r = await api.gitPush();
      if (!r.success) setActionError(r.error || "Push failed");
      else {
        await refresh();
        setDone({ text: r.commits === 0 ? "Everything was pushed already" : r.commits ? `Pushed ${commits(r.commits)} from ${currentBranch}` : `Pushed ${currentBranch}` });
      }
    } catch (e) { setActionError(e.message); }
    finally { setPushing(false); }
  }

  async function handleCheckout(branch) {
    setActionError(null);
    setBranchDropdown(false);
    try {
      await api.gitCheckout(branch);
      // With branch warehouses the checkout also switched the data; the top
      // bar listens for this and reloads tables and files.
      window.dispatchEvent(new Event(GIT_CHECKOUT_EVENT));
      await refresh();
    } catch (e) { setActionError(e.message); }
  }

  async function handleCreateBranch() {
    if (!newBranchName.trim()) return;
    setCreatingBranch(true);
    setActionError(null);
    try {
      await api.gitCreateBranch(newBranchName.trim(), true);
      window.dispatchEvent(new Event(GIT_CHECKOUT_EVENT));
      setNewBranchName("");
      setBranchDropdown(false);
      await refresh();
    } catch (e) { setActionError(e.message); }
    finally { setCreatingBranch(false); }
  }

  async function handleDeleteBranch(name) {
    setActionError(null);
    try {
      await api.gitDeleteBranch(name);
      await refresh();
    } catch (e) { setActionError(e.message); }
  }

  async function handleStashSave() {
    setActionError(null);
    try {
      await api.gitStashSave(stashMsg.trim() || undefined);
      notifyFilesChanged();
      setStashMsg("");
      await refresh();
    } catch (e) { setActionError(e.message); }
  }

  async function handleStashPop() {
    setActionError(null);
    try {
      await api.gitStashPop();
      notifyFilesChanged();
      await refresh();
    } catch (e) { setActionError(e.message); }
  }

  function closeDiff() {
    diffRequestRef.current += 1;
    setDiffFile(null);
    setDiff(null);
  }

  const isShown = (path, staged) => diffFile?.path === path && diffFile.staged === staged;

  async function handleViewDiff(path, staged) {
    if (isShown(path, staged)) { closeDiff(); return; }
    const request = ++diffRequestRef.current;
    setDiffFile({ path, staged });
    setDiff(null);
    try {
      const d = await api.getGitDiff(path, staged);
      if (request === diffRequestRef.current) setDiff(d.files[0] || { path, patch: "", status: "M" });
    } catch (e) {
      if (request === diffRequestRef.current) setDiff({ error: e.message || "Request failed" });
    }
  }

  async function handleUndo(commit) {
    const message = `Undo "${firstLine(commit.message)}" by ${commit.author}? A new commit takes its lines back. What came after it stays.`;
    const ok = showConfirm ? await showConfirm("Undo commit", message, "Undo commit", true) : window.confirm(message);
    if (!ok) return;
    setActionError(null);
    try {
      const made = await api.gitUndo(commit.hash);
      notifyFilesChanged(made.files);
      setOpenCommit(null);
      await refresh();
      setDone({ text: `${made.message}, in ${files(made.files.length)}`, hash: made.hash });
    } catch (e) { setActionError(e.message); }
  }

  // Render
  if (loading) return <div style={st.container}><div style={st.center}><Waiting label="Loading git status" /></div></div>;
  if (error) return <div style={st.container}><div style={st.center}><span style={{ color: "var(--havn-red)" }}>{error}</span></div></div>;
  if (!status?.is_git_repo) {
    return (
      <div style={st.container}>
        <div style={{ ...st.center, display: "flex", flexDirection: "column", gap: 12, alignItems: "center", padding: 40 }}>
          <div style={{ fontSize: 14, fontWeight: 600, color: "var(--havn-text)" }}>
            Not a git repository
          </div>
          <div style={{ fontSize: 12, color: "var(--havn-text-dim)", textAlign: "center", maxWidth: 420, lineHeight: 1.5 }}>
            Initialize git here to track changes, create pull requests, and
            share project state (including .havn/prs/) with collaborators.
          </div>
          <button
            style={{
              padding: "8px 18px",
              background: "var(--havn-accent)",
              color: "var(--havn-on-accent)",
              border: "1px solid var(--havn-accent)",
              borderRadius: "var(--havn-radius-lg)",
              cursor: "pointer",
              fontSize: 13,
              fontWeight: 500,
            }}
            disabled={initializing}
            onClick={async () => {
              setInitializing(true);
              try {
                await api.initGit("main");
                window.dispatchEvent(new Event(GIT_CHECKOUT_EVENT));
                await refresh();
              } catch (e) {
                setError(e.message || "Failed to initialize git");
              } finally {
                setInitializing(false);
              }
            }}
          >
            {initializing ? "Initializing..." : "Initialize git repository"}
          </button>
        </div>
      </div>
    );
  }

  return (
    <div style={st.container}>
      <div style={st.scrollArea}>
        {/* Header bar */}
        <div style={st.headerBar}>
          <div style={st.headerLeft}>
            <div style={{ position: "relative" }}>
              <button onClick={() => setBranchDropdown(!branchDropdown)} style={st.branchBtn} aria-label={`Current branch: ${currentBranch}. Switch branches`} aria-expanded={branchDropdown} aria-haspopup="true">
                <span style={st.branchIcon}>{"\u2387"}</span>
                <span style={st.branchName}>{currentBranch}</span>
                <span style={st.chevron}>{"\u25BE"}</span>
              </button>
              {branchDropdown && (
                <div ref={inWindow} style={st.dropdown}>
                  <div style={st.dropdownHeader}>Branches</div>
                  <div style={st.dropdownNewBranch}>
                    <input
                      type="text"
                      placeholder="New branch name..."
                      value={newBranchName}
                      onChange={(e) => setNewBranchName(e.target.value)}
                      onKeyDown={(e) => { if (e.key === "Enter") handleCreateBranch(); }}
                      style={st.newBranchInput}
                      autoFocus
                      aria-label="New branch name"
                    />
                    <button onClick={handleCreateBranch} disabled={creatingBranch || !newBranchName.trim()} style={st.newBranchBtn}>
                      Create
                    </button>
                  </div>
                  <div style={st.dropdownScroll}>
                    {localBranches.map((b) => (
                      <div key={b.name} style={st.dropdownItem}>
                        <button
                          onClick={() => handleCheckout(b.name)}
                          style={{
                            ...st.dropdownItemBtn,
                            fontWeight: b.is_current ? 600 : 400,
                            color: b.is_current ? "var(--havn-accent)" : "var(--havn-text)",
                          }}
                          disabled={b.is_current}
                        >
                          {b.is_current ? "\u2713 " : "  "}{b.name}
                        </button>
                        {!b.is_current && (
                          <button
                            onClick={(e) => { e.stopPropagation(); handleDeleteBranch(b.name); }}
                            className="havn-icon-btn" style={st.dropdownDeleteBtn}
                            title="Delete branch"
                            aria-label={`Delete branch ${b.name}`}
                          >{"\u00D7"}</button>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
            {remoteUrl && (
              <span style={st.remoteUrl} title={remoteUrl}>
                {remoteUrl.replace(/^https?:\/\//, "").replace(/\.git$/, "")}
              </span>
            )}
          </div>
          <div style={st.headerRight}>
            <button onClick={handlePull} disabled={pulling} style={st.actionBtn} aria-label="Pull from remote">
              {pulling ? "Pulling..." : "\u2193 Pull"}
            </button>
            <button onClick={handlePush} disabled={pushing} style={st.actionBtn} aria-label="Push to remote">
              {pushing ? "Pushing..." : "\u2191 Push"}
            </button>
            <button onClick={refresh} style={st.actionBtn} title="Refresh" aria-label="Refresh git status">
              {"\u21BB"}
            </button>
          </div>
        </div>

        <NumbersFrom quiet version={`${status.last_commit} ${(status.files || []).length}`} showConfirm={showConfirm} onChanged={refresh} />

        {/* Error banner */}
        {actionError && (
          <div style={st.errorBanner}>
            <span>{actionError}</span>
            <button onClick={() => setActionError(null)} style={st.errorClose} aria-label="Dismiss error">{"\u00D7"}</button>
          </div>
        )}

        {done && (
          <div style={st.doneBanner} role="status">
            <span>{done.text}</span>
            {done.hash && (
              <>
                <code style={st.commitHash}>{done.hash.slice(0, 7)}</code>
                <button type="button" style={st.doneBtn} onClick={() => { setShowHistory(true); setOpenCommit(done.hash); }}>Show</button>
              </>
            )}
            <button type="button" onClick={() => setDone(null)} style={{ ...st.errorClose, color: "inherit", marginLeft: "auto" }} aria-label="Dismiss">{"\u00D7"}</button>
          </div>
        )}

        {records.length > 0 && (
          <div style={{ ...st.emptyHint, display: "flex", gap: 8, flexWrap: "wrap" }}>
            <span>{records.length === 1 ? "The record of a pull request is" : `The records of ${records.length} pull requests are`} committed when it merges.</span>
            <button type="button" style={st.sectionAction} onClick={() => handleStage(records.map((f) => f.path))}>Stage {records.length === 1 ? "it" : "them"} now, to share</button>
          </div>
        )}

        {/* Changes section */}
        {stagedFiles.length === 0 && unstagedFiles.length === 0 ? (
          <div style={st.cleanState}>
            <div style={st.cleanIcon}>{"\u2713"}</div>
            <div style={st.cleanText}>Working tree clean</div>
            <div style={st.cleanHint}>No uncommitted changes</div>
          </div>
        ) : (
        <div style={st.section}>
          {/* Staged files */}
          <div style={st.sectionHeader}>
            <span style={st.sectionTitle}>Staged Changes</span>
            <span style={st.sectionCount}>{stagedFiles.length}</span>
            {stagedFiles.length > 0 && (
              <button onClick={() => handleUnstage(stagedFiles.map((f) => f.path))} style={st.sectionAction}>
                Unstage all
              </button>
            )}
          </div>
          {stagedFiles.length === 0 ? (
            <div style={st.emptyHint}>No staged changes</div>
          ) : (
            <div style={st.fileList}>
              {stagedFiles.map((f) => (
                <div
                  key={"s:" + f.path}
                  style={st.fileRow}
                  onMouseEnter={(e) => e.currentTarget.style.background = "var(--havn-btn-bg)"}
                  onMouseLeave={(e) => e.currentTarget.style.background = "none"}
                >
                  <button onClick={() => handleUnstage([f.path])} className="havn-icon-btn" style={st.stageBtn} title="Unstage" aria-label={`Unstage ${f.path}`}>
                    {"\u2212"}
                  </button>
                  <span
                    style={{ ...st.filePath, cursor: "pointer" }}
                    onClick={() => handleViewDiff(f.path, true)}
                    {...clickable(() => handleViewDiff(f.path, true), `View diff of ${f.path}`)}
                    aria-expanded={isShown(f.path, true)}
                    title={f.path}
                  ><FileName path={f.path} /></span>
                  <span
                    style={{ ...st.statusBadge, color: STATUS_COLORS[f.status] || "var(--havn-text-dim)" }}
                    title={STATUS_LABELS[f.status] || f.status}
                  >
                    {f.status}
                  </span>
                </div>
              ))}
            </div>
          )}

          {/* Unstaged files */}
          <div style={{ ...st.sectionHeader, marginTop: 12 }}>
            <span style={st.sectionTitle}>Changes</span>
            <span style={st.sectionCount}>{unstagedFiles.length}</span>
            {unstagedFiles.length > 0 && (
              <button onClick={handleStageAll} style={st.sectionAction}>
                Stage all
              </button>
            )}
          </div>
          {unstagedFiles.length === 0 ? (
            <div style={st.emptyHint}>No unstaged changes</div>
          ) : (
            <div style={st.fileList}>
              {unstagedFiles.map((f) => (
                <div
                  key={"u:" + f.path}
                  style={st.fileRow}
                  onMouseEnter={(e) => e.currentTarget.style.background = "var(--havn-btn-bg)"}
                  onMouseLeave={(e) => e.currentTarget.style.background = "none"}
                >
                  <button onClick={() => handleStage([f.path])} className="havn-icon-btn" style={{ ...st.stageBtn, color: "var(--havn-green)" }} title="Stage" aria-label={`Stage ${f.path}`}>
                    +
                  </button>
                  <span
                    style={{ ...st.filePath, cursor: "pointer" }}
                    onClick={() => handleViewDiff(f.path, false)}
                    {...clickable(() => handleViewDiff(f.path, false), `View diff of ${f.path}`)}
                    aria-expanded={isShown(f.path, false)}
                    title={f.path}
                  ><FileName path={f.path} /></span>
                  {f.masked && <span style={st.maskedNote} title="A table with a mask was loaded from this file">holds masked columns</span>}
                  <span
                    style={{ ...st.statusBadge, color: STATUS_COLORS[f.status] || "var(--havn-text-dim)" }}
                    title={STATUS_LABELS[f.status] || f.status}
                  >
                    {f.status}
                  </span>
                  {f.status !== "U" && (
                    <button
                      onClick={() => handleDiscard([f.path])}
                      className="havn-icon-btn" style={st.discardBtn}
                      title="Discard changes"
                      aria-label={`Discard changes to ${f.path}`}
                      onMouseEnter={(e) => e.currentTarget.style.color = "var(--havn-red)"}
                      onMouseLeave={(e) => e.currentTarget.style.color = "var(--havn-text-dim)"}
                    >
                      Discard
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
        )}

        {/* Diff viewer */}
        {diffFile && (
          <div style={st.diffSection}>
            <div style={st.diffHeader}>
              <span style={st.diffFileName}>{diffFile.path}{diffFile.staged ? ", staged" : ""}</span>
              <LayoutChoice layout={layout} />
              <button onClick={closeDiff} style={st.diffClose} aria-label="Close diff viewer">{"\u00D7"}</button>
            </div>
            <div style={st.diffBody}>
              {!diff ? <div style={st.emptyHint}><Waiting label="Loading lines" /></div>
                : diff.error ? <div style={{ ...st.emptyHint, color: "var(--havn-red)" }}>Could not load the lines: {diff.error}</div>
                : <LineDiff file={diff} split={layout.split && !["A", "U", "D"].includes(diff.status)} />}
            </div>
          </div>
        )}

        {/* Commit section */}
        <div style={st.commitSection}>
          <textarea
            value={commitMsg}
            onChange={(e) => setCommitMsg(e.target.value)}
            placeholder="Commit message..."
            style={st.commitTextarea}
            rows={3}
            aria-label="Commit message"
            data-havn-lift
            onKeyDown={(e) => {
              if ((e.ctrlKey || e.metaKey) && e.key === "Enter") handleCommit();
            }}
          />
          <div style={st.commitFooter}>
            <span style={st.commitHint}>
              {stagedFiles.length} file{stagedFiles.length !== 1 ? "s" : ""} staged
              {commitMsg.trim() ? <span style={st.kbdHint}>{"\u2318"}/{"\u2303"}+Enter to commit</span> : ", enter a message to commit"}
            </span>
            <button
              onClick={handleCommit}
              disabled={committing || !commitMsg.trim() || stagedFiles.length === 0}
              style={{
                ...st.commitBtn,
                opacity: (!commitMsg.trim() || stagedFiles.length === 0) ? 0.5 : 1,
              }}
            >
              {committing ? "Committing..." : "Commit"}
            </button>
          </div>
        </div>

        {/* History section (collapsible) */}
        <div style={st.collapsible}>
          <button onClick={() => setShowHistory(!showHistory)} style={st.collapsibleHeader}>
            <span style={{ ...st.collapseArrow, transform: showHistory ? "rotate(0deg)" : "rotate(-90deg)" }}>{"\u25BE"}</span>
            <span style={st.collapsibleTitle}>History</span>
            <span style={st.sectionCount}>{log.length}</span>
          </button>
          {showHistory && (
            <div style={st.historyList}>
              {log.length === 0 ? (
                <div style={st.emptyHint}>No commits yet</div>
              ) : log.map((c) => (
                <React.Fragment key={c.hash}>
                  <button type="button" style={st.historyItem} aria-expanded={openCommit === c.hash} onClick={() => setOpenCommit(openCommit === c.hash ? null : c.hash)}>
                    <span style={st.commitHash}>{c.short_hash}</span>
                    <span style={st.commitMessage} title={c.message}>{c.message}</span>
                    <span style={st.commitMeta}>{c.author} {"\u00B7"} {timeAgo(c.date)}</span>
                  </button>
                  {openCommit === c.hash && <CommitDetail hash={c.hash} layout={layout} onUndo={handleUndo} />}
                </React.Fragment>
              ))}
            </div>
          )}
        </div>

        {/* Stash section (collapsible) */}
        <div style={st.collapsible}>
          <button onClick={() => setShowStash(!showStash)} style={st.collapsibleHeader}>
            <span style={{ ...st.collapseArrow, transform: showStash ? "rotate(0deg)" : "rotate(-90deg)" }}>{"\u25BE"}</span>
            <span style={st.collapsibleTitle}>Stash</span>
            <span style={st.sectionCount}>{stashes.length}</span>
          </button>
          {showStash && (
            <div style={st.stashSection}>
              <div style={st.stashActions}>
                <input
                  type="text"
                  placeholder="Stash message (optional)..."
                  value={stashMsg}
                  onChange={(e) => setStashMsg(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter") handleStashSave(); }}
                  style={st.stashInput}
                  aria-label="Stash message"
                />
                <button onClick={handleStashSave} style={st.actionBtn} disabled={!status?.dirty}>
                  Stash
                </button>
                <button onClick={handleStashPop} style={st.actionBtn} disabled={stashes.length === 0}>
                  Pop
                </button>
              </div>
              {stashes.length === 0 ? (
                <div style={st.emptyHint}>No stashes</div>
              ) : (
                <div style={st.stashList}>
                  {stashes.map((s) => (
                    <div key={s.index} style={st.stashItem}>
                      <span style={st.stashIndex}>stash@{"{" + s.index + "}"}</span>
                      <span style={st.stashMessage} title={s.message}>{s.message}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

const firstLine = (text) => (text || "").split("\n")[0];
const files = (n) => `${n} file${n === 1 ? "" : "s"}`;
const commits = (n) => `${n} commit${n === 1 ? "" : "s"}`;

/** One commit from the history: the whole message, when, and the lines it changed. */
function CommitDetail({ hash, layout, onUndo }) {
  const can = useCan();
  const [commit, setCommit] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const box = useRef(null);
  // The history is below the fold when "Show" in the receipt opens a commit.
  useEffect(() => { if (commit) box.current?.scrollIntoView?.({ block: "nearest" }); }, [commit]);
  useEffect(() => {
    let here = true;
    api.getGitCommit(hash).then((c) => { if (here) setCommit(c); }).catch((e) => { if (here) setError(e.message || "Request failed"); });
    return () => { here = false; };
  }, [hash]);
  if (error) return <div style={{ ...st.emptyHint, color: "var(--havn-red)" }}>Could not load the commit: {error}</div>;
  if (!commit) return <div style={st.emptyHint}><Waiting label="Loading commit" /></div>;
  const rest = commit.message.split("\n").slice(1).join("\n").trim();
  return (
    <div ref={box} style={st.commitDetail}>
      {rest && <div style={{ whiteSpace: "pre-wrap", marginBottom: 8 }}>{rest}</div>}
      <div style={st.commitTop}>
        <span style={{ color: "var(--havn-text-secondary)" }}>{clockText(commit.date)} {"\u00B7"} {files(commit.files.length)}{commit.merge ? " \u00B7 merge, with all it brought in" : ""}</span>
        <LayoutChoice layout={layout} />
        {can("write") && (
          <button type="button" style={btn} disabled={busy} onClick={async () => { setBusy(true); try { await onUndo(commit); } finally { setBusy(false); } }}>{busy ? "Undoing" : "Undo this commit"}</button>
        )}
      </div>
      <ChangedFiles files={commit.files} layout={layout} />
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Styles                                                              */
/* ------------------------------------------------------------------ */

const st = {
  container: { display: "flex", flexDirection: "column", height: "100%", overflow: "hidden" },
  center: { display: "flex", alignItems: "center", justifyContent: "center", height: "100%", color: "var(--havn-text-secondary)", fontSize: "13px" },
  scrollArea: { flex: 1, overflow: "auto", padding: "0" },

  // Header bar
  headerBar: {
    display: "flex", alignItems: "center", justifyContent: "space-between",
    padding: "8px 12px", borderBottom: "1px solid var(--havn-border)", background: "var(--havn-bg-secondary)",
  },
  headerLeft: { display: "flex", alignItems: "center", gap: "12px", minWidth: 0 },
  headerRight: { display: "flex", alignItems: "center", gap: "6px", flexShrink: 0 },
  branchBtn: {
    display: "inline-flex", alignItems: "center", gap: "6px",
    padding: "4px 10px", background: "var(--havn-btn-bg)", border: "1px solid var(--havn-btn-border)",
    borderRadius: "var(--havn-radius-lg)", color: "var(--havn-text)", cursor: "pointer", fontSize: "12px", fontWeight: 500,
  },
  branchIcon: { fontSize: "14px", color: "var(--havn-accent)" },
  branchName: { fontFamily: "var(--havn-font-mono)", fontWeight: 600, color: "var(--havn-accent)" },
  chevron: { fontSize: "10px", color: "var(--havn-text-secondary)" },
  remoteUrl: {
    fontSize: "11px", color: "var(--havn-text-dim)", maxWidth: "260px",
    overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
  },
  actionBtn: {
    padding: "4px 10px", background: "var(--havn-btn-bg)", border: "1px solid var(--havn-btn-border)",
    borderRadius: "var(--havn-radius-lg)", color: "var(--havn-text)", cursor: "pointer", fontSize: "11px", fontWeight: 500,
  },

  // Branch dropdown
  dropdown: {
    position: "absolute", top: "100%", left: 0, marginTop: "4px", zIndex: 100,
    background: "var(--havn-bg-secondary)", border: "1px solid var(--havn-border)",
    borderRadius: "var(--havn-radius)", boxShadow: "0 4px 16px rgba(0,0,0,0.3)",
    minWidth: "240px", maxHeight: "320px", display: "flex", flexDirection: "column",
  },
  dropdownHeader: {
    padding: "6px 10px 4px", fontSize: "10px", fontWeight: 600,
    color: "var(--havn-text-dim)", textTransform: "uppercase", letterSpacing: "0.5px",
  },
  dropdownNewBranch: {
    display: "flex", gap: "4px", padding: "4px 8px 6px",
    borderBottom: "1px solid var(--havn-border)",
  },
  newBranchInput: {
    flex: 1, padding: "4px 8px", background: "var(--havn-bg)", border: "1px solid var(--havn-border)",
    borderRadius: "var(--havn-radius)", color: "var(--havn-text)", fontSize: "12px",
    fontFamily: "var(--havn-font-mono)", outline: "none",
  },
  newBranchBtn: {
    padding: "4px 8px", background: "var(--havn-green)", border: "1px solid var(--havn-green-border)",
    borderRadius: "var(--havn-radius)", color: "var(--havn-on-green)", cursor: "pointer", fontSize: "11px", fontWeight: 600,
  },
  dropdownScroll: { flex: 1, overflow: "auto", padding: "4px 0" },
  dropdownItem: { display: "flex", alignItems: "center", padding: "0 4px" },
  dropdownItemBtn: {
    flex: 1, padding: "5px 8px", background: "none", border: "none",
    color: "var(--havn-text)", cursor: "pointer", fontSize: "12px",
    fontFamily: "var(--havn-font-mono)", textAlign: "left", borderRadius: "var(--havn-radius)",
  },
  dropdownDeleteBtn: {
    background: "none", border: "none", color: "var(--havn-text-dim)", cursor: "pointer",
    fontSize: "14px", padding: "2px 6px", lineHeight: 1, borderRadius: "var(--havn-radius)",
  },

  // Error banner
  errorBanner: {
    display: "flex", alignItems: "center", justifyContent: "space-between",
    padding: "6px 12px", background: "color-mix(in srgb, var(--havn-red) 12%, transparent)",
    color: "var(--havn-red)", fontSize: "12px", borderBottom: "1px solid var(--havn-border)",
  },
  errorClose: { background: "none", border: "none", color: "var(--havn-red)", cursor: "pointer", fontSize: "14px", padding: "0 4px" },

  doneBanner: {
    display: "flex", alignItems: "center", gap: "8px", padding: "6px 12px", fontSize: "12px", color: "var(--havn-text)",
    background: "color-mix(in srgb, var(--havn-green) 12%, transparent)", borderBottom: "1px solid var(--havn-border)",
  },
  doneBtn: { background: "none", border: "none", padding: 0, color: "var(--havn-accent)", cursor: "pointer", fontSize: "12px", fontFamily: "inherit" },

  // Sections
  section: { padding: "8px 12px" },
  sectionHeader: {
    display: "flex", alignItems: "center", gap: "8px", padding: "4px 0", marginBottom: "4px",
  },
  sectionTitle: { fontSize: "11px", fontWeight: 600, color: "var(--havn-text-secondary)", textTransform: "uppercase", letterSpacing: "0.5px" },
  sectionCount: {
    fontSize: "10px", color: "var(--havn-text-dim)", background: "var(--havn-btn-bg)",
    padding: "1px 6px", borderRadius: "10px", fontWeight: 600,
  },
  sectionAction: {
    marginLeft: "auto", padding: "2px 8px", background: "none", border: "1px solid var(--havn-border-light)",
    borderRadius: "var(--havn-radius)", color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: "10px", fontWeight: 500,
  },

  // File list
  fileList: { },
  fileRow: {
    display: "flex", alignItems: "center", gap: "6px", padding: "3px 4px",
    borderRadius: "var(--havn-radius)", fontSize: "12px",
    transition: "background 0.1s ease",
  },
  stageBtn: {
    width: "18px", height: "18px", display: "inline-flex", alignItems: "center", justifyContent: "center",
    background: "none", border: "1px solid var(--havn-border-light)", borderRadius: "3px",
    color: "var(--havn-text-secondary)", cursor: "pointer", fontSize: "12px", fontWeight: 700, flexShrink: 0,
    lineHeight: 1,
  },
  filePath: {
    flex: 1, fontFamily: "var(--havn-font-mono)", fontSize: "12px", color: "var(--havn-text)",
    ...FOLDS,
  },
  fileFolder: { display: "block", fontFamily: "var(--havn-font)", fontSize: "11px", color: "var(--havn-text-dim)" },
  maskedNote: { fontSize: 11, color: "var(--havn-yellow)", whiteSpace: "nowrap" },
  statusBadge: {
    fontSize: "10px", fontWeight: 700, fontFamily: "var(--havn-font-mono)", flexShrink: 0,
    width: "14px", textAlign: "center",
  },
  discardBtn: {
    background: "none", border: "none", color: "var(--havn-text-dim)", cursor: "pointer",
    fontSize: "11px", fontFamily: "inherit", padding: "0 2px", flexShrink: 0,
  },
  emptyHint: { padding: "8px 4px", color: "var(--havn-text-dim)", fontSize: "12px" },
  cleanState: {
    display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center",
    padding: "32px 16px", gap: "4px",
  },
  cleanIcon: {
    width: "32px", height: "32px", borderRadius: "50%",
    background: "color-mix(in srgb, var(--havn-accent) 12%, transparent)",
    color: "var(--havn-accent)", display: "flex", alignItems: "center", justifyContent: "center",
    fontSize: "16px", fontWeight: 700, marginBottom: "4px",
  },
  cleanText: { fontSize: "13px", fontWeight: 600, color: "var(--havn-text)" },
  cleanHint: { fontSize: "12px", color: "var(--havn-text-dim)" },

  // Diff viewer
  diffSection: {
    margin: "0 12px 8px", border: "1px solid var(--havn-border)",
    borderRadius: "var(--havn-radius-lg)", overflow: "hidden",
  },
  diffHeader: {
    display: "flex", alignItems: "center", gap: "10px",
    padding: "6px 10px", background: "var(--havn-bg-tertiary)",
    borderBottom: "1px solid var(--havn-border)",
  },
  diffFileName: { marginRight: "auto", overflowWrap: "anywhere", fontFamily: "var(--havn-font-mono)", fontSize: "12px", color: "var(--havn-text-secondary)" },
  diffClose: { background: "none", border: "none", color: "var(--havn-text-dim)", cursor: "pointer", fontSize: "14px" },
  diffBody: { overflow: "auto", maxHeight: "60vh" },

  // Commit
  commitSection: {
    padding: "8px 12px", borderTop: "1px solid var(--havn-border)",
  },
  commitTextarea: {
    width: "100%", padding: "8px 10px", background: "var(--havn-bg)",
    border: "1px solid var(--havn-border)", borderRadius: "var(--havn-radius)",
    color: "var(--havn-text)", fontFamily: "var(--havn-font)", fontSize: "12px",
    resize: "vertical", outline: "none", boxSizing: "border-box",
    transition: "border-color 0.15s ease",
  },
  commitFooter: {
    display: "flex", alignItems: "center", justifyContent: "space-between",
    marginTop: "6px",
  },
  commitHint: { fontSize: "11px", color: "var(--havn-text-dim)" },
  kbdHint: { marginLeft: "8px", fontSize: "10px", color: "var(--havn-text-dim)", opacity: 0.7 },
  commitBtn: {
    padding: "5px 16px", background: "var(--havn-accent)", border: "1px solid var(--havn-accent)",
    borderRadius: "var(--havn-radius-lg)", color: "var(--havn-on-accent)", cursor: "pointer",
    fontSize: "12px", fontWeight: 600,
  },

  // Collapsible sections
  collapsible: { borderTop: "1px solid var(--havn-border)" },
  collapsibleHeader: {
    display: "flex", alignItems: "center", gap: "6px", padding: "8px 12px",
    background: "none", border: "none", width: "100%", cursor: "pointer",
    color: "var(--havn-text)", fontSize: "12px", textAlign: "left",
  },
  collapseArrow: {
    fontSize: "10px", color: "var(--havn-text-secondary)", display: "inline-block",
    transition: "transform 0.12s ease",
  },
  collapsibleTitle: { fontWeight: 600, fontSize: "11px", textTransform: "uppercase", letterSpacing: "0.5px" },

  // History
  historyList: { padding: "0 12px 8px" },
  commitDetail: { padding: "10px 0 16px", fontSize: "13px", color: "var(--havn-text)" },
  commitTop: { display: "flex", alignItems: "center", flexWrap: "wrap", gap: "10px", marginBottom: "10px" },
  historyItem: {
    display: "flex", alignItems: "baseline", gap: "8px", padding: "6px 0", width: "100%", textAlign: "left", cursor: "pointer",
    background: "none", border: "none", borderBottom: "1px solid var(--havn-border)", fontSize: "12px", fontFamily: "inherit",
  },
  commitHash: {
    fontFamily: "var(--havn-font-mono)", color: "var(--havn-accent)",
    fontSize: "11px", fontWeight: 600, flexShrink: 0,
  },
  commitMessage: {
    flex: 1, color: "var(--havn-text)", overflow: "hidden",
    textOverflow: "ellipsis", whiteSpace: "nowrap",
  },
  commitMeta: { color: "var(--havn-text-dim)", fontSize: "11px", flexShrink: 0, whiteSpace: "nowrap" },

  // Stash
  stashSection: { padding: "0 12px 8px" },
  stashActions: { display: "flex", gap: "6px", marginBottom: "6px" },
  stashInput: {
    flex: 1, padding: "4px 8px", background: "var(--havn-bg)", border: "1px solid var(--havn-border)",
    borderRadius: "var(--havn-radius)", color: "var(--havn-text)", fontSize: "12px", outline: "none",
  },
  stashList: {},
  stashItem: {
    display: "flex", alignItems: "center", gap: "8px", padding: "4px 0",
    borderBottom: "1px solid var(--havn-border)", fontSize: "12px",
  },
  stashIndex: { fontFamily: "var(--havn-font-mono)", color: "var(--havn-accent)", fontSize: "11px", fontWeight: 600, flexShrink: 0 },
  stashMessage: { color: "var(--havn-text-secondary)", flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
};
