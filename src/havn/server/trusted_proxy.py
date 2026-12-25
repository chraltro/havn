"""Which reverse proxies may say who a request came from.

A proxy puts the client's address in ``X-Forwarded-For``. Anyone else can
write that header too, so it counts only on connections from the addresses
given with ``--trusted-proxy`` or ``server.trusted_proxies``. Rate limits, the
audit log and the address checks in the policies all use the result.
"""

from __future__ import annotations

import ipaddress


def forwarding_options(addresses: list[str]) -> dict:
    """uvicorn's options for these trusted proxies; raises ValueError for a bad one.

    Empty leaves uvicorn's own default: a proxy on this machine (127.0.0.1)
    is believed and no other. ``none`` believes nobody.
    """
    given = [part.strip() for value in addresses for part in str(value).split(",") if part.strip()]
    if not given:
        return {}
    if any(a.lower() == "none" for a in given):
        if len(given) > 1:
            raise ValueError("trusted proxy: 'none' cannot be combined with an address")
        return {"proxy_headers": False}
    for address in given:
        try:
            network = ipaddress.ip_network(address, strict=False)
        except ValueError:
            raise ValueError(
                f"trusted proxy: {address!r} is not an IP address or a network such as 172.18.0.0/16"
            ) from None
        if network.prefixlen == 0:
            # Every caller would be a proxy, and could claim any address.
            raise ValueError(f"trusted proxy: {address} covers every address")
    return {"proxy_headers": True, "forwarded_allow_ips": [str(ipaddress.ip_network(a, strict=False)) for a in given]}
