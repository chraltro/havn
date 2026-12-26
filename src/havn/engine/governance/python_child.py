"""Bootstrap of a governed Python process. Run by path; never imports havn.

A script or notebook run by a user that masking or row policies apply to runs
here, in a process of its own, instead of in the server. Its ``db`` is a
proxy: every statement goes to the server over an authenticated local
socket, and the server runs it governed for that user (masked, row-filtered,
refused where governance cannot follow). Nothing in this process holds a
DuckDB connection, so there is nothing to reach through.

Defence in depth inside the process (an audit hook, PEP 578):

* opening the warehouse file, its WAL, ``.havn/`` (Pipeline Rewind
  snapshots) or ``_backups/`` through Python's file APIs raises;
* importing ``duckdb`` (which could open those files natively) raises;
* starting processes and calling into native code through ``ctypes`` raise.

Native file readers (pyarrow, polars, fastparquet) never raise an audit
event, so their entry points are wrapped to check paths too. What it cannot
stop is native code reading a path through some other entry point. On Windows the server holds the live warehouse and its WAL
locked, so those cannot be opened by any other process; the bootstrap checks
that before running user code and reports the result to the server.

Wire format: every message is one JSON frame, optionally followed by binary
frames (Arrow IPC streams) the header announces. Nothing is pickled: the
server must never unpickle what this process sends.
"""

from __future__ import annotations

import ast
import builtins
import io
import json
import os
import sys
import traceback

# ---------------------------------------------------------------------------
# Wire
# ---------------------------------------------------------------------------


class _Channel:
    def __init__(self, conn) -> None:
        self.conn = conn

    def send(self, header: dict, blobs: list[bytes] | None = None) -> None:
        blobs = blobs or []
        header = dict(header, blobs=len(blobs))
        self.conn.send_bytes(json.dumps(header, default=str).encode("utf-8"))
        for blob in blobs:
            self.conn.send_bytes(blob)

    def recv(self) -> tuple[dict, list[bytes]]:
        header = json.loads(self.conn.recv_bytes().decode("utf-8"))
        blobs = [self.conn.recv_bytes() for _ in range(int(header.get("blobs", 0)))]
        return header, blobs

    def request(self, header: dict, blobs: list[bytes] | None = None) -> tuple[dict, list[bytes]]:
        self.send(header, blobs)
        reply, data = self.recv()
        if reply.get("op") == "error":
            raise GovernedError(reply.get("message", "governed request failed"))
        return reply, data


class GovernedError(Exception):
    """A statement the server refused or that failed there."""


# ---------------------------------------------------------------------------
# Arrow helpers
# ---------------------------------------------------------------------------


def _to_arrow(obj):
    import pyarrow as pa

    if isinstance(obj, pa.Table):
        return obj
    if isinstance(obj, pa.RecordBatch):
        return pa.Table.from_batches([obj])
    if hasattr(obj, "read_all") and isinstance(obj, pa.RecordBatchReader):
        return obj.read_all()
    mod = type(obj).__module__.split(".")[0]
    if mod == "pandas":
        return pa.Table.from_pandas(obj, preserve_index=False)
    if mod == "polars":
        return obj.to_arrow()
    if hasattr(obj, "__arrow_c_stream__"):
        return pa.table(obj)
    return None


def _ipc(table) -> bytes:
    import pyarrow as pa

    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table)
    return sink.getvalue().to_pybytes()


def _from_ipc(blob: bytes):
    import pyarrow as pa

    return pa.ipc.open_stream(pa.py_buffer(blob)).read_all()


def _frame_candidates(sql: str) -> set[str]:
    import re

    names = set()
    for m in re.finditer(r"\b(?:from|join)\s+([A-Za-z_][A-Za-z0-9_]*)\b(?!\s*[.(])", sql, re.IGNORECASE):
        names.add(m.group(1))
    return names


# ---------------------------------------------------------------------------
# The db proxy
# ---------------------------------------------------------------------------


class _Result:
    def __init__(self, columns, types, table, rowcount=-1) -> None:
        self.columns = columns
        self.types = types
        self.table = table
        self.rowcount = rowcount
        self._rows = None
        self._pos = 0

    def rows(self):
        if self._rows is None:
            if self.table is None:
                self._rows = []
            else:
                cols = [c.to_pylist() for c in self.table.columns]
                self._rows = list(zip(*cols)) if cols else []
        return self._rows


