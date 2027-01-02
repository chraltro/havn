"""Agent sidebar: WebSocket endpoint and REST API for coding agents."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import tempfile
from pathlib import Path

import duckdb
from fastapi import APIRouter, Request
from starlette.websockets import WebSocket, WebSocketDisconnect

from havn import wiki
from havn.engine.agents import get_adapter
from havn.engine.agents.launch import (
    Launch,
    agent_env,
    can_confine,
    drop_empty_dirs,
    file_rules,
    make_project_dirs,
)
from havn.engine.agents.registry import list_available_agents
from havn.engine.ai import claude_models
from havn.engine import why
from havn.engine.changesets import ChangeSetError, create_change_set, revise_change_set
from havn.engine.changesets.overlay import AgentWorkspace
from havn.engine.changesets.service import verify_and_store
from havn.engine.changesets.store import proposed_files
from havn.engine.server_client import base_url
from havn.engine.wizard import notes
from havn.server import agent_access
from havn.server.deps import (
    WS_SESSION_ENDED,
    authenticate_websocket,
    get_backend,
    get_config,
    get_project_dir,
    get_read_pool,
    require_permission,
    revalidate_websocket,
)
from havn.textio import read_project_text

router = APIRouter()
log = logging.getLogger(__name__)

# Active agent sessions keyed by WebSocket id (object id)
_active_sessions: dict[int, dict] = {}


def _one_line(value: object, limit: int = 200) -> str:
    """Text from the browser for the prompt: one line of bounded length, or ""."""
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _navigation_lines(navigation: object) -> list[str]:
    """The sections and tabs the browser says it shows (frontend/src/navigation.js), one line per section.

    The interface tells what it looks like, so this cannot name a menu that is gone.
    """
    lines = []
    for section in navigation[:20] if isinstance(navigation, list) else []:
        if not isinstance(section, dict) or not _one_line(section.get("name")):
            continue
        tabs = []
        for tab in section["tabs"][:30] if isinstance(section.get("tabs"), list) else []:
            if isinstance(tab, dict) and _one_line(tab.get("name")):
                about = _one_line(tab.get("about"))
                tabs.append(f"{_one_line(tab['name'])} ({about})" if about else _one_line(tab["name"]))
        about = _one_line(section.get("about"))
        lines.append(f"- **{_one_line(section['name'])}**: " + (", ".join(tabs) or about or "a single page"))
    return lines


def _where_the_user_is(context: object) -> str:
    """What the user has open, put in front of their message, or ""."""
    if not isinstance(context, dict):
        return ""
    tab, section = _one_line(context.get("tab")), _one_line(context.get("section"))
    file, table = _one_line(context.get("file"), 500), _one_line(context.get("table"))
    parts = []
    if tab:
        parts.append(f"tab {tab}" + (f" (under {section})" if section and section != tab else ""))
    if file:
        parts.append(f"file {file}" + (" with changes not yet saved" if context.get("unsaved") is True else ""))
    if table:
        parts.append(f"table {table}")
    return f"[Open in havn right now: {'; '.join(parts)}]" if parts else ""


def _what_is_noted(project_dir: Path, user: dict) -> str:
    """The rules and notes this person's questions follow. Without a warehouse to hold them against, none."""
    try:
        with get_read_pool().connection() as cur:
            return notes.in_words(cur, project_dir, user)
    except (duckdb.Error, OSError, RuntimeError) as e:
        log.warning("The notes were left out of the agent's instructions: %s", type(e).__name__)
        return ""


