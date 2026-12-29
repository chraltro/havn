"""Exports: the scripts in ``export/``, a preview of what one would produce, and the files it made.

An export is an ordinary Python script. It reads the warehouse through ``db`` and writes its files
into ``out``, the folder ``output/<script name>/`` of the project. ``preview`` tells it whether the
run is a preview, so that it sends something elsewhere only when it is not.

:func:`preview` runs a script without leaving anything behind: in a process of its own that opens
no connection, with every file it writes kept in a scratch folder, and with what it does to the
warehouse rolled back. What it returns is what the script would have made: each file with its
first rows, and what it printed.
"""

from __future__ import annotations

import ast
import json
import logging
import re
import shutil
import tempfile
import threading
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

logger = logging.getLogger("havn.exports")

PREVIEW_ROWS = 20
PREVIEW_COLUMNS = 40
PREVIEW_FILES = 20
MAX_ABOVE = 30
PREVIEW_TIMEOUT = 120.0
MAX_CELL = 200
MAX_OUTPUT = 4000
MAX_SCRIPT = 60_000
#: A name an export can have: what the file is called, without ``.py``.
NAME = re.compile(r"[a-z][a-z0-9_]{0,59}")
_TABLES = (".csv", ".tsv", ".xlsx")
#: Files that are looked at, not read as rows: how each is shown.
VIEWS = {".pdf": "pdf", ".png": "image", ".jpg": "image", ".jpeg": "image", ".gif": "image", ".webp": "image",
         ".svg": "image", ".html": "page", ".htm": "page"}
MEDIA = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
         ".webp": "image/webp", ".svg": "image/svg+xml", ".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8"}
MAX_VIEW_BYTES = 25_000_000
PDF_PAGES_SHOWN = 3
KEPT_HOURS = 24
_TOKEN = re.compile(r"[A-Za-z0-9_-]{16,64}")


class ExportError(ValueError):
    """The script cannot be an export. The message is for the person who wrote or asked for it."""


def check_script(source: str) -> None:
    """Refuse a script that is too long or is not Python."""
    if len(source) > MAX_SCRIPT:
        raise ExportError(f"The script is longer than {MAX_SCRIPT} characters")
    try:
        ast.parse(source)
    except SyntaxError as e:
        raise ExportError(f"The script is not valid Python: {e.msg} (line {e.lineno})") from e


def company_name(project_dir: Path | None) -> str:
    """Whose numbers an export is of: what its script is given as ``company``."""
    from havn.config import load_project
    from havn.engine.wizard.flows.new_report import report_company

    if project_dir is None:
        return ""
    try:
        return report_company(Path(project_dir), load_project(Path(project_dir)).name)
    except Exception as e:  # noqa: BLE001 - a name is no reason to stop an export
        logger.info("The company of an export is not known: %s", type(e).__name__)
        return Path(project_dir).name


def script_path(project_dir: Path, name: str) -> Path:
    if not NAME.fullmatch(name or ""):
        raise KeyError(name)
    return Path(project_dir) / "export" / f"{name}.py"


def save_script(conn, project_dir: Path, name: str, source: str, *, user: str, detail: str | None = None) -> Path:
    """Write ``export/<name>.py`` and record who did. The file is put in place whole, never half written."""
    import os

    from havn.engine.audit import log_audit

    check_script(source)
    path = script_path(project_dir, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f".{path.name}.partial")
    partial.write_text(source, encoding="utf-8")
    os.replace(partial, path)
    log_audit(conn, user, "file_edit", f"export/{name}.py", detail)
    return path


def remove(conn, project_dir: Path, name: str, *, user: str) -> None:
    """Remove the script and the files its runs made."""
    import shutil

    from havn.engine.audit import log_audit

    path = script_path(project_dir, name)
    path.unlink(missing_ok=True)
    shutil.rmtree(Path(project_dir) / "output" / name, ignore_errors=True)
    log_audit(conn, user, "file_delete", f"export/{name}.py")