class GovernedRelation:
    """What ``db.sql(...)`` returns: the SQL, run when its results are asked for."""

    def __init__(self, db: "GovernedDB", sql: str, params=None) -> None:
        self._db = db
        self._sql = sql
        self._params = params
        self._result: _Result | None = None

    def _run(self) -> _Result:
        if self._result is None:
            self._result = self._db._execute(self._sql, self._params, depth=3)
        return self._result

    def fetchall(self):
        return list(self._run().rows())

    def fetchone(self):
        rows = self._run().rows()
        return rows[0] if rows else None

    def fetchmany(self, size: int = 1):
        return list(self._run().rows()[:size])

    def df(self):
        t = self._run().table
        return t.to_pandas() if t is not None else None

    fetchdf = df
    to_df = df

    def arrow(self):
        return self._run().table

    fetch_arrow_table = arrow
    to_arrow_table = arrow

    def pl(self):
        import polars as pl

        return pl.from_arrow(self._run().table)

    def fetchnumpy(self):
        t = self._run().table
        return {name: col.to_numpy() for name, col in zip(t.column_names, t.columns)} if t is not None else {}

    @property
    def columns(self):
        return list(self._run().columns)

    @property
    def types(self):
        return list(self._run().types)

    @property
    def description(self):
        r = self._run()
        return [(c, t, None, None, None, None, None) for c, t in zip(r.columns, r.types)]

    @property
    def shape(self):
        r = self._run()
        return (len(r.rows()), len(r.columns))

    def __len__(self):
        return len(self._run().rows())

    def show(self, *args, **kwargs):
        t = self._run().table
        print(t.to_pandas().to_string() if t is not None else "")

    def create(self, table_name: str) -> None:
        self._db._execute(f"CREATE TABLE {table_name} AS {self._sql}", self._params, depth=3)

    def create_view(self, view_name: str, replace: bool = True) -> None:
        verb = "CREATE OR REPLACE VIEW" if replace else "CREATE VIEW"
        self._db._execute(f"{verb} {view_name} AS {self._sql}", self._params, depth=3)

    def insert_into(self, table_name: str) -> None:
        self._db._execute(f"INSERT INTO {table_name} {self._sql}", self._params, depth=3)

    def to_table(self, table_name: str) -> None:
        self.create(table_name)

    def __repr__(self) -> str:
        return f"<GovernedRelation {self._sql[:60]!r}>"


