"""A small PostgreSQL client for the endpoint's tests: just enough of the protocol to drive it.

Not a driver. It sends what a test tells it to and hands back what the server
answered, message by message, so a test can check the conversation itself.
"""

from __future__ import annotations

import socket
import struct

SSL_REQUEST = 80877103
CANCEL_REQUEST = 80877102


class ServerError(Exception):
    """An ErrorResponse: ``sqlstate``, ``message`` and ``severity`` as the server sent them."""

    def __init__(self, fields: dict[str, str]):
        super().__init__(f"{fields.get('C')}: {fields.get('M')}")
        self.fields = fields
        self.sqlstate = fields.get("C", "")
        self.message = fields.get("M", "")
        self.severity = fields.get("S", "")


class Closed(Exception):
    """The server closed the connection."""


def _error_fields(body: bytes) -> dict[str, str]:
    fields = {}
    for part in body.split(b"\x00"):
        if part:
            fields[chr(part[0])] = part[1:].decode("utf-8", "replace")
    return fields


class Result:
    """What one statement produced."""

    def __init__(self) -> None:
        self.columns: list[str] = []
        self.oids: list[int] = []
        self.typmods: list[int] = []
        self.formats: list[int] = []
        self.rows: list[list[bytes | None]] = []
        self.tag: str | None = None
        self.suspended = False
        self.empty = False

    @property
    def text(self) -> list[list[str | None]]:
        return [[None if cell is None else cell.decode("utf-8") for cell in row] for row in self.rows]