def preview(conn, path: Path, source: str | None = None, *, run_as=None, project_dir: Path,
            timeout: float = PREVIEW_TIMEOUT) -> dict:
    """What ``path`` (or ``source`` in its place) would produce, without producing it.

    Returns ``{ok, error, output, files, notes, duration_ms}``. ``files`` are the files written, by
    their place in the project, each with its columns, first rows and number of rows where it is a
    table. A PDF, a picture or a web page is kept for a day so that it can be looked at
    (:func:`kept_file`), and has ``view``: how it is shown and where it is kept. A script that
    fails still returns the files it had written by then.
    """
    from havn.engine.governance.python_host import GovernedPythonError, run_governed_script
    from havn.textio import read_project_text
    from havn.engine.runner import apart_viewer, governed_viewer
    from havn.engine.secrets import mask_output

    source = read_project_text(path) if source is None else source
    check_script(source)
    project_dir = Path(project_dir).resolve()
    viewer = governed_viewer(conn, run_as, project_dir, page=True) or apart_viewer(run_as)
    scratch = Path(tempfile.mkdtemp(prefix="havn-preview-")).resolve()
    out = scratch / "output" / Path(path).stem
    try:
        try:
            outcome = run_governed_script(
                conn, Path(path), source, viewer, project_dir=project_dir, timeout=timeout, idle_timeout=0,
                out_dir=out, preview=True, scratch=scratch,
            )
        except GovernedPythonError as e:
            return {"ok": False, "error": str(e), "output": "", "files": [], "notes": [], "duration_ms": 0}
        found = sorted(p for p in scratch.rglob("*") if p.is_file())[:PREVIEW_FILES]
        files = [describe(f, f.relative_to(scratch).as_posix()) for f in found]
        _keep(project_dir, scratch, found, files, _owner(run_as))
        error = None
        if outcome.status == "timeout":
            error = f"The preview was stopped after {int(timeout)} seconds"
        elif outcome.status != "success":
            error = outcome.error or "The script failed"
        said = "\n".join(line for line in (outcome.log_output or "").splitlines() if not line.startswith("havn: on this platform"))
        output = mask_output(said, project_dir).replace(str(scratch), "").strip()
        return {
            "ok": outcome.status == "success",
            "error": mask_output(error, project_dir).replace(str(scratch), "") if error else None,
            "output": output[-MAX_OUTPUT:],
            "files": files,
            "notes": [n.replace(str(scratch), "") for n in outcome.extra.get("notes") or []],
            "duration_ms": int(outcome.elapsed * 1000),
        }
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _owner(run_as) -> str:
    return str((run_as.get("username") if isinstance(run_as, dict) else None) or "local")


def _kept_dir(project_dir: Path) -> Path:
    return Path(project_dir) / ".havn" / "export-previews"


def _keep(project_dir: Path, scratch: Path, found: list[Path], files: list[dict], owner: str) -> None:
    """Copy the files that are looked at out of the scratch folder, for the person who made the preview."""
    import secrets
    import time

    root = _kept_dir(project_dir)
    if root.is_dir():
        for old in root.iterdir():
            if old.is_dir() and time.time() - old.stat().st_mtime > KEPT_HOURS * 3600:
                shutil.rmtree(old, ignore_errors=True)
    seen = [(f, d) for f, d in zip(found, files) if f.suffix.lower() in VIEWS and f.stat().st_size <= MAX_VIEW_BYTES]
    if not seen:
        return
    token = secrets.token_urlsafe(18)
    folder = root / token
    for n, (f, d) in enumerate(seen):
        kept = folder / f"{n}{f.suffix.lower()}"
        kept.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, kept)
        d["view"] = {"kind": VIEWS[f.suffix.lower()], "token": token, "file": kept.name}
        if f.suffix.lower() == ".pdf":
            d["view"]["pages"] = _pdf_pages(kept)
    (folder / "owner.json").write_text(json.dumps({"user": owner}), encoding="utf-8")