class GovernedDB:
    """The ``db`` a governed script sees. Every call goes to the server."""

    __slots__ = ("_channel", "_last")

    def __init__(self, channel: _Channel) -> None:
        object.__setattr__(self, "_channel", channel)
        object.__setattr__(self, "_last", None)

    # -- plumbing ----------------------------------------------------------

    def _frames(self, sql: str, depth: int) -> tuple[list[str], list[bytes]]:
        """DataFrames the SQL names, from the calling code's scope.

        DuckDB finds ``SELECT * FROM df`` by looking for ``df`` in the
        caller's frame (a replacement scan). The server cannot see this
        process's frames, so the proxy looks them up here and ships them
        along as Arrow.
        """
        names = _frame_candidates(sql)
        if not names:
            return [], []
        frame = sys._getframe(1)
        while frame is not None and frame.f_code.co_filename == __file__:
            frame = frame.f_back
        if frame is None:
            return [], []
        found_names: list[str] = []
        blobs: list[bytes] = []
        for name in sorted(names):
            obj = frame.f_locals.get(name, frame.f_globals.get(name))
            if obj is None or isinstance(obj, (str, int, float, bytes)):
                continue
            try:
                table = _to_arrow(obj)
            except Exception:
                table = None
            if table is None:
                continue
            found_names.append(name)
            blobs.append(_ipc(table))
        return found_names, blobs

    def _execute(self, sql, params=None, depth: int = 2) -> _Result:
        if not isinstance(sql, str):
            raise TypeError("SQL must be a string")
        names, blobs = self._frames(sql, depth + 1)
        if params is not None and not isinstance(params, (list, tuple, dict)):
            raise TypeError("parameters must be a list, tuple or dict")
        reply, data = self._channel.request(
            {"op": "execute", "sql": sql, "params": list(params) if isinstance(params, tuple) else params,
             "frames": names},
            blobs,
        )
        table = _from_ipc(data[0]) if data else None
        return _Result(reply.get("columns", []), reply.get("types", []), table, reply.get("rowcount", -1))

    # -- DuckDB connection API ---------------------------------------------

    def execute(self, query, parameters=None):
        object.__setattr__(self, "_last", self._execute(query, parameters))
        return self

    def executemany(self, query, parameters=None):
        for params in parameters or []:
            object.__setattr__(self, "_last", self._execute(query, params))
        return self

    def sql(self, query, params=None, **_kwargs):
        head = query.lstrip().split(None, 1)[0].lower() if query.strip() else ""
        if head in ("select", "with", "from", "values", "table", "pivot", "unpivot",
                    "summarize", "describe", "show", "explain", "("):
            return GovernedRelation(self, query, params)
        self._execute(query, params)
        return None

    query = sql

    def table(self, name):
        return GovernedRelation(self, f"SELECT * FROM {name}")

    view = table

    def values(self, *rows):
        raise GovernedError("db.values() is not available in governed scripts")

    def register(self, name, obj):
        table = _to_arrow(obj)
        if table is None:
            raise TypeError("db.register() takes a pandas/polars DataFrame or an Arrow table")
        self._channel.request({"op": "register", "name": str(name)}, [_ipc(table)])
        return self

    def unregister(self, name):
        self._channel.request({"op": "unregister", "name": str(name)})
        return self

    def from_df(self, df):
        import uuid

        name = f"df_{uuid.uuid4().hex[:10]}"
        self.register(name, df)
        return GovernedRelation(self, f"SELECT * FROM {name}")

    from_arrow = from_df

    def _reader(self, func: str, path, kwargs) -> GovernedRelation:
        def lit(v):
            if isinstance(v, bool):
                return "true" if v else "false"
            if isinstance(v, (int, float)):
                return repr(v)
            return "'" + str(v).replace("'", "''") + "'"

        if isinstance(path, (list, tuple)):
            target = "[" + ", ".join(lit(p) for p in path) + "]"
        else:
            target = lit(os.fspath(path))
        opts = "".join(f", {k} = {lit(v)}" for k, v in kwargs.items())
        return GovernedRelation(self, f"SELECT * FROM {func}({target}{opts})")

    def read_csv(self, path, **kwargs):
        return self._reader("read_csv", path, kwargs)

    read_csv_auto = read_csv

    def read_parquet(self, path, **kwargs):
        return self._reader("read_parquet", path, kwargs)

    from_parquet = read_parquet

    def read_json(self, path, **kwargs):
        return self._reader("read_json", path, kwargs)

    def install_extension(self, name, **_kwargs):
        self._execute(f"INSTALL {name}")

    def load_extension(self, name):
        self._execute(f"LOAD {name}")

    def begin(self):
        return self.execute("BEGIN TRANSACTION")

    def commit(self):
        return self.execute("COMMIT")

    def rollback(self):
        return self.execute("ROLLBACK")

    def cursor(self):
        return self

    def duplicate(self):
        return self

    def close(self):
        return None

    def interrupt(self):
        return None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    # -- results of the last execute ----------------------------------------

    def _need(self) -> _Result:
        last = object.__getattribute__(self, "_last")
        if last is None:
            raise GovernedError("No open result set")
        return last

    def fetchall(self):
        r = self._need()
        rows = r.rows()[r._pos:]
        r._pos = len(r.rows())
        return list(rows)

    def fetchone(self):
        r = self._need()
        rows = r.rows()
        if r._pos >= len(rows):
            return None
        r._pos += 1
        return rows[r._pos - 1]

    def fetchmany(self, size: int = 1):
        r = self._need()
        rows = r.rows()[r._pos:r._pos + size]
        r._pos += len(rows)
        return list(rows)

    def fetchdf(self, *args, **kwargs):
        t = self._need().table
        return t.to_pandas() if t is not None else None

    df = fetchdf
    fetch_df = fetchdf

    def fetch_arrow_table(self, *args, **kwargs):
        return self._need().table

    arrow = fetch_arrow_table

    def pl(self):
        import polars as pl

        return pl.from_arrow(self._need().table)

    def fetchnumpy(self):
        t = self._need().table
        return {name: col.to_numpy() for name, col in zip(t.column_names, t.columns)} if t is not None else {}

    @property
    def description(self):
        last = object.__getattribute__(self, "_last")
        if last is None or not last.columns:
            return None
        return [(c, t, None, None, None, None, None) for c, t in zip(last.columns, last.types)]

    @property
    def rowcount(self):
        last = object.__getattribute__(self, "_last")
        return -1 if last is None else last.rowcount

    def __getattr__(self, name):
        raise AttributeError(
            f"db.{name} is not available in a governed script: db is a governed "
            "proxy that sends SQL to the server (masking and row policies apply)."
        )

    def __setattr__(self, name, value):
        raise AttributeError("The governed db proxy cannot be modified")

    def __repr__(self) -> str:
        return "<havn governed db>"