def _build_system_prompt(project_path: str, navigation: object = None, noted: str = "") -> str:
    """Build a context-rich system prompt so the agent understands havn conventions.

    ``noted`` is what people here have asked for.
    """
    parts = [
        "You are an assistant embedded in the havn data platform web UI.",
        "You are shown in the Agent sidebar panel within the havn web interface.",
        f"Project root: {project_path}",
        "",
        "# What is havn?",
        "havn is a self-hosted data platform (a Nordic alternative to Databricks/Snowflake).",
        "It uses DuckDB for OLAP analytics, plain SQL for transforms, and Python for",
        "ingest/export scripts. All data lives in a single warehouse.duckdb file.",
        "",
        "# The web UI you are embedded in",
        "The user is talking to you from the havn web UI. A message may start with a line in",
        "square brackets that says which tab, file or table they have open: \"this model\" or",
        "\"this table\" means that one.",
    ]
    lines = _navigation_lines(navigation)
    if lines:
        parts += ["The menu has these sections, each with its tabs. Use these names, and no others,",
                  "when you tell the user where something is:", "", *lines]
    parts += [
        "",
        "# Reading data",
        "You can read every table, model, metric, lineage and run in this workspace, as the",
        "person you are talking to. These commands work in every mode, from the folder you",
        "start in, and need no password or token from you:",
        "- `havn tables [schema]` - list tables and views",
        "- `havn query \"SELECT ...\"` - read-only SQL (`--json`, `--csv`, `-n 20`)",
        "- `havn metrics` and `havn metrics query <name> --by <column> --grain month` - the defined metrics",
        "- `havn history` - what has been run, and what failed",
        "- `havn api <address>` - what the running server answers, as JSON:",
        "  - `havn api /api/models` - every model, with its file and what it depends on",
        "  - `havn api /api/dag` - the whole dependency graph",
        "  - `havn api /api/lineage/<schema.model>` - where each column comes from",
        "  - `havn api /api/impact/<schema.model>` - everything downstream of a model",
        "  - `havn api /api/tables/<schema>/<table>` - columns and types",
        "  - `havn api /api/wiki/search/<word>` and `havn api /api/wiki/<slug>` - havn's documentation",
        "Before you use a table or a column, read what is written of it: `@description` and `@col` at the",
        "top of the model's file, and `sources.yml` for tables that are loaded. Go by that before what",
        "the name suggests. When you make or change a model, write both for what you made.",
        "For which models use a column, search transform/ for its name and check the lineage.",
        "Before you change a column or a model, check what is downstream and change that too.",
        "Give the command alone, not inside `cd ... &&`, a loop or a script.",
        "",
        "# Masked columns",
        "Some columns are masked, and you never see their values, whoever you work for: they",
        "come back as *** or empty, a query that filters or sorts on one may be refused, and rows",
        "a policy hides from the user are hidden from you. The warehouse file, its copies, .env",
        "and the .havn folder are closed to you. Do not look for a way around it, do not write",
        "code that would show a masked value when the user runs it, and never remove or change a",
        "masking policy. If a task needs the values, say which column is masked: an administrator",
        "decides that on the Masking page. Exempting a role there shows the values to people with",
        "that role, never to you; you see them only once the column has no mask.",
        "",
        "# What the user runs, not you",
        "Your access is read-only. NEVER try to run a pipeline or a transform, or anything else",
        "that changes data: `havn transform`, `havn jobs run`, `havn run`, `havn serve`. They would",
        "fail, since the server holds the warehouse. TELL THE USER to run it: the Run button at the",
        "top, or the command itself in a terminal. Commands worth telling them about:",
        "- `havn transform` - build SQL models (change detection skips unchanged)",
        "- `havn transform --force` - rebuild all models",
        "- `havn jobs run <name>` - run a job (ingest -> transform -> export)",
        "- `havn lint` / `havn lint --fix` - lint SQL files",
        "- `havn diff` - preview what would change",
        "- `havn connect <type>` - set up a data connector",
        "- `havn run <script>` - run a single ingest/export script",
        "",
        "# Data architecture",
        "Data flows through four DuckDB schemas:",
        "  landing (raw) -> bronze (cleaned) -> silver (business logic) -> gold (consumption-ready)",
        "",
        "SQL transforms live in transform/ subdirectories (bronze/, silver/, gold/).",
        "Python ingest scripts live in ingest/, export scripts in export/.",
        "Config is in project.yml, secrets in .env.",
        "",
        "# SQL model conventions",
        "Every .sql file in transform/ has @-prefixed directives at the top:",
        "  @config materialized=table, schema=silver",
        "  @assert row_count > 0",
        "  @assert no_nulls(customer_id)",
        "Dependencies are auto-extracted from FROM/JOIN clauses, so @depends_on is",
        "optional -- use it only when a model name is hidden behind a function or",
        "string interpolation. Other directives: @description, @col <name>: <text>.",
        "Legacy '-- config: ...' / '-- depends_on: ...' / '-- assert: ...' SQL-comment",
        "syntax still parses for back-compat. No Jinja, no templating, just plain SQL.",
        "",
        "# Python script conventions",
        "Ingest/export scripts get a `db` (DuckDB connection) pre-injected.",
        "Just write top-level code: db.execute(\"CREATE OR REPLACE TABLE landing.data AS ...\")",
        "",
        "# Connectors",
        "havn has 20+ built-in connectors: PostgreSQL, MySQL, SQLite, Stripe, Shopify,",
        "HubSpot, Google Sheets, S3/GCS, REST APIs, CSV, Parquet, webhooks, and more.",
        "",
        "CRITICAL SECURITY CONSTRAINT:",
        f"You MUST NEVER read, write, search, or access any files outside of {project_path}.",
        "- ALL file operations must target paths within the project root.",
        "- ALL Bash commands must operate within the project root.",
        "- If a user asks to access files outside the project, refuse and explain why.",
        "- Never print your environment variables: they hold your own sign-in.",
        "",
        "# havn's documentation",
        "When you don't know the answer to a question about havn features, SEARCH THE WIKI first",
        "(`havn api /api/wiki/search/<word>`, then `havn api /api/wiki/<slug>` for the page).",
        "Pages: " + ", ".join(p["slug"] for p in wiki.list_pages()) + ".",
        "",
        "When editing files:",
        "- Follow existing naming conventions in the project",
        "- Always explain what you changed and why",
    ]

    if noted:
        parts += ["", noted]

    # Include project.yml content if it exists
    project_yml = Path(project_path) / "project.yml"
    if project_yml.exists():
        try:
            content = read_project_text(project_yml)
            parts.extend(["", "# project.yml contents:", "```yaml", content, "```"])
        except (OSError, UnicodeDecodeError):
            pass

    # Include wiki index for reference knowledge
    wiki_index = wiki.read_page("index")
    if wiki_index:
        parts.extend([
            "",
            "# havn documentation reference",
            "Below is the havn wiki index. Use this to answer questions about havn features.",
            "The user can read the same pages in the Wiki tab.",
            "",
            wiki_index,
        ])

    return "\n".join(parts)