def _pdf_pages(pdf: Path) -> list[str]:
    """Pictures of the first pages, where the machine can draw them. A phone shows a picture; many show no PDF in a page."""
    import subprocess

    tool = shutil.which("pdftoppm")
    if not tool:
        return []
    try:
        subprocess.run([tool, "-r", "110", "-png", "-f", "1", "-l", str(PDF_PAGES_SHOWN), str(pdf), str(pdf.with_suffix(""))],
                       check=True, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return []
    return sorted(p.name for p in pdf.parent.glob(f"{pdf.stem}-*.png"))


_DRAWING = threading.Lock()


def pdf_pages(project_dir: Path, pdf: Path) -> list[Path]:
    """Pictures of the first pages of a PDF in the project, drawn once per version of the file. Empty where none can be drawn."""
    import hashlib

    if pdf.suffix.lower() != ".pdf" or pdf.stat().st_size > MAX_VIEW_BYTES:
        return []
    stat = pdf.stat()
    folder = _kept_dir(project_dir) / "pages" / hashlib.sha1(f"{pdf}|{stat.st_mtime_ns}|{stat.st_size}".encode()).hexdigest()[:24]
    with _DRAWING:
        if not folder.is_dir():
            folder.mkdir(parents=True)
            shutil.copyfile(pdf, folder / "p.pdf")
            _pdf_pages(folder / "p.pdf")
    return sorted(folder.glob("p-*.png"))


def kept_file(project_dir: Path, token: str, file: str, user: str) -> Path:
    """A file kept from a preview, for the person who made the preview. KeyError for anyone and anything else."""
    if not _TOKEN.fullmatch(token or "") or not re.fullmatch(r"[0-9]+(-[0-9]+)?\.[a-z]{3,4}", file or ""):
        raise KeyError(file)
    folder = _kept_dir(project_dir) / token
    try:
        owner = json.loads((folder / "owner.json").read_text(encoding="utf-8")).get("user")
    except (OSError, ValueError):
        raise KeyError(token) from None
    path = folder / file
    if owner != user or not path.is_file():
        raise KeyError(file)
    return path


def describe(path: Path, name: str | None = None) -> dict:
    """One file an export wrote: its name and size, and its first rows when it is a table."""
    out: dict[str, Any] = {"name": name or path.name, "size": path.stat().st_size, "kind": path.suffix.lower().lstrip(".") or "file"}
    try:
        if path.suffix.lower() in _TABLES:
            out.update(_table(path))
        elif path.suffix.lower() == ".pdf":
            out["page_count"] = len(re.findall(rb"/Type\s*/Page\b", path.read_bytes())) or None
        elif path.suffix.lower() in (".txt", ".json", ".jsonl", ".ndjson", ".xml", ".md"):
            out["text"] = path.read_text(encoding="utf-8", errors="replace")[:MAX_OUTPUT]
        elif path.suffix.lower() == ".parquet":
            out.update(_parquet(path))
    except Exception as e:  # noqa: BLE001 - a file that cannot be shown is still a file the export made
        out["unreadable"] = f"{type(e).__name__}: {e}"[:200]
    return out


def _table(path: Path) -> dict:
    from havn.connectors.spreadsheet_reader import read_sheets

    sheets = read_sheets(path)
    first = sheets[0]
    above, rows = _over(first)
    columns = [str(c) if c is not None else "" for c in rows[0]][:PREVIEW_COLUMNS] if rows else []
    body = [[_shown(v) for v in (list(r) + [None] * len(columns))[:len(columns)]] for r in rows[1:PREVIEW_ROWS + 1]]
    out: dict[str, Any] = {"columns": columns, "rows": body, "row_count": max(len(rows) - 1, 0), **({"above": above} if above else {})}
    if len(sheets) > 1:
        out["sheets"] = [{"name": s.sheet, "row_count": max(len(_over(s)[1]) - 1, 0)} for s in sheets]
        out["sheet"] = first.sheet
    return out


def _over(sheet) -> tuple[list[str], list]:
    """The lines of text over a table, such as whose numbers they are, and the table under the empty row after them."""
    rows, numbers = sheet.rows, sheet.numbers
    lines: list[str] = []
    for i, row in enumerate(rows[:MAX_ABOVE]):
        if lines and numbers[i] > numbers[i - 1] + 1:
            return lines, rows[i:]
        filled = [c for c in row if c not in (None, "")]
        if len(filled) != 1 or not isinstance(filled[0], str):
            break
        lines.append(filled[0][:MAX_CELL])
    return [], rows


def _parquet(path: Path) -> dict:
    import pyarrow.parquet as pq

    f = pq.ParquetFile(str(path))
    head = f.read_row_group(0).slice(0, PREVIEW_ROWS) if f.num_row_groups else None
    columns = list(f.schema_arrow.names)[:PREVIEW_COLUMNS]
    rows = [[_shown(r.get(c)) for c in columns] for r in (head.to_pylist() if head is not None else [])]
    return {"columns": columns, "rows": rows, "row_count": f.metadata.num_rows}


def _shown(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="minutes") if (value.hour or value.minute) else value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)[:MAX_CELL]