# ---------------------------------------------------------------------------
# Guards
# ---------------------------------------------------------------------------

_BLOCKED_MODULES = frozenset({"duckdb", "_duckdb", "ctypes", "_ctypes", "cffi", "_cffi_backend"})
_BLOCKED_EVENT_PREFIXES = (
    "ctypes.", "subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn",
    "os.startfile", "os.fork", "os.forkpty", "os.link", "os.symlink", "_winapi.CreateProcess",
    "_posixsubprocess", "pty.spawn", "winreg.",
)
_PROTECTED_SUFFIXES = (".duckdb", ".duckdb.wal", ".ddb", ".wal")


class _ModuleBlocker:
    """A meta-path finder refusing modules that could reach the warehouse natively."""

    @staticmethod
    def find_spec(name, path=None, target=None):
        if name.split(".")[0] in _BLOCKED_MODULES:
            raise ImportError(
                f"import {name} is not available in a governed script; use db, which "
                "applies masking and row policies"
            )
        return None


# Native readers that open files without Python's open() (so the audit hook
# never sees them): their path arguments are checked at the Python boundary.
# Module -> function names; classes are wrapped at construction.
_NATIVE_READERS: dict[str, tuple[str, ...]] = {
    "pyarrow": ("memory_map", "create_memory_map", "OSFile", "input_stream", "output_stream"),
    "pyarrow.parquet": ("read_table", "read_pandas", "ParquetFile", "ParquetDataset", "read_schema", "read_metadata"),
    "pyarrow.dataset": ("dataset", "parquet_dataset", "FileSystemDataset"),
    "pyarrow.feather": ("read_table", "read_feather"),
    "pyarrow.orc": ("read_table", "ORCFile"),
    "pyarrow.csv": ("read_csv", "open_csv"),
    "pyarrow.json": ("read_json",),
    "pyarrow.ipc": ("open_file", "open_stream", "RecordBatchFileReader", "RecordBatchStreamReader"),
    "pyarrow.fs": ("LocalFileSystem",),
    "polars": ("read_parquet", "scan_parquet", "read_ipc", "scan_ipc", "read_csv", "scan_csv",
               "read_ndjson", "scan_ndjson", "read_avro", "read_delta", "scan_delta", "read_database_uri"),
    "fastparquet": ("ParquetFile",),
}
_PATH_KWARGS = ("source", "path", "paths", "file", "where", "filename", "path_or_paths", "uri")


