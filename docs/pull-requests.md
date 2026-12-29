# Pull Requests

havn has its own pull requests, for reviewing a change to the models together with the data it produces. A PR is a JSON file in `.havn/prs/`, committed to git next to your SQL, so the review history travels with the repository and needs no hosted service.

havn can **build** the PR: it copies your warehouse, runs the branch's models on the copy, and compares every table, and every view that is a model, with the original. Reviewers then see which rows change, as well as which lines of SQL.

If your team reviews on GitHub, `havn ci generate` puts the same kind of data diff on GitHub pull requests instead; see [Branches](branches.md).

## Concepts

- **PR files**: `.havn/prs/<id>.json` stores the PR state (title, branches, comments, approvals). The merge commits it to the base branch, and pushing the branch shares it.
- **Build results**: `_havn.pr_builds` in the warehouse stores the outcome of each build. It stays on the machine that built, with up to 20 changed rows for each table.
- **AI review**: the review prompt goes to your own agent (Claude Code, Codex or Gemini) in the agent sidebar. The server needs no API key for it.

## Creating a PR

### Via CLI

```bash
havn pr create \
  --branch feature/new-revenue-model \
  --title "Add revenue_summary gold model" \
  --description "Aggregates orders by month and region" \
  --base main
```

Options:

| Flag | Default | Description |
|------|---------|-------------|
| `--branch, -b` | required | The PR's source branch (head) |
| `--title, -t` | required | Short title |
| `--description, -d` | `""` | Longer description |
| `--base` | `main`, or `master` | Branch to merge into |
| `--author, -a` | your name in Git | Author name |
| `--no-approval` | off | Skip the approval requirement |

The record is committed with the merge. To share the PR before that with teammates who have a copy of their own, commit and push `.havn/prs/<id>.json`.

### Via Web UI

Click **New pull request** on the **Ship** page, or **+ New pull request** under **Build > Git > Reviews**. The branch you are on and the default branch are filled in, and the author is whoever is signed in. The list under **Reviews** opens each PR on the **Ship** page, which is where it is read, commented, approved and merged.

## Building a PR

Building runs the PR branch's SQL models in an isolated environment and diffs every table against main.

```bash
havn pr build <pr-id>
```

What happens:

1. A git worktree is created at `.havn/pr-build/<pr-id>/` pinned to the PR branch's commit.
2. The main warehouse is cloned into the worktree so landing tables (raw data) are available.
3. `havn transform` runs inside the worktree using the PR branch's SQL.
4. Every table in the warehouse is compared: row counts, added rows, removed rows, changed rows, schema changes. A changed row is found by the model's key (`@grain`, `unique_key` or `@assert unique(...)`). Without one it counts as one removed and one added.
5. Results are stored in `_havn.pr_builds` and the worktree is removed.

Sample output:

```
Building PR feature-revenue...
success -- 3420ms

Data diff:
  modified   gold.revenue_summary: 1234 -> 1289 (+55), 55 added, 12 changed in revenue
  unchanged  silver.orders
  added      gold.revenue_by_region: 0 -> 142
```

The worktree directory (`.havn/pr-build/`) is gitignored. It is always cleaned up after the build, even on failure.

## Reviewing a PR

The **Ship** page shows the models a change touches, how the data moves, and every changed line, side by side or in one column. Click a line number to comment on that line. **Show the rows** under a table shows the first of the rows that changed, each value beside what it was before. The rows are left out for anybody whom masks or row policies apply to. A comment made before the branch got new commits is shown at the top of its file, as one about an earlier version.

### Listing and Showing

```bash
havn pr                         # List all PRs
havn pr --status open           # Filter by status (open / merged / closed)
havn pr show <pr-id>            # Full detail: status, build diff, comments
```

### Comments

```bash
havn pr comment <pr-id> "Looks good, one question about the join key"
```

### Approving

```bash
havn pr approve <pr-id> --reviewer alice
```

### Requesting Changes

```bash
havn pr request-changes <pr-id> --reviewer bob --reason "Missing index on customer_id"
```