@router.get("/api/agents")
def list_agents(request: Request) -> list[dict]:
    """List available coding agents and their installation status."""
    require_permission(request, "read")

    return list_available_agents()


@router.get("/api/agents/models")
def list_agent_models(request: Request) -> dict:
    """The models an agent says it has, for those that do. An empty ``id`` is the agent's own choice."""
    require_permission(request, "read")
    return {"claude": [{"id": m.id, "name": m.name, "older": m.older} for m in claude_models.offered()]}


async def _refuse(websocket: WebSocket, reason: str) -> None:
    """Close with a reason the browser can show; it gets none for a socket that was never accepted."""
    await websocket.accept()
    await websocket.close(code=4003, reason=reason)


def register_agent_websocket(app) -> None:
    """Register the agent WebSocket endpoint on the FastAPI app."""
    try:

        @app.websocket("/ws/agent")
        async def websocket_agent(websocket: WebSocket) -> None:
            """WebSocket endpoint for agent sidebar communication.

            Protocol:
              Client sends:
                { "type": "start", "agent": "claude", "navigation": [{"name", "tabs": [{"name", "about"}]}] }
                { "type": "message", "message": "Add a customer table",
                  "context": { "tab", "section", "file", "table" } }
                { "type": "stop" }

              Server sends:
                { "type": "ready", "agent": "claude", "mode": "review", "confined": true }
                { "type": "chunk", "chunk_type": "text"|"tool_use"|"diff", "content": "..." }
                { "type": "done" }
                { "type": "error", "message": "..." }
            """
            import havn.server.app as server_app

            # Authenticate before accepting the connection
            ws_user = authenticate_websocket(websocket)
            if ws_user is None:
                await websocket.close(code=4001, reason="Authentication required")
                return

            # ...and authorize. This socket drives a coding agent inside the
            # project directory with the server process's privileges: it can
            # write files and run shell commands. Authentication alone would let
            # any viewer token do that, so require "write" as every other
            # mutating surface does.
            from havn.engine.people import has_permission
            if not has_permission(ws_user.get("role", ""), "write"):
                await _refuse(websocket, "Your role can read, and the agent is for those who may change files")
                return
            from havn.engine.wizard.access import is_simple_only
            if is_simple_only(ws_user):
                await _refuse(websocket, "This account can only use the simple view")
                return
            from havn.engine.no_python import is_no_python
            if is_no_python(ws_user):
                await _refuse(websocket, "Not available: this account cannot run Python, and the agent can")
                return
            # What the agent reads through havn is masked and filtered for this
            # user, and on Linux its shell cannot open the warehouse file. But
            # what it writes (a macro, a git hook) the server may run later,
            # outside those limits, so users under a policy are still refused.
            # A mask made in the simple view does not take the sidebar from an
            # administrator, who can remove it.
            try:
                from havn.server.deps import applies_rules_to, get_read_pool

                with get_read_pool().connection() as cur:
                    governed = applies_rules_to({**ws_user, "simple_view": ws_user.get("role") == "admin"}, cur)
            except Exception:
                governed = ws_user.get("role") != "admin"
            if governed:
                await _refuse(websocket, "Not available: masking or row policies apply to you")
                return

            await websocket.accept()
            ws_id = id(websocket)
            _active_sessions[ws_id] = {"adapter": None, "streaming": False, "user": ws_user}

            try:
                while True:
                    raw = await websocket.receive_text()
                    if len(raw) > 200_000:
                        await websocket.send_json(
                            {"type": "error", "message": "Message too large"}
                        )
                        continue

                    # The token was checked at connect; a password change or
                    # user deletion since must end this socket too, and a
                    # demotion below "write" ends the agent's access.
                    current = revalidate_websocket(websocket, ws_user)
                    if (current is None or not has_permission(current.get("role", ""), "write")
                            or is_simple_only(current) or is_no_python(current)):
                        await websocket.close(code=WS_SESSION_ENDED, reason="Session ended")
                        return
                    session = _active_sessions.get(ws_id)
                    if session is not None:
                        session["user"] = current

                    data = json.loads(raw)
                    msg_type = data.get("type", "")

                    if msg_type == "start":
                        await _handle_start(
                            websocket, ws_id, data, server_app.PROJECT_DIR
                        )
                    elif msg_type == "message":
                        await _handle_message(websocket, ws_id, data)
                    elif msg_type == "set_mode":
                        await _handle_set_mode(websocket, ws_id, data)
                    elif msg_type == "set_model":
                        await _handle_set_model(websocket, ws_id, data)
                    elif msg_type == "stop":
                        await _handle_stop(websocket, ws_id)
                    else:
                        await websocket.send_json(
                            {
                                "type": "error",
                                "message": f"Unknown message type: {msg_type}",
                            }
                        )

            except WebSocketDisconnect:
                log.debug("WebSocket %s disconnected", ws_id)
            except json.JSONDecodeError:
                try:
                    await websocket.send_json(
                        {"type": "error", "message": "Invalid JSON"}
                    )
                except Exception:
                    pass
            except Exception as exc:
                log.exception("WebSocket %s unhandled error: %s", ws_id, exc)
                try:
                    await websocket.send_json(
                        {"type": "error", "message": str(exc)}
                    )
                except Exception:
                    pass
            finally:
                await _cleanup_session(ws_id)

    except ImportError:
        pass  # starlette WebSocket support not available