class _PathReaders:
    """Wrap known native file readers so they refuse protected paths.

    Installed on sys.meta_path after the module blocker: wraps a module's
    readers as soon as it is imported. Native code reading paths through any
    other entry point is not covered (see the module docstring).
    """

    check = staticmethod(lambda path: False)

    def _paths(self, args, kwargs, offset=0):
        values = list(args[offset:offset + 1]) + [kwargs[k] for k in _PATH_KWARGS if k in kwargs]
        for v in values:
            if isinstance(v, (list, tuple)):
                yield from (x for x in v if isinstance(x, (str, bytes, os.PathLike)))
            elif isinstance(v, (str, bytes, os.PathLike)):
                yield v

    def _wrap(self, fn, qualname, offset=0):
        readers = self

        def guarded(*args, **kwargs):
            for p in readers._paths(args, kwargs, offset):
                if readers.check(p):
                    raise PermissionError(
                        f"{qualname}({p!r}): that path is part of the warehouse and cannot be "
                        "read from a governed script; query it through db"
                    )
            return fn(*args, **kwargs)

        guarded.__wrapped__ = fn
        guarded.__name__ = getattr(fn, "__name__", qualname)
        return guarded

    def wrap_module(self, module) -> None:
        name = getattr(module, "__name__", None)
        names = _NATIVE_READERS.get(name or "")
        if not names or getattr(module, "__havn_guarded__", False):
            return
        for attr in names:
            fn = getattr(module, attr, None)
            if isinstance(fn, type):
                # Replace the class's __init__, not the class: isinstance()
                # checks inside the library must keep working. Extension
                # types refuse the assignment and stay unguarded.
                try:
                    fn.__init__ = self._wrap(fn.__init__, f"{name}.{attr}", offset=1)
                except (AttributeError, TypeError):
                    pass
            elif callable(fn):
                try:
                    setattr(module, attr, self._wrap(fn, f"{name}.{attr}"))
                except (AttributeError, TypeError):
                    pass
        try:
            module.__havn_guarded__ = True
        except (AttributeError, TypeError):
            pass

    def find_spec(self, name, path=None, target=None):
        if name not in _NATIVE_READERS:
            return None
        import importlib.abc

        for finder in sys.meta_path:
            if finder is self or finder is _ModuleBlocker or not hasattr(finder, "find_spec"):
                continue
            spec = finder.find_spec(name, path, target)
            if spec is None:
                continue
            loader = spec.loader
            if loader is not None and hasattr(loader, "exec_module"):
                original = loader.exec_module
                readers = self

                class _Loader(importlib.abc.Loader):
                    def create_module(self, spec_):
                        return loader.create_module(spec_) if hasattr(loader, "create_module") else None

                    def exec_module(self, module):
                        original(module)
                        readers.wrap_module(module)

                spec.loader = _Loader()
            return spec
        return None


_path_readers = _PathReaders()


def _install_guards(protected: list[str]) -> None:
    norm_roots = [os.path.normcase(os.path.abspath(p)) for p in protected]

    def _is_protected(path) -> bool:
        if isinstance(path, int):
            return False
        try:
            raw = os.fsdecode(path)
        except TypeError:
            return False
        full = os.path.normcase(os.path.abspath(raw))
        try:
            real = os.path.normcase(os.path.realpath(raw))
        except (OSError, ValueError):
            real = full
        for candidate in (full, real):
            low = candidate.lower()
            if low.endswith(_PROTECTED_SUFFIXES):
                return True
            for root in norm_roots:
                if candidate == root or candidate.startswith(root + os.sep):
                    return True
        return False

    def hook(event, args):
        if event == "open":
            if args and _is_protected(args[0]):
                raise PermissionError(f"{args[0]!r} is part of the warehouse and cannot be opened from a governed script")
            return
        if event in ("os.rename", "os.replace", "shutil.copyfile", "shutil.copytree", "shutil.move", "os.truncate", "os.remove"):
            if any(_is_protected(a) for a in args[:2] if isinstance(a, (str, bytes, os.PathLike))):
                raise PermissionError("Warehouse files cannot be touched from a governed script")
            return
        if event == "import":
            if args and str(args[0]).split(".")[0] in _BLOCKED_MODULES:
                raise ImportError(f"import {args[0]} is not available in a governed script; use db")
            return
        if event.startswith(_BLOCKED_EVENT_PREFIXES):
            raise PermissionError(f"{event} is not available in a governed script")

    def _refuses(path) -> bool:
        # A protected path, or a directory that contains one (a recursive
        # dataset scan of the project root would reach .havn/ snapshots).
        if _is_protected(path):
            return True
        try:
            raw = os.fsdecode(path)
        except TypeError:
            return False
        if not os.path.isdir(raw):
            return False
        full = os.path.normcase(os.path.abspath(raw)).rstrip(os.sep) + os.sep
        return any(root.startswith(full) for root in norm_roots)

    _path_readers.check = _refuses

    for mod in list(sys.modules):
        if mod.split(".")[0] in ("duckdb", "_duckdb"):
            del sys.modules[mod]
    for mod in list(sys.modules):
        _path_readers.wrap_module(sys.modules.get(mod))
    sys.meta_path.insert(0, _ModuleBlocker)
    sys.meta_path.insert(1, _path_readers)
    sys.addaudithook(hook)


