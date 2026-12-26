# MCP Server

`havn mcp` starts a [Model Context Protocol](https://modelcontextprotocol.io)
server over stdio, exposing your warehouse to AI agents: Claude Code,
Codex CLI, or any other MCP client. The agent can explore tables, run
read-only queries, inspect the transform DAG and lineage, query
semantic-layer metrics, and (optionally) build models.

No extra dependencies: the protocol implementation ships with havn.

## Setup

```bash
# Claude Code
claude mcp add havn -- havn mcp -p /path/to/your/project

# Any other MCP client: configure a stdio server with
#   command: havn
#   args: ["mcp", "-p", "/path/to/your/project"]
```

Options:

| Flag | Meaning |
|------|---------|
| `-p, --project` | Project directory (default: current dir) |
| `-e, --env` | Environment to use (`dev`, `prod`, ...) |
| `--read-only` | Disable the `run_transform` tool entirely |

## Tools

| Tool | Description |
|------|-------------|
| `query` | Read-only SQL (mutations and file-access functions are rejected) |
| `list_tables` | Tables and views, optionally filtered by schema |
| `describe_table` | Columns, types, and row count |
| `list_models` | Transform models with materialization, tags and dependencies; takes a `select` graph selector |
| `get_model` | A model's SQL source, config, and dependencies |
| `model_lineage` | Direct + transitive upstreams and downstreams |
| `bind_model` | Resolve a model's SQL through the DuckDB binder without building it: inferred output columns and bind errors with line numbers |
| `run_history` | Recent pipeline runs from `_havn.run_log` |
| `run_unit_tests` | Run model unit tests from `tests/unit/*.yml` on fixture rows; reads nothing from the warehouse |
| `list_metrics` | Semantic-layer metrics from `metrics/*.yml` |
| `query_metric` | Query a metric by dimensions / grain / time range |
| `ask` | Answer a business question from the semantic layer; returns the result, spec, compiled SQL, lineage and freshness (see [Ask](ask.md)) |
| `submit_change_set` | Propose edits to model files and get the verification report. Nothing is written to the project; the user applies the change set from the UI |
| `get_change_set` | A change set's status and verification report |
| `run_transform` | Build models; `select` and `exclude` take graph selectors (omitted with `--read-only`) |

`select` and `exclude` take the same grammar as `havn transform`: `+x`, `x+`,
`@x`, `gold.fct_*`, `tag:daily`, `path:transform/gold/`,
`config.materialized:incremental`, `state:modified+`, and a comma to
intersect. See [Selecting models](transforms.md#selecting-models).

## How it coexists with `havn serve`

DuckDB allows one writing process at a time. When `havn serve` is running,
it holds the warehouse lock. The MCP server detects this and routes read
queries through the server's HTTP API instead of opening the file directly
(the same strategy the CLI uses). `run_transform` refuses to run while the
lock is held and tells the agent why.

## Safety model

The MCP server has the same trust level as your local CLI:

- Every `query` / `query_metric` / introspection call goes through the same
  read-only SQL validation as the web API: single statement, no mutation
  verbs (also not inside a CTE), table functions only from a fixed list
  (`range`, `unnest`, `json_each`, the catalog listings, your project's table
  macros), and no functions that read files, call out over HTTP or change
  DuckDB's settings.
- Masked columns are masked for every role, also for an administrator. The
  operator can opt out by setting `HAVN_MCP_ROLE=admin`.
- Reads use a read-only DuckDB connection, so a validator bypass could not
  write to the warehouse. DuckDB's read-only mode does not stop functions
  that write files elsewhere (log or profiling output), which is why the
  validator refuses those.
- `run_transform` is the only tool that builds or writes to the warehouse (`submit_change_set` builds into a scratch database and writes nothing to the project). It builds your own transform
  models (with Pipeline Rewind snapshots when enabled, so agent-triggered
  builds can be rolled back like any other run). Start with `--read-only`
  if the agent shouldn't build at all.