async def _handle_start(
    websocket: WebSocket, ws_id: int, data: dict, project_dir: Path
) -> None:
    """Handle agent:start — spawn the adapter and start a session."""
    agent_name = data.get("agent", "claude")
    # Always use server-side project dir — never trust client-provided paths.
    project_path = str(project_dir)

    # Clean up any existing session
    session = _active_sessions.get(ws_id)
    if session and session.get("adapter"):
        try:
            await session["adapter"].stop_session()
        except Exception:
            pass

    previous = _active_sessions.get(ws_id) or {}
    if previous.get("workspace") is not None:
        previous["workspace"].close()
        previous["workspace"] = None
    _drop_temp_dir(previous)

    adapter = get_adapter(agent_name)
    if adapter is None:
        await websocket.send_json(
            {"type": "error", "message": f"Unknown agent: {agent_name}"}
        )
        return

    if not adapter.is_available():
        await websocket.send_json(
            {
                "type": "error",
                "message": f"{adapter.display_name} is not installed. "
                f"Install it and make sure the '{agent_name}' command is on PATH.",
            }
        )
        return

    permission_mode = data.get("mode", "auto")
    if permission_mode not in _MODES:
        permission_mode = "auto"

    # Review mode: the agent works in a copy of the project, and what it
    # changes comes back as a change set that is verified before the user
    # can apply it. The project itself is never written by the agent.
    workspace = None
    agent_path = project_path
    if permission_mode == "review":
        workspace = AgentWorkspace(project_dir)
        workspace.sync()
        agent_path = str(workspace.root)
    navigation = data.get("navigation")
    noted = await asyncio.to_thread(_what_is_noted, project_dir, _active_sessions[ws_id]["user"])
    system_prompt = _build_system_prompt(agent_path, navigation, noted)
    if workspace is not None:
        system_prompt += "\n\n" + _REVIEW_PROMPT

    model = _sanitize_model(data.get("model", ""))
    log.info("Starting agent session: agent=%s, project=%s, mode=%s, model=%s",
             agent_name, project_path, permission_mode, model)
    try:
        # Review mode needs the agent's write tools: its writes land in the
        # workspace copy, not the project.
        adapter.permission_mode = "auto" if permission_mode == "review" else permission_mode
        adapter.model = model
        await adapter.start_session(agent_path, system_prompt)
        _active_sessions[ws_id] = {
            "adapter": adapter,
            "agent": agent_name,
            "mode": permission_mode,
            "model": model,
            "workspace": workspace,
            "changeset_id": None,
            "user": previous.get("user") or {},
            "navigation": navigation,
            # The agent's own temporary folder. It exists before the agent
            # starts, so its file rules can name it.
            "temp_dir": tempfile.mkdtemp(prefix="havn-agent-tmp-"),
        }
        await websocket.send_json({
            "type": "ready", "agent": agent_name, "mode": permission_mode, "confined": can_confine(),
        })
    except Exception as exc:
        log.exception("Failed to start agent session")
        if workspace is not None:
            workspace.close()
        await websocket.send_json(
            {"type": "error", "message": f"Failed to start: {exc}"}
        )