def _check_isolation(warehouse: str | None) -> bool:
    """True when this process cannot read the warehouse file at the OS level."""
    if not warehouse or not os.path.exists(warehouse):
        return True
    try:
        fd = os.open(warehouse, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except OSError:
        return True
    try:
        os.read(fd, 16)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


# ---------------------------------------------------------------------------
# Running code
# ---------------------------------------------------------------------------


def _format_value(value) -> dict:
    """A cell's last expression as a notebook output."""
    table = None
    if isinstance(value, GovernedRelation):
        table = value.arrow()
    elif isinstance(value, GovernedDB):
        table = value.fetch_arrow_table() if object.__getattribute__(value, "_last") is not None else None
    elif type(value).__module__.split(".")[0] in ("pandas", "pyarrow", "polars"):
        try:
            table = _to_arrow(value)
        except Exception:
            table = None
    if table is not None:
        limit = 500
        rows = [list(r.values()) for r in table.slice(0, limit).to_pylist()]
        return {
            "type": "table",
            "columns": list(table.column_names),
            "rows": [[_serialize(v) for v in row] for row in rows],
            "displayed_rows": len(rows),
            "truncated": table.num_rows > limit,
        }
    return {"type": "text", "text": repr(value)}


def _serialize(value):
    if value is None or isinstance(value, (int, float, str, bool)):
        return value
    return str(value)


def _run_cell(source: str, namespace: dict) -> dict:
    outputs: list[dict] = []
    out, err = io.StringIO(), io.StringIO()
    saved = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = out, err
    try:
        tree = ast.parse(source)
        last = None
        if tree.body and isinstance(tree.body[-1], ast.Expr):
            expr = tree.body.pop()
            if tree.body:
                exec(compile(tree, "<cell>", "exec"), namespace)
            last = eval(compile(ast.Expression(expr.value), "<cell>", "eval"), namespace)
        else:
            exec(compile(tree, "<cell>", "exec"), namespace)
        if last is not None:
            outputs.append(_format_value(last))
    except BaseException as e:  # noqa: BLE001 - a cell's failure is its output
        if isinstance(e, SystemExit) and e.code in (None, 0):
            pass
        else:
            outputs.append({"type": "error", "text": traceback.format_exc()})
    finally:
        sys.stdout, sys.stderr = saved
    if out.getvalue():
        outputs.insert(0, {"type": "text", "text": out.getvalue()})
    if err.getvalue():
        outputs.append({"type": "text", "text": err.getvalue()})
    return {"outputs": outputs}


_NETWORK_EVENTS = ("socket.connect", "socket.sendto", "socket.sendmsg", "socket.getaddrinfo",
                   "socket.gethostbyname", "socket.gethostbyaddr")
_CHANGES_FILES = ("os.remove", "os.rename", "os.rmdir", "os.truncate", "shutil.rmtree", "shutil.move")


def _begin_preview(project: str, scratch: str) -> None:
    """From here on this process changes nothing outside ``scratch``.

    No new connection is opened (the one to the server is open already and stays). A file opened
    for writing in the project is opened at the same place under ``scratch`` instead, and read
    from there afterwards. What cannot be moved that way (a file removed or renamed, one opened
    below Python's ``open``) is refused.
    """
    import io

    project = os.path.realpath(project)
    scratch = os.path.realpath(scratch)

    def inside(path, root) -> str | None:
        """``path`` relative to ``root`` when it is in it."""
        try:
            full = os.path.realpath(os.fsdecode(path))
        except (TypeError, ValueError):
            return None
        if full == root or full.startswith(root + os.sep):
            return os.path.relpath(full, root)
        return None

    def moved(path) -> str | None:
        """Where a file of the project is during the preview, or None for a file that is not the project's."""
        if isinstance(path, int) or inside(path, scratch) is not None:
            return None
        rel = inside(path, project)
        return os.path.join(scratch, rel) if rel not in (None, ".") else None

    real_open = builtins.open

    def opened(file, mode="r", *args, **kwargs):
        target = moved(file) if isinstance(file, (str, bytes, os.PathLike)) else None
        if target is not None:
            if any(c in str(mode) for c in "wax+"):
                os.makedirs(os.path.dirname(target), exist_ok=True)
                if any(c in str(mode) for c in "a+") and "w" not in str(mode) and not os.path.exists(target):
                    try:
                        with real_open(file, "rb") as src, real_open(target, "wb") as dst:
                            dst.write(src.read())
                    except OSError:
                        pass
                file = target
            elif os.path.exists(target):
                file = target
        return real_open(file, mode, *args, **kwargs)

    builtins.open = io.open = opened
    writes = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND

    def hook(event, args):
        if event in _NETWORK_EVENTS:
            raise PermissionError(
                "The network is closed while an export is previewed. Send only when preview is false, "
                "and print what would be sent."
            )
        if event == "open" and args and len(args) > 2:
            mode, flags = args[1], args[2]
            writing = any(c in mode for c in "wax+") if isinstance(mode, str) else bool((flags or 0) & writes)
            if writing and moved(args[0]) is not None:
                raise PermissionError("A preview changes no file of the project. Write files under out.")
        elif event in _CHANGES_FILES:
            if any(moved(a) is not None for a in args[:2] if isinstance(a, (str, bytes, os.PathLike))):
                raise PermissionError("A preview changes no file of the project. Write files under out.")

    sys.addaudithook(hook)


def _run_script(path: str, source: str, db: GovernedDB, out: str | None = None, preview: bool | None = None,
                scratch: str | None = None, project: str | None = None) -> dict:
    namespace = {"db": db, "__file__": path, "__name__": os.path.splitext(os.path.basename(path))[0],
                 "__builtins__": builtins}
    if out:
        import pathlib

        os.makedirs(out, exist_ok=True)
        namespace["out"] = pathlib.Path(out)
    if preview is not None:
        namespace["preview"] = bool(preview)
    if scratch:
        _begin_preview(project or os.getcwd(), scratch)
    try:
        import pandas as pd

        namespace["pd"] = pd
    except Exception:
        pass
    try:
        code = compile(source, path, "exec")
        tree = ast.parse(source)
        legacy = any(isinstance(n, ast.FunctionDef) and n.name == "run" for n in tree.body)
        exec(code, namespace)
        if legacy and callable(namespace.get("run")):
            namespace["run"](db)
        return {"ok": True}
    except SystemExit as e:
        if e.code in (None, 0):
            return {"ok": True}
        return {"ok": False, "error": f"SystemExit({e.code})", "traceback": traceback.format_exc()}
    except BaseException as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "traceback": traceback.format_exc()}