### AI Review

```bash
# Print the review prompt (includes PR metadata and build diff)
havn pr review <pr-id>

# Pipe directly to your agent
havn pr review <pr-id> --ai | claude
```

In the web UI, click **AI review** on the Ship page. The prompt goes to the agent in the sidebar. When it has answered, **Post as comments on the pull request** keeps the answer there, each remark at the line it is about. Nothing is kept before you press it, since everybody who can see the PR can read its comments.

The prompt has the changed lines of the code. Lines of data files, such as seeds, are left out, and so are the rows of the tables and files the person who asks may not open.

### File Diff

```bash
havn pr diff <pr-id>
```

Shows the list of files changed between the PR branch and its base branch. `--lines` shows what changes in them.

## Merging a PR

```bash
havn pr merge <pr-id> --user alice
```

Preconditions checked before merge:

1. PR status is `open`.
2. Unless the PR was created with `--no-approval`, someone other than the author has approved the latest commit. New code on the branch makes earlier approvals stale; committing the PR file does not.
3. No reviewer has an outstanding change request.
4. `git merge-tree` reports no conflicts (virtual merge, does not touch the working tree).
5. The working tree must be clean. PR files that are not committed yet are fine.

If all checks pass:

- A pre-merge version snapshot is created (see [Versioning](versioning.md)) for rollback.
- `git merge` runs and produces a merge commit.
- The PR status is set to `merged`, and its record is committed after the merge.

### Undoing a merge

**Undo merge** on the Ship page, or `havn pr undo <pr-id>`, takes the change out of the base branch again with a commit that reverts the merge. What was committed after it stays. If the same lines have changed since, nothing is done and you are told which files. Like the merge, it changes the code and not the tables, so deploy or build afterwards.

Any other commit can be undone the same way under **Build > Git > History**, where each commit opens with its lines.

### Can-Merge Check

havn uses `git merge-tree` to test mergeability without modifying any files. It uses the 2-arg form on git >= 2.38 and falls back to the 3-arg form on older versions. The working tree is never modified.

## Closing a PR

```bash
havn pr close <pr-id> --user alice
```

Marks the PR as `closed` without merging. The branch is not deleted.

## Web UI

The **Reviews** page of the **Git** tab (under **Build**) shows all PRs with:

- Status badges (open, merged, closed)
- Approval and change-request state
- Latest build result (row counts, modified tables)
- Comment thread

Click a PR to open it on the **Ship** page.

If the project is not yet a git repository, both the **Status** and **Reviews** sub-tabs show an **Initialize git** button. It makes the repository and a first commit, without passwords, warehouses, the `data/` folder and files over 2 MB. `havn init` does the same for a new project.

**Ship** is the page to merge from. For the selected change it draws the changed models and everything downstream of them, shows the build and which tables' data differ, and lists what merging still needs. If the project defines metrics, the build also shows how each affected metric moves. After a merge, **Deploy** builds the base branch in an environment; see [Environments](environments.md#deploying-to-an-environment).

## Storage Layout

```
.havn/
  prs/
    <pr-id>.json    # PR state (committed by the merge)
  pr-build/         # temporary worktrees (gitignored)
```

## Full CLI Reference

| Command | Description |
|---------|-------------|
| `havn pr` | List all PRs |
| `havn pr create` | Create a new PR |
| `havn pr show <id>` | Show PR detail and latest build |
| `havn pr comment <id> <body>` | Add a comment |
| `havn pr approve <id>` | Approve the PR |
| `havn pr request-changes <id>` | Request changes |
| `havn pr build <id>` | Build in worktree and diff |
| `havn pr review <id>` | Print AI review prompt |
| `havn pr merge <id>` | Merge into base branch |
| `havn pr close <id>` | Close without merging |
| `havn pr diff <id>` | Show changed files |

## Related Pages

- [Versioning](versioning.md): pre-merge snapshots and restore
- [Lineage](lineage.md): column-level impact analysis included in build output
- [Branches](branches.md): a warehouse per git branch, data diff on GitHub pull requests