async def _handle_message(websocket: WebSocket, ws_id: int, data: dict) -> None:
    """Handle agent:message — send message and stream response chunks."""
    session = _active_sessions.get(ws_id)
    if not session or not session.get("adapter"):
        await websocket.send_json(
            {"type": "error", "message": "No active agent session. Send 'start' first."}
        )
        return

    if session.get("streaming"):
        await websocket.send_json(
            {"type": "error", "message": "Already processing a message. Wait for it to finish."}
        )
        return

    message = data.get("message", "").strip()
    if not message:
        await websocket.send_json(
            {"type": "error", "message": "Empty message"}
        )
        return

    if len(message) > 100_000:
        await websocket.send_json(
            {"type": "error", "message": "Message too long (100K char limit)"}
        )
        return

    adapter = session["adapter"]
    session["streaming"] = True
    workspace = session.get("workspace")
    if workspace is not None:
        await asyncio.to_thread(_sync_workspace, session)
    where = _where_the_user_is(data.get("context"))
    with _noted(session):
        why.note(why.ASKED, "asked the agent", text=message)
    credential = agent_access.issue(websocket.query_params.get("token", ""), session.get("user") or {})
    made_dirs: list[Path] = []
    try:
        adapter.launch, made_dirs = await asyncio.to_thread(
            _prepare_launch, session, _server_url(websocket), credential)
        async for chunk in adapter.send_message(f"{where}\n\n{message}" if where else message):
            # The agent is told not to print its sign-in. If it does, it stops here.
            if credential in json.dumps(chunk, default=str):
                chunk = json.loads(json.dumps(chunk, default=str).replace(credential, "***"))
            chunk_type = chunk.get("type", "text")
            content = chunk.get("content", "")
            with _noted(session):
                why.chunk(chunk)

            if chunk_type == "done":
                await websocket.send_json({"type": "done"})
            elif chunk_type != "thinking":
                msg = {
                    "type": "chunk",
                    "chunk_type": chunk_type,
                    "content": content,
                }
                detail = chunk.get("detail")
                if detail:
                    msg["detail"] = detail
                tool_input = chunk.get("tool_input")
                if tool_input:
                    msg["tool_input"] = tool_input
                await websocket.send_json(msg)
        if workspace is not None:
            await _collect_change_set(websocket, session, message)
    except (WebSocketDisconnect, RuntimeError):
        # Client disconnected mid-stream — stop the agent process quietly
        try:
            await adapter.stop_session()
        except Exception:
            pass
    except Exception as exc:
        log.exception("Error streaming agent response")
        try:
            await websocket.send_json(
                {"type": "error", "message": f"Agent error: {exc}"}
            )
            await websocket.send_json({"type": "done"})
        except Exception:
            pass  # client already gone
    finally:
        agent_access.revoke(credential)
        drop_empty_dirs(made_dirs)
        session["streaming"] = False