class PgClient:
    def __init__(self, port: int, user: str = "ola", password: str | None = "viewer-password-1",
                 *, database: str = "havn", host: str = "127.0.0.1", ssl_context=None,
                 options: dict[str, str] | None = None, prelude: bytes = b"", connect: bool = True,
                 protocol: int = 196608, timeout: float = 20.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self._buffer = b""
        self.parameters: dict[str, str] = {}
        self.pid = 0
        self.secret = 0
        self.status = ""
        self._host, self._port = host, port
        if prelude:
            self.sock.sendall(prelude)
        if ssl_context is not None:
            self.sock.sendall(struct.pack(">ii", 8, SSL_REQUEST))
            answer = self._read(1)
            if answer != b"S":
                raise AssertionError(f"server answered {answer!r} to the TLS request")
            self.sock = ssl_context.wrap_socket(self.sock, server_hostname="localhost")
        if connect:
            self.startup(user, password, database, options or {}, protocol)

    # -- bytes -------------------------------------------------------------

    def _read(self, n: int) -> bytes:
        while len(self._buffer) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise Closed()
            self._buffer += chunk
        data, self._buffer = self._buffer[:n], self._buffer[n:]
        return data

    def read_message(self) -> tuple[bytes, bytes]:
        kind = self._read(1)
        length = struct.unpack(">i", self._read(4))[0]
        return kind, self._read(length - 4)

    def send(self, kind: bytes, body: bytes = b"") -> None:
        self.sock.sendall(kind + struct.pack(">i", len(body) + 4) + body)

    def close(self) -> None:
        try:
            self.send(b"X")
        except OSError:
            pass
        self.sock.close()

    def __enter__(self) -> "PgClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- start -------------------------------------------------------------

    def startup(self, user: str, password: str | None, database: str = "havn",
                options: dict[str, str] | None = None, protocol: int = 196608) -> None:
        pairs = {"user": user, "database": database, **(options or {})}
        body = struct.pack(">i", protocol) + b"".join(
            k.encode() + b"\x00" + v.encode() + b"\x00" for k, v in pairs.items()) + b"\x00"
        self.sock.sendall(struct.pack(">i", len(body) + 4) + body)
        while True:
            kind, data = self.read_message()
            if kind == b"R":
                code = struct.unpack(">i", data[:4])[0]
                if code == 3:
                    self.send(b"p", (password or "").encode() + b"\x00")
                elif code != 0:
                    raise AssertionError(f"unexpected authentication request {code}")
            elif kind == b"S":
                name, value = data.split(b"\x00")[:2]
                self.parameters[name.decode()] = value.decode()
            elif kind == b"K":
                self.pid, self.secret = struct.unpack(">ii", data)
            elif kind == b"v":
                self.negotiated = struct.unpack(">i", data[:4])[0]
            elif kind == b"E":
                raise ServerError(_error_fields(data))
            elif kind == b"Z":
                self.status = data.decode()
                return

    def cancel(self) -> None:
        """Ask the server, on a connection of its own, to stop what this one is running."""
        with socket.create_connection((self._host, self._port), timeout=5) as other:
            other.sendall(struct.pack(">iiii", 16, CANCEL_REQUEST, self.pid, self.secret))

    # -- reading answers ---------------------------------------------------

    def collect(self) -> tuple[list[Result], list[ServerError], list[bytes]]:
        """Read up to ReadyForQuery: the results, the errors, and the message types in order."""
        results: list[Result] = []
        errors: list[ServerError] = []
        seen: list[bytes] = []
        current = Result()
        while True:
            kind, data = self.read_message()
            seen.append(kind)
            if kind == b"T":
                count = struct.unpack(">h", data[:2])[0]
                at = 2
                for _ in range(count):
                    end = data.index(b"\x00", at)
                    current.columns.append(data[at:end].decode())
                    _table, _column, oid, _size, typmod, code = struct.unpack(">ihihih", data[end + 1:end + 19])
                    current.oids.append(oid)
                    current.typmods.append(typmod)
                    current.formats.append(code)
                    at = end + 19
            elif kind == b"D":
                count = struct.unpack(">h", data[:2])[0]
                at, row = 2, []
                for _ in range(count):
                    size = struct.unpack(">i", data[at:at + 4])[0]
                    at += 4
                    if size < 0:
                        row.append(None)
                    else:
                        row.append(data[at:at + size])
                        at += size
                current.rows.append(row)
            elif kind == b"C":
                current.tag = data.rstrip(b"\x00").decode()
                results.append(current)
                current = Result()
            elif kind == b"s":
                current.suspended = True
                results.append(current)
                current = Result()
            elif kind == b"I":
                current.empty = True
                results.append(current)
                current = Result()
            elif kind == b"E":
                errors.append(ServerError(_error_fields(data)))
            elif kind == b"S":
                name, value = data.split(b"\x00")[:2]
                self.parameters[name.decode()] = value.decode()
            elif kind == b"t":
                count = struct.unpack(">h", data[:2])[0]
                self.parameter_oids = list(struct.unpack(f">{count}i", data[2:2 + 4 * count]))
            elif kind == b"Z":
                self.status = data.decode()
                if current.columns:
                    # Described, not run.
                    results.append(current)
                return results, errors, seen

    def query(self, sql: str) -> list[Result]:
        """The simple query flow. Raises the first error after reading to ReadyForQuery."""
        self.send(b"Q", sql.encode() + b"\x00")
        results, errors, _ = self.collect()
        if errors:
            raise errors[0]
        return results

    def rows(self, sql: str) -> list[list[str | None]]:
        return self.query(sql)[-1].text

    # -- extended flow -----------------------------------------------------

    def parse(self, sql: str, name: str = "", oids: list[int] | None = None) -> None:
        oids = oids or []
        self.send(b"P", name.encode() + b"\x00" + sql.encode() + b"\x00"
                  + struct.pack(">h", len(oids)) + b"".join(struct.pack(">i", o) for o in oids))

    def bind(self, params: list[bytes | None] | None = None, *, portal: str = "", statement: str = "",
             param_formats: list[int] | None = None, result_formats: list[int] | None = None) -> None:
        params = params or []
        param_formats = param_formats or []
        result_formats = result_formats or []
        body = portal.encode() + b"\x00" + statement.encode() + b"\x00"
        body += struct.pack(">h", len(param_formats)) + b"".join(struct.pack(">h", f) for f in param_formats)
        body += struct.pack(">h", len(params))
        for value in params:
            body += struct.pack(">i", -1) if value is None else struct.pack(">i", len(value)) + value
        body += struct.pack(">h", len(result_formats)) + b"".join(struct.pack(">h", f) for f in result_formats)
        self.send(b"B", body)

    def describe(self, kind: str = "S", name: str = "") -> None:
        self.send(b"D", kind.encode() + name.encode() + b"\x00")

    def execute(self, portal: str = "", limit: int = 0) -> None:
        self.send(b"E", portal.encode() + b"\x00" + struct.pack(">i", limit))

    def close_object(self, kind: str = "S", name: str = "") -> None:
        self.send(b"C", kind.encode() + name.encode() + b"\x00")

    def sync(self) -> tuple[list[Result], list[ServerError], list[bytes]]:
        self.send(b"S")
        return self.collect()

    def flush(self) -> None:
        self.send(b"H")

    def prepared(self, sql: str, params: list[bytes | None] | None = None, *, oids: list[int] | None = None,
                 param_formats: list[int] | None = None, result_formats: list[int] | None = None) -> Result:
        """Parse, Bind, Describe, Execute and Sync one statement. Raises on an error."""
        self.parse(sql, oids=oids)
        self.bind(params, param_formats=param_formats, result_formats=result_formats)
        self.describe("P")
        self.execute()
        results, errors, _ = self.sync()
        if errors:
            raise errors[0]
        return results[-1]
