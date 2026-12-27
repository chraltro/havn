"""Project management commands: init, validate, status, context, backup, restore, checkpoint."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Annotated, Optional
from urllib.parse import urlparse

import typer

from havn.cli import _resolve_project, _warehouse_exists, app, console
from havn.textio import read_project_text


def _resolve_template_url(ref: str) -> str:
    """Resolve a template reference to a downloadable archive URL.

    Accepted forms:
      * A direct URL to a .zip or .tar.gz archive.
      * GitHub shorthand: owner/repo -> main branch tarball.
      * GitHub shorthand with branch: owner/repo@branch.
    """
    parsed = urlparse(ref)
    if parsed.scheme in ("http", "https", "file"):
        return ref
    # GitHub shorthand: owner/repo or owner/repo@branch
    match = re.fullmatch(r"([\w.-]+)/([\w.-]+)(?:@([\w./-]+))?", ref)
    if match:
        owner, repo, branch = match.group(1), match.group(2), match.group(3) or "main"
        return f"https://github.com/{owner}/{repo}/archive/refs/heads/{branch}.tar.gz"
    raise typer.BadParameter(
        f"Could not interpret --from value {ref!r}. "
        "Expected an http(s) URL to .zip/.tar.gz, or GitHub shorthand like owner/repo[@branch]."
    )


def _download(url: str, dest: Path) -> None:
    """Download url to dest. Raises typer.Exit on network errors."""
    import urllib.error
    import urllib.request

    console.print(f"[dim]fetching {url}[/dim]")
    req = urllib.request.Request(url, headers={"User-Agent": "havn-init"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp, dest.open("wb") as out:
            shutil.copyfileobj(resp, out)
    except urllib.error.HTTPError as e:
        console.print(f"[red]download failed: HTTP {e.code} {e.reason}[/red]")
        raise typer.Exit(code=1) from e
    except Exception as e:
        console.print(f"[red]download failed: {e}[/red]")
        raise typer.Exit(code=1) from e


def _extract_archive(archive_path: Path, staging: Path) -> Path:
    """Extract archive into staging and return the project root inside.

    If the archive has a single top-level directory (as GitHub archives do),
    return that directory. Otherwise return staging itself.
    """
    import tarfile
    import zipfile

    name = archive_path.name.lower()
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive_path) as zf:
            # Basic path-traversal defence.
            for member in zf.namelist():
                if member.startswith("/") or ".." in Path(member).parts:
                    raise typer.Exit(code=1)
            zf.extractall(staging)
    elif name.endswith((".tar.gz", ".tgz", ".tar")):
        with tarfile.open(archive_path) as tf:
            for member in tf.getmembers():
                mpath = Path(member.name)
                if member.name.startswith("/") or ".." in mpath.parts:
                    raise typer.Exit(code=1)
            tf.extractall(staging)  # noqa: S202 - members validated above
    else:
        console.print(f"[red]Unsupported archive type: {archive_path.name}[/red]")
        console.print("[red]Expected .zip, .tar, or .tar.gz[/red]")
        raise typer.Exit(code=1)

    entries = [p for p in staging.iterdir() if not p.name.startswith(".")]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return staging


def _init_from_remote(name: str, directory: Optional[Path], url: str) -> None:
    """Create a project by extracting a remote archive into the target directory."""
    import tempfile

    archive_url = _resolve_template_url(url)
    target = directory or Path.cwd() / name

    if target.exists() and any(target.iterdir()):
        console.print(f"[red]Target {target} is not empty. Refusing to overwrite.[/red]")
        raise typer.Exit(code=1)
    target.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        # Decide suffix from URL, default to .tar.gz for GitHub shorthand.
        suffix = ".tar.gz"
        parsed = urlparse(archive_url)
        low = parsed.path.lower()
        if low.endswith(".zip"):
            suffix = ".zip"
        elif low.endswith((".tar.gz", ".tgz")):
            suffix = ".tar.gz"
        elif low.endswith(".tar"):
            suffix = ".tar"
        archive_path = tmp_path / f"template{suffix}"
        _download(archive_url, archive_path)

        staging = tmp_path / "staging"
        staging.mkdir()
        project_root = _extract_archive(archive_path, staging)

        for item in project_root.iterdir():
            dest = target / item.name
            if item.is_dir():
                shutil.copytree(item, dest)
            else:
                shutil.copy2(item, dest)

    console.print(f"[green]Project '{name}' created at {target} from {url}[/green]")
    readme = target / "README.md"
    if readme.exists():
        console.print()
        console.print(f"[dim]See {readme} for next steps.[/dim]")


def _yaml_dq(value: str) -> str:
    """``value`` escaped for use inside a YAML double-quoted scalar.

    project.yml writes ``name: "{name}"`` so a name like ``yes`` or ``123``
    stays a string; a quote or backslash in the name must not end it early.
    """
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _init_target(name: str, directory: Optional[Path]) -> tuple[Path, str]:
    """The directory ``havn init`` creates and the project name to record.

    A bare name is also the directory name, and it appears unquoted in the
    ``cd`` line and in commands people copy, so it is limited to letters,
    digits, ``.``, ``-`` and ``_``. A path (``../x``, ``/srv/x``, ``.``) is
    accepted as written and the project is named after its last component.
    With ``--dir`` the name is only a label.
    """
    from rich.markup import escape

    if directory is not None:
        if not name.strip():
            console.print("[red]The project name is empty.[/red]")
            raise typer.Exit(code=1)
        return directory, name
    is_bare_name = Path(name).name == name and name not in (".", "..")
    if is_bare_name and not re.fullmatch(r"\w[\w.-]*", name):
        console.print(
            f"[red]Invalid project name {escape(repr(name))}. Use letters, digits, "
            "'-', '_' and '.', starting with a letter or digit.[/red]"
        )
        console.print(
            "[dim]The name is also the directory havn creates. "
            "To put the project elsewhere, give a path or pass --dir.[/dim]"
        )
        raise typer.Exit(code=1)
    target = (Path.cwd() / name).resolve()
    project_name = target.name
    if not project_name:
        console.print(f"[red]Cannot name a project after {escape(str(target))}.[/red]")
        raise typer.Exit(code=1)
    return target, project_name


def _cd_command(path: Path | str) -> str:
    """``cd <path>``, quoted if the shell would split or expand it."""
    import os
    import shlex

    text = str(path)
    if re.fullmatch(r"[\w./\\:~-]+", text):
        return f"cd {text}"
    return f"cd {shlex.quote(text) if os.name != 'nt' else chr(34) + text + chr(34)}"


@app.command()
def init(
    name: Annotated[str, typer.Argument(help="Project name")] = "my-project",
    directory: Annotated[Optional[Path], typer.Option("--dir", "-d", help="Target directory")] = None,
    empty: Annotated[bool, typer.Option("--empty", help="Create empty project without sample data")] = False,
    backend: Annotated[str, typer.Option("--backend", help="Warehouse backend: duckdb (default) or ducklake")] = "duckdb",
    from_url: Annotated[Optional[str], typer.Option("--from", help="Fetch a remote template (.zip or .tar.gz URL, or owner/repo for GitHub)")] = None,
    force: Annotated[bool, typer.Option("--force", help="Scaffold into a non-empty directory, adding only the files that are missing (existing files are never overwritten)")] = False,
) -> None:
    """Scaffold a new data platform project.

    By default, creates a local project from built-in templates. Pass --from to
    bootstrap from a remote archive instead — useful for case studies, course
    starters, or team-shared templates.

        havn init fjordbank --from https://example.com/template.tar.gz
        havn init my-proj   --from user/repo                  # GitHub shorthand
    """
    from rich.markup import escape

    cd_line = _cd_command(directory if directory is not None else name)
    target, name = _init_target(name, directory)
    if from_url is not None:
        _init_from_remote(name=name, directory=target, url=from_url)
        return

    from havn.templates import (
        CLAUDE_MD_TEMPLATE,
        COPILOT_INSTRUCTIONS_TEMPLATE,
        CURSORRULES_TEMPLATE,
        PROJECT_YML_DUCKLAKE_TEMPLATE,
        PROJECT_YML_EMPTY_TEMPLATE,
        PROJECT_YML_TEMPLATE,
        SQLFLUFF_TEMPLATE,
        SAMPLE_BRONZE_SQL,
        SAMPLE_CONTRACTS_YML,
        SAMPLE_EXPLORE_NOTEBOOK,
        SAMPLE_EXPORT_SCRIPT,
        SAMPLE_FULL_REFRESH_JOB,
        SAMPLE_GOLD_REGIONS_SQL,
        SAMPLE_GOLD_MAGNITUDE_PY,
        SAMPLE_GOLD_SUMMARY_SQL,
        SAMPLE_GOLD_TOP_SQL,
        SAMPLE_INCREMENTAL_JOB,
        SAMPLE_INGEST_NOTEBOOK,
        SAMPLE_MACRO_GEO,
        SAMPLE_SEED_CSV,
        SAMPLE_SILVER_DAILY_SQL,
        SAMPLE_SILVER_EVENTS_SQL,
        SAMPLE_UNIT_TEST_YML,
    )

    if backend not in ("duckdb", "ducklake"):
        console.print(f"[red]Invalid backend: {backend!r}. Must be 'duckdb' or 'ducklake'.[/red]")
        raise typer.Exit(code=1)
    from havn.engine.secrets import ENV_TEMPLATE

    # A non-empty target is most likely an existing project: scaffolding over
    # it would replace project.yml, the sample models and, worst of all, .env
    # (secrets). A bare `.git` is fine (git init, then havn init .).
    if target.exists() and not target.is_dir():
        console.print(f"[red]Target {target} exists and is not a directory.[/red]")
        raise typer.Exit(code=1)
    if target.exists() and not force and any(
        p.name != ".git" for p in target.iterdir()
    ):
        console.print(f"[red]Target {target} is not empty. Refusing to overwrite.[/red]")
        console.print("[dim]Pass --force to add only the missing scaffold files.[/dim]")
        raise typer.Exit(code=1)
    target.mkdir(parents=True, exist_ok=True)

    skipped: list[str] = []

    def _write(path: Path, text: str, encoding: str = "utf-8") -> None:
        # Never overwrite: with --force the target may hold real work.
        if path.exists():
            skipped.append(path.relative_to(target).as_posix())
            return
        path.write_text(text, encoding=encoding)

    dirs = [
        "ingest", "transform/bronze", "transform/silver", "transform/gold",
        "export", "seeds", "contracts", "notebooks", "macros", "orchestration",
        "tests/unit",
    ]
    for d in dirs:
        (target / d).mkdir(parents=True, exist_ok=True)

    # Write project.yml based on backend + empty flags
    if backend == "ducklake":
        _write(
            target / "project.yml",
            PROJECT_YML_DUCKLAKE_TEMPLATE.format(
                name=_yaml_dq(name), sample="false" if empty else "true"
            ),
            encoding="utf-8",
        )
        (target / ".havn").mkdir(exist_ok=True)
        (target / ".havn" / "data").mkdir(exist_ok=True)
    elif empty:
        _write(target / "project.yml", PROJECT_YML_EMPTY_TEMPLATE.format(name=_yaml_dq(name)), encoding="utf-8")
    else:
        _write(target / "project.yml", PROJECT_YML_TEMPLATE.format(name=_yaml_dq(name)), encoding="utf-8")

    # Sample data scaffolding (skipped for --empty, regardless of backend)
    if not empty:
        _write(target / "ingest" / "earthquakes.dpnb", SAMPLE_INGEST_NOTEBOOK, encoding="utf-8")
        _write(target / "transform" / "bronze" / "earthquakes.sql", SAMPLE_BRONZE_SQL, encoding="utf-8")
        _write(target / "transform" / "silver" / "earthquake_events.sql", SAMPLE_SILVER_EVENTS_SQL, encoding="utf-8")
        _write(target / "transform" / "silver" / "earthquake_daily.sql", SAMPLE_SILVER_DAILY_SQL, encoding="utf-8")
        _write(target / "transform" / "gold" / "earthquake_summary.sql", SAMPLE_GOLD_SUMMARY_SQL, encoding="utf-8")
        _write(target / "transform" / "gold" / "top_earthquakes.sql", SAMPLE_GOLD_TOP_SQL, encoding="utf-8")
        _write(target / "transform" / "gold" / "region_risk.sql", SAMPLE_GOLD_REGIONS_SQL, encoding="utf-8")
        _write(target / "transform" / "gold" / "magnitude_frequency.py", SAMPLE_GOLD_MAGNITUDE_PY, encoding="utf-8")
        _write(target / "export" / "earthquake_report.py", SAMPLE_EXPORT_SCRIPT, encoding="utf-8")
        _write(target / "macros" / "geo.py", SAMPLE_MACRO_GEO, encoding="utf-8")
        _write(target / "seeds" / "magnitude_scale.csv", SAMPLE_SEED_CSV, encoding="utf-8")
        _write(target / "contracts" / "quality.yml", SAMPLE_CONTRACTS_YML, encoding="utf-8")
        _write(target / "tests" / "unit" / "top_earthquakes.yml", SAMPLE_UNIT_TEST_YML, encoding="utf-8")
        _write(target / "notebooks" / "explore.dpnb", SAMPLE_EXPLORE_NOTEBOOK, encoding="utf-8")
        # Starter orchestration jobs
        _write(target / "orchestration" / "full-refresh.yml", SAMPLE_FULL_REFRESH_JOB, encoding="utf-8")
        _write(target / "orchestration" / "incremental.yml", SAMPLE_INCREMENTAL_JOB, encoding="utf-8")

    # Config files (both empty and sample projects)
    _write(target / ".env", ENV_TEMPLATE, encoding="utf-8")
    from havn.engine.local_state import root_gitignore_lines

    gitignore_text = "\n".join([
        # Every environment's warehouse (warehouse.duckdb, prod.duckdb, ...).
        "*.duckdb", "*.duckdb.wal",
        "__pycache__/", "*.pyc", ".venv/", ".env", "output/", "_snapshots/",
        *root_gitignore_lines(),
        # Installed package sources are reproducible from havn_packages.lock,
        # which IS committed. Only the checkout is ignored.
        "havn_packages/",
    ]) + "\n"
    gitignore = target / ".gitignore"
    if gitignore.exists():
        # Kept, not overwritten (--force) -- but an existing .gitignore that
        # lacks .env or *.duckdb would let secrets and the warehouse be
        # committed, so the havn lines it is missing are appended.
        existing_text = read_project_text(gitignore)
        present = {line.strip() for line in existing_text.splitlines()}
        missing = [line for line in gitignore_text.splitlines() if line not in present]
        if missing:
            sep = "\n" if existing_text and not existing_text.endswith("\n") else ""
            with open(gitignore, "a", encoding="utf-8", newline="\n") as f:
                f.write(sep + "# Added by havn init\n" + "\n".join(missing) + "\n")
            console.print(f"[yellow]Added {len(missing)} havn line(s) to the existing .gitignore[/yellow]")
    else:
        _write(gitignore, gitignore_text, encoding="utf-8")
    # .havn/ holds shareable PR state. .havn/prs/ travels with the repo (commit
    # the JSON files there to share PRs with collaborators); .havn/pr-build/ is
    # a transient worktree directory and is gitignored above.
    havn_dir = target / ".havn"
    havn_dir.mkdir(parents=True, exist_ok=True)
    _write(
        havn_dir / "README.md",
        "# .havn/\n\n"
        "This directory holds havn state that is shared via git.\n\n"
        "- `prs/` — Pull request definitions (JSON). Commit and push these to\n"
        "  share PRs with your team. Each developer runs their own havn\n"
        "  locally; PR state travels with the repository.\n"
        "- `pr-build/` — Transient git worktrees used by `havn pr build`.\n"
        "  Automatically cleaned up after each build. Gitignored.\n\n"
        "Everything that holds warehouse data, such as `snapshots/`, is gitignored.\n",
        encoding="utf-8",
    )
    (havn_dir / "prs").mkdir(exist_ok=True)
    _write(havn_dir / "prs" / ".gitkeep", "", encoding="utf-8")
    _write(target / "CLAUDE.md", CLAUDE_MD_TEMPLATE.format(name=name), encoding="utf-8")
    _write(target / ".cursorrules", CURSORRULES_TEMPLATE, encoding="utf-8")
    # Seed a relaxed sqlfluff config so `havn lint` doesn't bury new
    # projects under RF03/AM05 violations on idiomatic SQL. The linter
    # auto-detects this file at lint time.
    _write(target / ".sqlfluff", SQLFLUFF_TEMPLATE, encoding="utf-8")
    (target / ".github").mkdir(parents=True, exist_ok=True)
    _write(target / ".github" / "copilot-instructions.md", COPILOT_INSTRUCTIONS_TEMPLATE, encoding="utf-8")

    console.print(f"[green]Project '{escape(name)}' created at {escape(str(target))}[/green]")
    if skipped:
        console.print(f"[yellow]Kept {len(skipped)} existing file(s):[/yellow] " + ", ".join(skipped))
    console.print()
    console.print("Structure:")
    for d in dirs:
        console.print(f"  {d}/")
    console.print()
    if empty:
        console.print("Quick start:")
        console.print(f"  {escape(cd_line)}")
        console.print("  havn connect              # connect a data source")
        console.print("  havn serve                # open web UI")
        console.print()
        console.print("[dim]AI assistant ready — CLAUDE.md included for Claude Code, Cursor, and others.[/dim]")
    else:
        console.print("Quick start:")
        console.print(f"  {escape(cd_line)}")
        console.print("  havn seed                   # load the magnitude_scale reference CSV")
        console.print("  havn jobs run full-refresh  # rebuild every model + export")
        console.print("  havn jobs run incremental   # quick re-run (only changed models)")
        console.print("  havn tables                 # see what was built")
        console.print("  havn macros                 # see Python functions usable in SQL")
        console.print("  havn serve                  # open web UI")
        console.print("  havn contracts              # check data quality")
        console.print("  havn test                   # run model unit tests")
        console.print()
        console.print(
            "[dim]Need a Python library (e.g. pandas) in your scripts? "
            "See \"Python Dependencies\" in CLAUDE.md.[/dim]"
        )


def _catalog_names(config, project_dir: Path) -> set[str] | None:
    """Lowercase ``schema.name`` of every warehouse object, or None.

    None means the catalog could not be read (no warehouse yet, or it is
    locked by another process), so the caller cannot tell a missing table
    from an unreadable one.
    """
    if not _warehouse_exists(config, project_dir):
        return None
    from havn.engine.database import open_warehouse

    try:
        conn = open_warehouse(config, project_dir, read_only=True)
    except Exception:
        return None
    try:
        rows = conn.execute(
            "SELECT lower(table_schema) || '.' || lower(table_name) "
            "FROM information_schema.tables WHERE table_catalog = current_database()"
        ).fetchall()
    except Exception:
        return None
    finally:
        conn.close()
    return {r[0] for r in rows}


def _deny_rule_warnings(config, project_dir: Path, models: list, warehouse_ready: bool) -> list[str]:
    """Warnings for ``policies.deny`` entries that no table, column or schema matches."""
    from havn.engine.seeds import discover_seeds
    from havn.engine.transform.deny import unmatched_rules

    columns: dict[str, set[str]] = {}
    schemas: set[str] = set()
    for src in config.sources:
        for t in src.tables:
            columns[f"{src.schema}.{t.name}"] = {c.name for c in t.columns}
    for seed in discover_seeds(project_dir / "seeds"):
        columns.setdefault(seed["full_name"], set())
    if warehouse_ready:
        from havn.engine.database import open_warehouse
        from havn.engine.sql_analysis import fetch_column_catalog

        try:
            conn = open_warehouse(config, project_dir, read_only=True)
        except Exception as e:
            return [f"policies.deny could not be compared with the warehouse: {e}"]
        try:
            for table, cols in fetch_column_catalog(conn).items():
                columns[table] = columns.get(table, set()) | set(cols)
            schemas = {r[0] for r in conn.execute(
                "SELECT schema_name FROM information_schema.schemata "
                "WHERE catalog_name = current_database()"
            ).fetchall()}
        finally:
            conn.close()
    schemas |= {t.rpartition(".")[0] for t in columns}
    return unmatched_rules(config.policies.deny, models, columns=columns, schemas=schemas)


@app.command()
def validate(
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
    bind: Annotated[Optional[bool], typer.Option("--bind/--no-bind", help="Resolve model SQL through the DuckDB binder (default: on when a warehouse exists)")] = None,
    schema_drift: Annotated[Optional[bool], typer.Option("--schema-drift/--no-schema-drift", help="Warn when a model's output shape has moved since its last build (default: validation.schema_drift in project.yml, off)")] = None,
) -> None:
    """Validate project structure, config, and SQL model dependencies.

    With the bind pass on (the default once a warehouse exists), every model's
    SQL is also resolved through the DuckDB binder against a throwaway shadow
    catalog. That catches wrong arity, unknown functions, operator overload
    failures and missing columns -- including columns on upstream models that
    have never been built -- and reports them with a line number.

    The bind pass also checks any `columns:` block declared in a contract
    against the schema it infers, so a contract break is reported before the
    build rather than after it. With --schema-drift, a model whose output
    shape has moved since its last build is reported too, contract or no
    contract.
    """
    from rich.markup import escape

    from havn.config import ProjectConfigError, load_project
    from havn.engine.transform import build_dag, discover_all_models

    project_dir = _resolve_project(project_dir)
    errors: list[str] = []
    warnings: list[str] = []

    # 1. Validate project.yml
    try:
        config = load_project(project_dir)
        console.print("[green]project.yml[/green] parsed successfully")
    except ProjectConfigError as e:
        console.print(f"[red]{escape(str(e))}[/red]")
        raise typer.Exit(1)
    except Exception as e:
        console.print(f"[red]project.yml[/red] failed to parse: {e}")
        raise typer.Exit(1)

    # 2. Check required directories exist
    for d in ("transform",):
        if not (project_dir / d).exists():
            warnings.append(f"Directory '{d}/' not found")

    # 3. Validate streams reference valid actions
    for name, stream in config.streams.items():
        for step in stream.steps:
            if step.action not in ("ingest", "transform", "export", "seed"):
                errors.append(f"Stream '{name}': unknown action '{step.action}'")

    # 3b. Scheduler settings: scheduler:, per-stream and per-job overlap,
    # catchup and timezone (an unknown time zone is an error, never a
    # silent fallback to local time).
    from havn.engine.scheduler import check_schedules

    sched_errors, sched_warnings = check_schedules(project_dir, config)
    errors.extend(sched_errors)
    warnings.extend(sched_warnings)

    # 4. Discover and validate SQL models
    models = discover_all_models(project_dir, config)
    model_names = {m.full_name for m in models}

    # Check for duplicate model names
    seen: dict[str, str] = {}
    for m in models:
        if m.full_name in seen:
            errors.append(f"Duplicate model: {m.full_name} (in {m.path} and {seen[m.full_name]})")
        seen[m.full_name] = str(m.path)

    # Check depends_on references
    for m in models:
        for dep in m.depends_on:
            # External deps (landing.*) are fine — only flag deps that look like
            # they should be models but aren't
            if dep in model_names:
                continue
            schema = dep.split(".")[0] if "." in dep else ""
            if schema in ("bronze", "silver", "gold"):
                warnings.append(f"Model {m.full_name}: depends on '{dep}' which is not a known model")

    # 4b. Python models: what discovery read off each file (syntax, @model
    # keys, the function's parameters), imports that would fail, and refs
    # that name neither a model nor a table. None of it runs the file.
    python_models = [m for m in models if m.is_python]
    if python_models:
        from havn.engine.transform.python_models import python_validation_errors

        catalog = _catalog_names(config, project_dir)
        py_failures = 0
        for m in python_models:
            for e in python_validation_errors(m):
                where = f"{m.full_name}:{e.line}" if e.line else m.full_name
                if e.severity == "error":
                    errors.append(f"{where}: {e.message}")
                    py_failures += 1
                else:
                    warnings.append(f"{where}: {e.message}")
            for dep in m.depends_on:
                if dep in model_names or (catalog is not None and dep in catalog):
                    continue
                if catalog is None:
                    warnings.append(
                        f"{m.full_name}: ref('{dep}') is not a model; with no "
                        "warehouse yet it cannot be checked as a table"
                    )
                else:
                    errors.append(
                        f"{m.full_name}: ref('{dep}') names no model and no table "
                        "in the warehouse"
                    )
                    py_failures += 1
        if not py_failures:
            console.print(f"[green]python[/green] {len(python_models)} Python model(s) read cleanly")

    # 4c. The @config header of each SQL model: unknown keys, materializations
    # and settings that do nothing. The same checks `havn check` runs.
    from havn.engine.transform.analysis import validate_model_config

    for e in validate_model_config(models):
        if e.severity == "error":
            errors.append(f"{e.model}: {e.message}")
        else:
            warnings.append(f"{e.model}: {e.message}")

    # 5. Check for circular dependencies
    try:
        build_dag(models)
        console.print(f"[green]DAG[/green] {len(models)} models, no circular dependencies")
    except Exception as e:
        errors.append(f"Circular dependency detected: {e}")

    # 5b. Bind pass. Needs a writable warehouse to attach its shadow catalog
    # to, so it defaults on only once one exists and stays quiet otherwise
    # rather than reporting a failure the user cannot act on.
    warehouse_ready = _warehouse_exists(config, project_dir)
    want_bind = warehouse_ready if bind is None else bind
    if want_bind and not warehouse_ready:
        warnings.append(
            "--bind needs a warehouse; run a pipeline first. Skipping the bind pass."
        )
    elif want_bind and models:
        from havn.engine.database import open_warehouse
        from havn.engine.transform.analysis import _bind_errors

        conn = open_warehouse(config, project_dir)
        try:
            bind_errors = _bind_errors(
                conn, models, project_dir, schema_drift=schema_drift
            )
        finally:
            conn.close()
        failures = 0
        for e in bind_errors:
            where = f"{e.model}:{e.line}" if e.line else (e.model or "project")
            if e.severity == "error":
                errors.append(f"{where}: {e.message}")
                failures += 1
            else:
                warnings.append(f"{where}: {e.message}")
        if not failures:
            console.print(
                f"[green]bind[/green] {len(models)} models resolved against the warehouse"
            )

    # 5b2. Deny rules that match nothing protect nothing.
    if config.policies.deny:
        warnings.extend(_deny_rule_warnings(config, project_dir, models, warehouse_ready))

    # 5c. Governance: PII reaching gold/exported tables unmasked, models whose
    # readers an inherited row policy shows nothing, untraceable lineage.
    if warehouse_ready:
        from havn.engine.database import open_warehouse
        from havn.engine.governance.report import governance_warnings

        try:
            gconn = open_warehouse(config, project_dir, read_only=True)
        except Exception:
            gconn = None
        if gconn is not None:
            try:
                for w in governance_warnings(gconn, project_dir, config, models):
                    warnings.append(f"{w.model}: {w.message}")
            finally:
                gconn.close()

    # 6. Check .env variables referenced in config
    import re
    config_lines = (project_dir / "project.yml").read_text(encoding="utf-8").splitlines() if (project_dir / "project.yml").exists() else []
    # Only check non-comment lines for env var references
    active_text = "\n".join(line for line in config_lines if not line.strip().startswith("#"))
    env_refs = set(re.findall(r"\$\{(\w+)\}", active_text))
    if env_refs:
        import os
        missing = [v for v in env_refs if not os.environ.get(v)]
        if missing:
            for v in missing:
                warnings.append(f"Environment variable ${{{v}}} referenced in project.yml but not set")

    # Report
    if warnings:
        console.print()
        for w in warnings:
            console.print(f"  [yellow]warn[/yellow]  {w}")
    if errors:
        console.print()
        for e in errors:
            console.print(f"  [red]error[/red] {e}")
        console.print()
        console.print(f"[red]Validation failed: {len(errors)} error(s), {len(warnings)} warning(s)[/red]")
        raise typer.Exit(1)
    else:
        console.print()
        console.print(f"[green]Validation passed ({len(warnings)} warning(s))[/green]")


@app.command()
def status(
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Show project health: git info, warehouse stats, last run."""
    from havn.config import load_project
    from havn.engine.backends import create_backend
    from havn.engine.database import open_warehouse

    project_dir = _resolve_project(project_dir)
    config = load_project(project_dir)

    console.print(f"[bold]havn project:[/bold] {config.name}")

    # Git info
    try:
        from havn.engine.git import current_branch, is_dirty, is_git_repo, changed_files

        if is_git_repo(project_dir):
            branch = current_branch(project_dir) or "unknown"
            console.print(f"[bold]git branch:[/bold] {branch}")
            dirty = is_dirty(project_dir)
            if dirty:
                files = changed_files(project_dir)
                console.print(f"[bold]git status:[/bold] {len(files)} files modified (uncommitted)")
                for f in files[:10]:
                    console.print(f"  [yellow]modified:[/yellow] {f}")
                if len(files) > 10:
                    console.print(f"  [dim]... and {len(files) - 10} more[/dim]")
            else:
                console.print("[bold]git status:[/bold] [green]clean[/green]")
        else:
            console.print("[dim]git: not a git repository[/dim]")
    except Exception:
        pass

    # Backend info
    backend = create_backend(config.database, project_dir=project_dir)
    st = backend.status()
    if st["backend"] == "duckdb":
        size_mb = st.get("size_bytes", 0) / (1024 * 1024)
        suffix = f" ({size_mb:,.1f} MB)" if st.get("size_bytes") else ""
        console.print(f"[bold]backend:[/bold] duckdb — {st.get('path', '?')}{suffix}")
    else:
        enc = "on" if st.get("encrypted") else "off"
        reachable = "yes" if st.get("catalog_reachable") else "no"
        snap = st.get("snapshot_count", 0)
        console.print(
            f"[bold]backend:[/bold] ducklake — "
            f"catalog={st.get('catalog', '?')}, snapshots={snap}, "
            f"encryption={enc}, reachable={reachable}"
        )
        if not st.get("healthy") and st.get("error"):
            console.print(f"  [red]error:[/red] {st['error']}")

    # Warehouse stats
    if backend.exists():
        conn = open_warehouse(config, project_dir, read_only=True)
        try:
            rows = conn.execute(
                "SELECT table_schema, table_name FROM information_schema.tables "
                "WHERE table_catalog = current_database() "
                "AND table_schema NOT IN ('information_schema', '_havn') "
                "AND table_schema NOT LIKE 'pg_%' "
                "AND table_schema NOT LIKE '__ducklake%' "
                "AND table_name NOT LIKE 'ducklake_%'"
            ).fetchall()
            total_tables = len(rows)
            total_rows = 0
            for schema, tname in rows:
                try:
                    count = conn.execute(f'SELECT COUNT(*) FROM "{schema}"."{tname}"').fetchone()[0]
                    total_rows += count
                except Exception:
                    pass
            console.print(f"[bold]warehouse:[/bold] {total_tables} tables, {total_rows:,} rows")
            _print_metadata_schema(conn)

            # Last run (skip if meta tables don't exist yet)
            try:
                last = conn.execute(
                    "SELECT run_type, target, status, started_at, duration_ms "
                    "FROM _havn.run_log WHERE status <> 'skipped' "
                    "ORDER BY started_at DESC LIMIT 1"
                ).fetchone()
            except Exception:
                last = None
            if last:
                import datetime
                run_type, run_target, run_status, started, dur = last
                status_color = "green" if run_status == "success" else "red"
                ago = ""
                if started:
                    try:
                        delta = datetime.datetime.now() - started
                        if delta.days > 0:
                            ago = f"{delta.days}d ago"
                        elif delta.seconds > 3600:
                            ago = f"{delta.seconds // 3600}h ago"
                        elif delta.seconds > 60:
                            ago = f"{delta.seconds // 60}m ago"
                        else:
                            ago = "just now"
                    except Exception:
                        ago = str(started)[:19]
                console.print(
                    f"[bold]last run:[/bold]  {run_type} {run_target} "
                    f"([{status_color}]{run_status}[/{status_color}], {ago})"
                )
        finally:
            conn.close()
    else:
        console.print("[bold]warehouse:[/bold] [yellow]not created yet[/yellow]")