def _noted(session: dict):
    """What the agent does is written down as this conversation's (:mod:`havn.engine.why`)."""
    name = "agent_" + session["temp_dir"].rpartition("-")[2]
    return why.thread(get_project_dir(), name, "agent", (session.get("user") or {}).get("username"))


def _server_url(websocket: WebSocket) -> str:
    """This server's own address: the one the browser's socket came in on, seen from this machine."""
    host, port = (tuple(websocket.scope.get("server") or ()) + (None, None))[:2]
    return base_url(host or "127.0.0.1", port or 3000)


def _prepare_launch(session: dict, url: str, credential: str):
    """``(launch, folders made for it)`` for one answer: environment, credential and file rules."""
    import havn.server.app as server_app

    project_dir = Path(server_app.PROJECT_DIR)
    temp_dir = Path(session["temp_dir"])
    env = agent_env(project_dir, url=url, token=credential, temp_dir=temp_dir)
    if not can_confine():
        return Launch(env=env), []
    writes_project = session.get("mode") == "auto"
    made = make_project_dirs(project_dir) if writes_project else []
    workspace = session.get("workspace")
    rules = file_rules(
        project_dir, get_config(), writes_project=writes_project,
        open_dirs=[temp_dir] + ([Path(workspace.root)] if workspace is not None else []),
    )
    return Launch(env=env, rules=rules), made


def _drop_temp_dir(session: dict) -> None:
    folder = session.pop("temp_dir", None)
    if folder:
        shutil.rmtree(folder, ignore_errors=True)


async def _handle_set_mode(websocket: WebSocket, ws_id: int, data: dict) -> None:
    """Handle set_mode: ask (read-only), auto (writes files) or review.

    Review runs the agent in a workspace copy of the project, so switching
    into or out of it restarts the agent session in the other directory.
    """
    import havn.server.app as server_app

    session = _active_sessions.get(ws_id)
    mode = data.get("mode", "auto")
    if mode not in _MODES:
        await websocket.send_json(
            {"type": "error", "message": f"Unknown mode: {mode}. Use 'ask', 'auto' or 'review'."}
        )
        return
    if session and session.get("adapter"):
        old = session.get("mode", "auto")
        if (old == "review") != (mode == "review"):
            await _handle_start(
                websocket, ws_id,
                {"agent": session.get("agent", "claude"), "mode": mode, "model": session.get("model", ""),
                 "navigation": session.get("navigation")},
                server_app.PROJECT_DIR,
            )
            await websocket.send_json({"type": "mode_changed", "mode": mode, "restarted": True})
            return
        session["adapter"].permission_mode = mode
        session["mode"] = mode
    await websocket.send_json({"type": "mode_changed", "mode": mode})


async def _handle_set_model(websocket: WebSocket, ws_id: int, data: dict) -> None:
    """Handle set_model — change the model used by the agent."""
    session = _active_sessions.get(ws_id)
    model = _sanitize_model(data.get("model", ""))
    if session and session.get("adapter"):
        session["adapter"].model = model
        session["model"] = model
    await websocket.send_json({"type": "model_changed", "model": model})


# Only allow model IDs that look like real model identifiers
_MODEL_RE = re.compile(r"^[a-zA-Z0-9._:-]*$")


def _sanitize_model(value: str) -> str:
    """Validate model string — reject anything that isn't a clean identifier."""
    if not value:
        return ""
    if len(value) > 100 or not _MODEL_RE.match(value):
        return ""
    return value


async def _handle_stop(websocket: WebSocket, ws_id: int) -> None:
    """Handle agent:stop — clean up the current session."""
    session = _active_sessions.get(ws_id)
    if session and session.get("adapter"):
        try:
            await session["adapter"].stop_session()
        except Exception:
            pass
        session["adapter"] = None
    if session and session.get("workspace") is not None:
        session["workspace"].close()
        session["workspace"] = None
    _drop_temp_dir(session or {})
    await websocket.send_json({"type": "stopped"})


async def _cleanup_session(ws_id: int) -> None:
    """Clean up session on disconnect."""
    session = _active_sessions.pop(ws_id, None)
    if session and session.get("adapter"):
        try:
            await session["adapter"].stop_session()
        except Exception:
            pass
    if session and session.get("workspace") is not None:
        session["workspace"].close()
    _drop_temp_dir(session or {})


