"""Calling an address somebody typed in, without reaching what stands beside the server.

The name is looked up once and the connection goes to the address that was
found, so it cannot become another one in between. A redirect is not followed.
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
from urllib.parse import urlsplit


class OutgoingError(ValueError):
    """The address is not called, or did not answer."""


def _addresses(host: str, port: int) -> list[str]:
    try:
        return list(dict.fromkeys(i[4][0] for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)))
    except OSError as e:
        raise OutgoingError(f"There is no server called {host}") from e


def _refused(address: str, internal: bool) -> bool:
    ip = ipaddress.ip_address(address.partition("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    # Where a cloud machine asks for its own keys: never.
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        return True
    return not internal and not ip.is_global


def check(url: str) -> None:
    """Raise :class:`OutgoingError` when ``url`` is no http(s) address."""
    try:
        parts = urlsplit(url)
        fine = parts.scheme in ("http", "https") and bool(parts.hostname) and parts.username is None and parts.port != 0
    except ValueError:
        fine = False
    if not fine:
        raise OutgoingError("The address must begin with https://")


def call(url: str, *, internal: bool = False, timeout: float = 10) -> int:
    """GET ``url`` and return the status. ``internal`` lets it be an address in a private network."""
    check(url)
    parts = urlsplit(url)
    host, secure = str(parts.hostname), parts.scheme == "https"
    port = parts.port or (443 if secure else 80)
    found = _addresses(host, port)
    if any(_refused(a, internal) for a in found):
        raise OutgoingError(f"{host} is inside the server's own network")
    connection = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        sock = socket.create_connection((found[0], port), timeout)
        connection.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host) if secure else sock
        connection.request("GET", (parts.path or "/") + (f"?{parts.query}" if parts.query else ""),
                           headers={"User-Agent": "havn"})
        return connection.getresponse().status
    except (OSError, http.client.HTTPException) as e:
        raise OutgoingError(f"{host} did not answer: {e}") from e
    finally:
        connection.close()