def _print_metadata_schema(conn) -> None:
    """One line on the ``_havn`` schema version, read without migrating."""
    from havn.engine.migrations import migration_status

    try:
        st = migration_status(conn)
    except Exception as e:
        console.print(f"[bold]metadata schema:[/bold] [yellow]unreadable ({e})[/yellow]")
        return
    if st.newer_than_code:
        console.print(
            f"[bold]metadata schema:[/bold] [yellow]version {st.version}, newer than this havn "
            f"(knows {st.latest}); the warehouse was last opened by a newer release[/yellow]"
        )
    elif st.pending:
        names = ", ".join(f"{m.version} {m.name}" for m in st.pending)
        console.print(
            f"[bold]metadata schema:[/bold] version {st.version} of {st.latest}, "
            f"[yellow]{len(st.pending)} pending ({names})[/yellow]; "
            f"applied the next time havn opens the warehouse for writing"
        )
    else:
        console.print(f"[bold]metadata schema:[/bold] version {st.version} (up to date)")


@app.command()
def checkpoint(
    message: Annotated[Optional[str], typer.Option("--message", "-m", help="Custom commit message")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Smart git commit: stages files, auto-generates commit message from changes."""
    import subprocess

    from havn.engine.git import current_branch, is_git_repo

    project_dir = _resolve_project(project_dir)

    if not is_git_repo(project_dir):
        console.print("[red]Not a git repository. Run 'git init' first.[/red]")
        raise typer.Exit(1)

    # Check for .env in staged files and warn
    try:
        staged = subprocess.run(
            ["git", "diff", "--cached", "--name-only"],
            cwd=project_dir,
            capture_output=True,
            text=True,
        )
        if ".env" in (staged.stdout or ""):
            console.print("[yellow]Warning: .env is staged. Unstaging to prevent committing secrets.[/yellow]")
            subprocess.run(["git", "reset", "HEAD", ".env"], cwd=project_dir, capture_output=True)
    except Exception:
        pass

    # Stage everything except .env
    subprocess.run(["git", "add", "--all"], cwd=project_dir, capture_output=True)
    # Unstage .env if it got added
    subprocess.run(["git", "reset", "HEAD", ".env"], cwd=project_dir, capture_output=True, check=False)

    # Check if there's anything to commit
    result = subprocess.run(
        ["git", "diff", "--cached", "--name-only"],
        cwd=project_dir,
        capture_output=True,
        text=True,
    )
    staged_files = [f for f in (result.stdout or "").strip().split("\n") if f]
    if not staged_files:
        console.print("[yellow]No changes to commit.[/yellow]")
        return

    # Auto-generate commit message if not provided
    if not message:
        message = _generate_commit_message(staged_files)

    # Commit
    commit_result = subprocess.run(
        ["git", "commit", "-m", message],
        cwd=project_dir,
        capture_output=True,
        text=True,
    )
    if commit_result.returncode != 0:
        console.print(f"[red]Commit failed: {commit_result.stderr}[/red]")
        raise typer.Exit(1)

    branch = current_branch(project_dir) or "unknown"
    console.print(f"[green]Committed {len(staged_files)} file(s) on branch {branch}[/green]")
    console.print(f"  [dim]{message}[/dim]")


def _generate_commit_message(staged_files: list[str]) -> str:
    """Generate a commit message from staged file paths."""
    parts = []
    models_changed = []
    scripts_changed = []
    config_changed = False

    for f in staged_files:
        if f.startswith("transform/") and f.endswith(".sql"):
            # Extract model name: transform/gold/region_risk.sql -> gold.region_risk
            rel = f[len("transform/"):]
            parts_path = rel.rsplit("/", 1)
            if len(parts_path) == 2:
                schema, name = parts_path
                models_changed.append(f"{schema}.{name.replace('.sql', '')}")
            else:
                models_changed.append(rel.replace(".sql", ""))
        elif f.startswith("ingest/") or f.startswith("export/"):
            scripts_changed.append(f)
        elif f == "project.yml":
            config_changed = True

    if models_changed:
        if len(models_changed) <= 3:
            parts.append("Update " + ", ".join(models_changed))
        else:
            parts.append(f"Update {len(models_changed)} models")
    if scripts_changed:
        if len(scripts_changed) <= 3:
            parts.append("update " + ", ".join(scripts_changed))
        else:
            parts.append(f"update {len(scripts_changed)} scripts")
    if config_changed:
        parts.append("modify pipeline config")

    if parts:
        return "; ".join(parts)
    return f"Update {len(staged_files)} file(s)"


@app.command()
def context(
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Generate a project summary to paste into any AI assistant (ChatGPT, Claude, etc.)."""
    from havn.config import load_project
    from havn.engine.database import open_warehouse
    from havn.engine.transform import discover_all_models

    project_dir = _resolve_project(project_dir)
    config = load_project(project_dir)

    lines: list[str] = []
    lines.append(f"# havn project: {config.name}")
    lines.append("")
    lines.append("This is a havn data platform project. havn uses DuckDB for analytics,")
    lines.append("plain SQL for transforms, and Python for ingest/export scripts.")
    lines.append("")

    # Project config summary
    lines.append("## Configuration (project.yml)")
    lines.append(f"- Database: {config.database.path}")
    if config.connections:
        lines.append(f"- Connections: {', '.join(config.connections.keys())}")
    if config.streams:
        for name, s in config.streams.items():
            desc = f" — {s.description}" if s.description else ""
            sched = f" (schedule: {s.schedule})" if s.schedule else ""
            lines.append(f"- Stream '{name}'{desc}{sched}")
    lines.append("")

    # SQL models
    models = discover_all_models(project_dir, config)
    if models:
        lines.append("## SQL Models")
        for m in models:
            deps = f" (depends on: {', '.join(m.depends_on)})" if m.depends_on else ""
            lines.append(f"- {m.full_name} [{m.materialized}]{deps}")
        lines.append("")

    # Ingest/export scripts
    for script_type in ("ingest", "export"):
        script_dir = project_dir / script_type
        if script_dir.exists():
            py_files = list(script_dir.glob("*.py"))
            nb_files = list(script_dir.glob("*.dpnb"))
            scripts = sorted(f.name for f in py_files + nb_files if not f.name.startswith("_"))
            if scripts:
                lines.append(f"## {script_type.title()} Scripts")
                for s in scripts:
                    lines.append(f"- {script_type}/{s}")
                lines.append("")

    # Warehouse tables
    if _warehouse_exists(config, project_dir):
        conn = open_warehouse(config, project_dir, read_only=True)
        try:
            rows = conn.execute(
                """
                SELECT table_schema, table_name, table_type
                FROM information_schema.tables
                WHERE table_catalog = current_database()
                  AND table_schema NOT IN ('information_schema', '_havn')
                ORDER BY table_schema, table_name
                """
            ).fetchall()
            if rows:
                lines.append("## Warehouse Tables")
                for schema, name, ttype in rows:
                    lines.append(f"- {schema}.{name} ({ttype.lower()})")
                lines.append("")

            # Recent history (skip if meta tables don't exist yet)
            try:
                history_rows = conn.execute(
                    """
                    SELECT run_type, target, status, started_at, error
                    FROM _havn.run_log
                    WHERE status <> 'skipped'
                    ORDER BY started_at DESC
                    LIMIT 10
                    """
                ).fetchall()
                if history_rows:
                    lines.append("## Recent Run History")
                    for rtype, target, rstatus, started, error in history_rows:
                        ts = str(started)[:19] if started else ""
                        err = f" — {error}" if error else ""
                        lines.append(f"- [{rstatus}] {rtype}: {target} ({ts}){err}")
                    lines.append("")
            except Exception:
                pass  # no run history yet
        finally:
            conn.close()

    lines.append("## Available Commands")
    lines.append("- havn transform — build SQL models in dependency order")
    lines.append("- havn transform --force — force rebuild all")
    lines.append("- havn run <script> — run an ingest or export script")
    lines.append("- havn jobs run <name> — run a job (full-refresh, incremental, etc.)")
    lines.append("- havn query \"<sql>\" — run ad-hoc SQL queries")
    lines.append("- havn tables — list warehouse tables")
    lines.append("- havn lint — lint SQL files")
    lines.append("- havn history — show run log")
    lines.append("- havn serve — start the web UI")
    lines.append("")
    lines.append("## How to Help Me")
    lines.append("I'm working on this havn data platform project. You can help me by:")
    lines.append("- Writing SQL transform files (put them in transform/bronze/, silver/, or gold/)")
    lines.append("- Writing Python ingest scripts (put them in ingest/, `db` connection is pre-injected)")
    lines.append("- Debugging failed pipeline runs")
    lines.append("- Writing queries to analyze data in the warehouse")
    lines.append("- Adding new data sources or exports")

    output = "\n".join(lines)
    # Plain text: a status such as [success] or a materialization such as
    # [table] is not markup and must reach the reader.
    console.print(output, markup=False, highlight=False)
    console.print()
    console.print("[dim]---[/dim]")
    console.print("[dim]Copy the text above and paste it into any AI assistant.[/dim]")
    console.print("[dim]Then ask your question about this project.[/dim]")


def _backup_via_server(
    project_dir: Path, db_path: Path, locked: Exception,
    *, output: Path | None, verify: bool, note: str,
) -> dict:
    """Have the running ``havn serve`` back up the warehouse it holds open.

    Exits with status 1, saying what to do, when that is not possible.
    """
    import json
    import os
    import urllib.error
    import urllib.request

    from rich.markup import escape

    from havn.cli.query import _pid_alive
    from havn.engine.backup import BackupError, move_backup
    from havn.engine.server_client import error_message
    from havn.textio import read_project_text

    def fail(message: str) -> typer.Exit:
        console.print(f"[red]Backup failed:[/red] {escape(message)}", soft_wrap=True)
        console.print("No backup was made.")
        return typer.Exit(1)

    info_path = project_dir / ".havn" / "serve.json"
    try:
        info = json.loads(read_project_text(info_path))
        host, port = info.get("host") or "127.0.0.1", int(info.get("port", 3000))
        pid = info.get("pid")
    except Exception:
        raise fail(str(locked))
    if pid is not None and not _pid_alive(int(pid)):
        raise fail(str(locked))

    headers = {"Content-Type": "application/json"}
    token = os.environ.get("HAVN_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    elif info.get("auth"):
        raise fail(
            "havn serve is running with authentication and has the warehouse open. Set HAVN_TOKEN "
            "to an API token of an editor or admin so it can take the backup, or stop it and retry."
        )
    # The server answers on loopback when it listens on every address.
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1" if host != "::" else "::1"
    label = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    request = urllib.request.Request(
        f"http://{label}/api/backup",
        data=json.dumps({"note": note, "verify": verify, "db_path": str(db_path.resolve())}).encode("utf-8"),
        headers=headers, method="POST",
    )
    # Never through a proxy from the environment: this is the server on this
    # machine. The copy takes as long as the warehouse is large.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=6 * 3600) as resp:
            entry = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            detail = error_message(e.read().decode("utf-8"), 0)
        except Exception:
            detail = str(e)
        if e.code in (401, 403):
            detail += ". HAVN_TOKEN must be an API token of an editor or admin"
        raise fail(f"the running havn server at {label} refused: {detail}")
    except (OSError, ValueError) as e:
        raise fail(
            f"the warehouse is in use, and the havn server at {label} that "
            f"{info_path} names did not answer ({e}). Stop the process that has it open and retry."
        )
    if entry.get("tables_counted") is None:
        # A server from before backups were consistent: it copied the file
        # without what was still in the write-ahead log.
        console.print(
            "[red]Backup failed:[/red] the running havn server is an older version whose backups can "
            "miss recent data. Restart it, then retry."
        )
        raise typer.Exit(1)
    console.print(f"[dim](taken by the server at {escape(label)})[/dim]")
    if output is not None:
        try:
            entry = move_backup(project_dir, entry, output)
        except BackupError as e:
            console.print(f"[red]{escape(str(e))}[/red]")
            raise typer.Exit(1)
    return entry


@app.command()
def backup(
    output: Annotated[Optional[Path], typer.Option("--output", "-o", help="Backup file path (default: _backups/)")] = None,
    no_verify: Annotated[bool, typer.Option("--no-verify", help="Skip integrity verification")] = False,
    note: Annotated[str, typer.Option("--note", "-n", help="Note to attach to this backup")] = "",
    keep: Annotated[Optional[int], typer.Option("--keep", min=1, help="Keep only the N most recent backups (at least 1)")] = None,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Create a verified backup of the warehouse database.

    Copies the database as of one moment, compares the rows of every table in
    the copy with the warehouse, and records the backup in
    _backups/manifest.json with those counts and a SHA-256 checksum.

    A running havn serve has the warehouse open, so it takes the backup itself
    (set HAVN_TOKEN when it runs with --auth). When no consistent backup can
    be made, the command says why and exits with status 1.
    """
    from rich.markup import escape

    from havn.engine.backup import BackupError, WarehouseLockedError, cleanup_backups, create_backup

    project_dir = _resolve_project(project_dir)
    from havn.config import load_project

    config = load_project(project_dir)
    if config.database.backend != "duckdb":
        console.print(
            f"[red]havn backup only supports the 'duckdb' backend "
            f"(current: '{config.database.backend}'). "
            f"For DuckLake, use `havn migrate --to duckdb` to produce a portable file.[/red]"
        )
        raise typer.Exit(1)
    if not _warehouse_exists(config, project_dir):
        console.print("[red]No warehouse database found. Nothing to backup.[/red]")
        raise typer.Exit(1)

    db_path = project_dir / config.database.path
    try:
        entry = create_backup(
            project_dir, db_path,
            output=output,
            verify=not no_verify,
            note=note,
        )
    except WarehouseLockedError as e:
        entry = _backup_via_server(
            project_dir, db_path, e, output=output, verify=not no_verify, note=note,
        )
    except BackupError as e:
        console.print(f"[red]Backup failed: {escape(str(e))}[/red]")
        raise typer.Exit(1)

    size_mb = entry["size_bytes"] / (1024 * 1024)
    verified = "[green]verified[/green]" if entry["verified"] else "[yellow]not verified[/yellow]"
    console.print(f"[green]Backup created:[/green] {entry['path']} ({size_mb:.1f} MB, {verified})")
    console.print(f"  SHA-256: {entry['sha256'][:16]}...")

    if keep is not None:
        removed = cleanup_backups(project_dir, keep=keep)
        if removed:
            console.print(f"  Cleaned up {len(removed)} old backup(s)")


@app.command(name="backup-restore")
def backup_restore(
    backup_path: Annotated[Path, typer.Argument(help="Path to the backup file")],
    no_verify: Annotated[bool, typer.Option("--no-verify", help="Skip integrity verification before restore")] = False,
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Restore the warehouse database from a backup.

    Verifies the backup's integrity before restoring.  Removes stale WAL files.
    """
    from rich.markup import escape

    from havn.engine.backup import BackupError, restore_backup

    project_dir = _resolve_project(project_dir)
    from havn.config import load_project

    config = load_project(project_dir)
    if config.database.backend != "duckdb":
        console.print(
            f"[red]havn backup-restore only supports the 'duckdb' backend "
            f"(current: '{config.database.backend}').[/red]"
        )
        raise typer.Exit(1)

    if not backup_path.exists():
        console.print(f"[red]Restore failed: Backup file not found: {backup_path}[/red]")
        raise typer.Exit(1)

    # Verify before announcing the overwrite, so a bad backup is refused
    # without a line saying the warehouse is about to be replaced.
    if not no_verify:
        from havn.engine.backup import verify_backup

        check = verify_backup(backup_path, project_dir=project_dir)
        if not check.get("valid"):
            console.print(
                f"[red]Restore failed: Backup failed verification: "
                f"{escape(str(check.get('error', 'unknown error')))}[/red]"
            )
            raise typer.Exit(1)

    db_path = project_dir / config.database.path
    if db_path.exists():
        console.print(f"[yellow]Overwriting existing database: {db_path}[/yellow]")

    try:
        result = restore_backup(
            project_dir, db_path, backup_path,
            verify=False,
        )
    except BackupError as e:
        console.print(f"[red]Restore failed: {e}[/red]")
        raise typer.Exit(1)

    size_mb = result["size_bytes"] / (1024 * 1024)
    console.print(f"[green]Database restored from {backup_path} ({size_mb:.1f} MB)[/green]")


@app.command(name="backup-list")
def backup_list(
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory")] = None,
) -> None:
    """List all tracked backups."""
    from havn.engine.backup import list_backups

    project_dir = _resolve_project(project_dir)
    entries = list_backups(project_dir)

    if not entries:
        console.print("[dim]No backups found.[/dim]")
        return

    from rich.table import Table

    table = Table(title="Backups")
    table.add_column("#", style="dim")
    table.add_column("Timestamp")
    table.add_column("File")
    table.add_column("Size")
    table.add_column("Verified")
    table.add_column("Exists")
    table.add_column("Note")

    for i, entry in enumerate(reversed(entries), 1):
        size_mb = entry.get("size_bytes", 0) / (1024 * 1024)
        if entry.get("checksum_match") is False:
            verified = "[red]checksum mismatch[/red]"
        elif entry.get("verified"):
            verified = "[green]yes[/green]"
        else:
            verified = "[yellow]no[/yellow]"
        exists = "[green]yes[/green]" if entry.get("exists") else "[red]missing[/red]"
        ts = entry.get("timestamp", "")[:19]
        table.add_row(
            str(i), ts, entry.get("filename", "?"),
            f"{size_mb:.1f} MB", verified, exists,
            entry.get("note", ""),
        )

    console.print(table)


@app.command(name="backup-verify")
def backup_verify(
    backup_path: Annotated[Path, typer.Argument(help="Path to the backup file to verify")],
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory whose manifest records the backup's checksum")] = None,
) -> None:
    """Verify a backup file's integrity and show its contents.

    A backup recorded in the manifest must also still match its SHA-256.
    """
    from havn.engine.backup import BackupError, verify_backup

    if project_dir is None:
        # Best effort: the project around the cwd holds the manifest, but a
        # loose backup file can be verified from anywhere.
        cwd = Path.cwd()
        for candidate in (cwd, *cwd.parents):
            if (candidate / "project.yml").exists():
                project_dir = candidate
                break
    try:
        result = verify_backup(backup_path, project_dir=project_dir)
    except BackupError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)

    if result.get("valid"):
        console.print(f"[green]Backup is valid:[/green] {backup_path}")
        size_mb = result.get("size_bytes", 0) / (1024 * 1024)
        console.print(f"  Size: {size_mb:.1f} MB")
        match = result.get("checksum_match")
        note = " (matches manifest)" if match else " (not in manifest)" if match is None else ""
        console.print(f"  SHA-256: {result['sha256'][:16]}...{note}")
        console.print(f"  Schemas: {', '.join(result.get('schemas', []))}")
        console.print(f"  Tables: {result.get('table_count', 0)}")
    else:
        console.print(f"[red]Backup is INVALID:[/red] {backup_path}")
        if "error" in result:
            console.print(f"  Error: {result['error']}")
        raise typer.Exit(1)


@app.command()
def clear(
    project_dir: Annotated[Optional[Path], typer.Option("--project", "-p", help="Project directory (default: current dir)")] = None,
) -> None:
    """Clear sample project files and start fresh with an empty project."""
    import shutil

    from havn.config import load_project

    project_dir = _resolve_project(project_dir)
    config = load_project(project_dir)

    if not config.sample:
        console.print("[red]This is not a sample project (no sample: true in project.yml).[/red]")
        raise typer.Exit(1)

    from havn.templates import files_beside_the_sample, name_a_few

    own = files_beside_the_sample(project_dir)
    mine = f", {len(own)} file{'s' if len(own) != 1 else ''} of your own ({name_a_few(own)})" if own else ""
    confirm = typer.confirm(f"This will delete all sample files{mine} and the warehouse database. Continue?")
    if not confirm:
        raise typer.Abort()

    # Delete warehouse database
    if config.database.backend == "duckdb":
        db_path = project_dir / config.database.path
        if db_path.exists():
            db_path.unlink()
            console.print(f"  Deleted {config.database.path}")
        wal_path = Path(str(db_path) + ".wal")
        if wal_path.exists():
            wal_path.unlink()
    else:
        # DuckLake: remove catalog and data_path (if local)
        catalog = config.database.catalog or ""
        if catalog and not catalog.startswith(("postgres:", "s3://")):
            cp = project_dir / catalog if not Path(catalog).is_absolute() else Path(catalog)
            if cp.exists():
                cp.unlink()
                console.print(f"  Deleted {catalog}")
            wp = Path(str(cp) + ".wal")
            if wp.exists():
                wp.unlink()
        data_path = config.database.data_path or ""
        if data_path and not data_path.startswith("s3://"):
            dp = project_dir / data_path if not Path(data_path).is_absolute() else Path(data_path)
            if dp.exists():
                shutil.rmtree(dp)
                console.print(f"  Deleted {data_path}")

    # Delete snapshot/rewind data
    for meta_dir in [".havn", "_snapshots", "output"]:
        meta_path = project_dir / meta_dir
        if meta_path.exists():
            shutil.rmtree(meta_path)

    # Clear content directories (keep the dirs, delete contents)
    for subdir in ["ingest", "transform", "export", "macros", "seeds", "contracts", "notebooks"]:
        dir_path = project_dir / subdir
        if dir_path.exists():
            shutil.rmtree(dir_path)
            dir_path.mkdir(parents=True, exist_ok=True)
            console.print(f"  Cleared {subdir}/")

    # Recreate transform subdirectories
    for layer in ["bronze", "silver", "gold"]:
        (project_dir / "transform" / layer).mkdir(parents=True, exist_ok=True)

    # Rewrite project.yml: remove sample flag and sample-specific config
    _rewrite_project_yml_clean(project_dir, config.name)

    console.print()
    console.print("[green]Sample project cleared. You're starting fresh.[/green]")
    console.print()
    console.print("Next steps:")
    console.print("  havn connect              # connect a data source")
    console.print("  havn serve                # open web UI")


def _rewrite_project_yml_clean(project_dir: Path, name: str) -> None:
    """Rewrite project.yml without sample flag and sample-specific content."""
    from havn.templates import PROJECT_YML_EMPTY_TEMPLATE

    (project_dir / "project.yml").write_text(PROJECT_YML_EMPTY_TEMPLATE.format(name=_yaml_dq(name)), encoding="utf-8")
    console.print("  Updated project.yml")