def main() -> int:
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != here]
    hello = json.loads(sys.stdin.readline())
    try:
        sys.stdin.close()
    except Exception:
        pass
    sys.stdin = io.StringIO("")
    if hello.get("cwd"):
        os.chdir(hello["cwd"])
    from multiprocessing.connection import Client

    conn = Client((hello["host"], int(hello["port"])), authkey=bytes.fromhex(hello["authkey"]))
    channel = _Channel(conn)
    isolated = _check_isolation(hello.get("warehouse"))
    for name in hello.get("preload", []):
        try:
            __import__(name)
        except Exception:
            pass
    _install_guards(list(hello.get("protected", [])))
    del hello
    channel.send({"op": "hello", "isolated": isolated, "pid": os.getpid()})
    db = GovernedDB(channel)
    namespace: dict = {"db": db, "__name__": "__notebook__", "__builtins__": builtins}
    try:
        import pandas as pd

        namespace["pd"] = pd
    except Exception:
        pass
    while True:
        try:
            msg, _blobs = channel.recv()
        except (EOFError, OSError):
            return 0
        op = msg.get("op")
        if op == "run_script":
            result = _run_script(msg["path"], msg["source"], db, msg.get("out"), msg.get("preview"),
                                 msg.get("scratch"), msg.get("project"))
            sys.stdout.flush()
            sys.stderr.flush()
            channel.send({"op": "done", **result})
        elif op == "run_cell":
            result = _run_cell(msg["source"], namespace)
            channel.send({"op": "done", **result})
        elif op == "reset":
            namespace.clear()
            namespace.update({"db": db, "__name__": "__notebook__", "__builtins__": builtins})
            channel.send({"op": "done"})
        elif op == "shutdown":
            channel.send({"op": "done"})
            return 0


if __name__ == "__main__":
    sys.exit(main())