# ---------------------------------------------------------------------------
# What there is
# ---------------------------------------------------------------------------


def about(source: str) -> dict:
    """The title and the description a script gives itself in its first comment or docstring."""
    title, lines = "", []
    try:
        doc = ast.get_docstring(ast.parse(source)) or ""
    except SyntaxError:
        doc = ""
    if not doc:
        for line in source.splitlines():
            s = line.strip()
            if s.startswith("#") and "@havn" not in s:
                lines.append(s.lstrip("# ").rstrip())
            elif s and not s.startswith("#"):
                break
        doc = "\n".join(lines)
    parts = [p.strip() for p in doc.strip().split("\n\n", 1)]
    title = parts[0].replace("\n", " ").strip().rstrip(".") if parts and parts[0] else ""
    return {"title": title[:120], "description": (parts[1] if len(parts) > 1 else "").strip()[:1000]}


def output_files(project_dir: Path, name: str) -> list[dict]:
    """The files in ``output/<name>/``, newest first."""
    folder = Path(project_dir) / "output" / name
    if not folder.is_dir():
        return []
    found = [p for p in folder.rglob("*") if p.is_file()]
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return [{"name": p.relative_to(folder).as_posix(), "size": p.stat().st_size,
             "made_at": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")}
            for p in found[:200]]


def output_file(project_dir: Path, name: str, file: str) -> Path:
    """The path of one of an export's files. KeyError for anything that is not one."""
    if not NAME.fullmatch(name or ""):
        raise KeyError(name)
    folder = (Path(project_dir) / "output" / name).resolve()
    path = (folder / file).resolve()
    if not path.is_relative_to(folder) or not path.is_file():
        raise KeyError(file)
    return path


def last_runs(conn, names: list[str]) -> dict[str, dict]:
    """The latest run of each script in ``names`` (file names), from the run log."""
    if not names or conn is None:
        return {}
    try:
        rows = conn.execute(
            "SELECT target, status, started_at, duration_ms, error FROM _havn.run_log "
            "WHERE run_type = 'export' QUALIFY row_number() OVER (PARTITION BY target ORDER BY started_at DESC) = 1"
        ).fetchall()
    except Exception:  # noqa: BLE001 - a project that has not run anything has no log
        return {}
    wanted = set(names)
    return {r[0]: {"status": r[1], "at": _moment(r[2]), "duration_ms": r[3], "error": r[4]} for r in rows if r[0] in wanted}


def _moment(value) -> str:
    """A time from the run log with its zone: the log keeps the server's local time without one."""
    if not isinstance(value, datetime):
        return str(value)
    return (value.astimezone() if value.tzinfo is None else value).isoformat(timespec="seconds")


def list_exports(project_dir: Path, conn=None) -> list[dict]:
    """Every script in ``export/``, whoever made it and wherever."""
    from havn.textio import read_project_text

    folder = Path(project_dir) / "export"
    scripts = sorted(p for p in folder.glob("*.py") if not p.name.startswith("_")) if folder.is_dir() else []
    runs = last_runs(conn, [p.name for p in scripts])
    out = []
    for p in scripts:
        try:
            source = read_project_text(p)
        except OSError:
            continue
        told = about(source)
        out.append({
            "name": p.stem, "path": f"export/{p.name}", "title": told["title"] or p.stem.replace("_", " ").capitalize(),
            "description": told["description"], "last_run": runs.get(p.name),
            "files": output_files(project_dir, p.stem),
            "uses_out": re.search(r"\bout\b", source) is not None,
        })
    return out


def as_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)