# ---------------------------------------------------------------------------
# Review mode: agent edits become verified change sets
# ---------------------------------------------------------------------------

_MODES = ("ask", "auto", "review")

_REVIEW_PROMPT = """\
# Review mode
You are working in a review copy of the project, not the project itself. Edit
model files here as you normally would (transform/**/*.sql, macros/,
tests/unit/, contracts/, metrics/). When you finish, havn collects your edits
into a change set and verifies it: parse and DAG checks, the bind pass, the
unit tests of affected models, contracts, assertions, and a data diff of
every affected model built into a scratch database. The user sees the report
and decides whether to apply it. Files outside those folders are not carried
over. The warehouse and .env are not in this copy; the havn commands that read
data work here as usual, and the project itself is closed for writing. If the
user tells you a check failed, fix it in this copy: your previous edits are
still here."""


async def _send_jsonable(websocket: WebSocket, payload: dict) -> None:
    """send_json with str() for values json cannot encode (dates, decimals).

    A verification report carries rows from unit tests and contracts, and a
    plain send_json raised on the first date in them.
    """
    await websocket.send_text(json.dumps(payload, default=str))


def _open_change_set(session: dict):
    """The session's change set while it can still be revised, else None."""
    import havn.server.app as server_app
    from havn.engine.changesets import ChangeSetError, get_change_set

    cs_id = session.get("changeset_id")
    if not cs_id:
        return None
    try:
        cs = get_change_set(server_app.PROJECT_DIR, cs_id)
    except ChangeSetError:
        return None
    return cs if cs.status not in ("applied", "discarded") else None


def _sync_workspace(session: dict) -> None:
    """Make the workspace match the project plus the session's open proposal."""
    cs = _open_change_set(session)
    session["workspace"].sync(proposed_files(cs) if cs else None)


async def _collect_change_set(websocket: WebSocket, session: dict, message: str) -> None:
    """Turn what the agent changed in its workspace into a verified change set."""
    import havn.server.app as server_app

    project_dir = server_app.PROJECT_DIR
    proposals, ignored = await asyncio.to_thread(session["workspace"].diff)
    if not proposals:
        if ignored:
            await websocket.send_json({"type": "changeset_ignored", "paths": ignored})
        return
    title = " ".join(message.split())[:120]
    existing = _open_change_set(session)
    try:
        if existing is not None:
            cs = revise_change_set(project_dir, existing.id, proposals, ignored=ignored)
        else:
            cs = create_change_set(
                project_dir, proposals,
                source=f"agent:{session.get('agent', 'agent')}", title=title, ignored=ignored,
            )
    except ChangeSetError as e:
        await websocket.send_json({"type": "error", "message": f"Could not record the change set: {e}"})
        return
    session["changeset_id"] = cs.id
    await _send_jsonable(websocket, {
        "type": "changeset",
        "changeset": {**cs.to_dict(project_dir, include_content=False), "status": "verifying"},
    })
    role = (session.get("user") or {}).get("role", "editor")
    # Awaited here rather than spawned: a task outliving this handler call was
    # cancelled with the request scope. The agent's reply is already done; the
    # next message waits for the report, which the agent should see anyway.
    await _verify_and_notify(websocket, cs.id, role)


async def _verify_and_notify(websocket: WebSocket, cs_id: str, role: str) -> None:
    import havn.server.app as server_app

    try:
        cs = await asyncio.to_thread(verify_with_server_connection, cs_id, role)
    except Exception as e:
        log.exception("Change set verification failed")
        try:
            await websocket.send_json({"type": "error", "message": f"Verification failed: {e}"})
        except Exception:
            pass
        return
    try:
        await _send_jsonable(websocket, {
            "type": "changeset",
            "changeset": cs.to_dict(server_app.PROJECT_DIR, include_content=False),
        })
    except Exception as e:
        # The sidebar closed; the report is stored and listed in the UI.
        log.debug("Could not send the change set report: %s", e)


def verify_with_server_connection(cs_id: str, role: str):
    """Verify on a read cursor from the server's pool (None without a warehouse)."""
    project_dir = get_project_dir()
    if not get_backend().exists():
        return verify_and_store(project_dir, cs_id, conn=None, config=get_config(), role=role)
    with get_read_pool().connection() as cursor:
        return verify_and_store(project_dir, cs_id, conn=cursor, config=get_config(), role=role)
