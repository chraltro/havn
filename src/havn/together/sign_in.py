"""Knowing people again by their token, and holding back whoever guesses a password."""
from __future__ import annotations

import logging
import threading
import time
import unicodedata

from fastapi import HTTPException

from havn.engine.write_queue import cursor_for
from havn.server.deps import get_shared_conn, get_write_queue
from havn.together import auth

logger = logging.getLogger("havn.server")

# token -> (stored at, user or None, deadline), times on _clock(). The deadline
# is when the token itself expires (None: no expiry, or an invalid token).
_token_cache: dict[str, tuple[float, dict | None, float | None]] = {}
_token_cache_lock = threading.Lock()
_TOKEN_CACHE_TTL = 30.0
_TOKEN_CACHE_MAX = 1000
# Bumped by every invalidation. A lookup that started before an invalidation
# must not store its (possibly revoked) result afterwards.
_token_cache_generation = 0
# The cache's clock; a module attribute so tests can move it.
_clock = time.monotonic


def cached_validate_token(token: str) -> dict | None:
    """Validate a token with a short-lived cache.

    Token validation queries the write queue on every authenticated request.
    Without a cache, a heavy-traffic server serializes all requests through
    the single write connection just to look up the same token row repeatedly.

    An entry is served for at most ``_TOKEN_CACHE_TTL`` seconds and never past
    the token's own expiry. A result read before ``invalidate_token_cache()``
    ran is returned to its caller but not stored, so a password change or
    user deletion that races a lookup cannot re-cache the revoked token.
    """
    now = _clock()
    with _token_cache_lock:
        entry = _token_cache.get(token)
        if entry and (now - entry[0]) < _TOKEN_CACHE_TTL and (
            entry[2] is None or now < entry[2]
        ):
            return entry[1]
        generation = _token_cache_generation
    wq = get_write_queue()
    cursor = wq.cursor()
    try:
        result, remaining = auth.validate_token_with_expiry(cursor, token)
    finally:
        cursor.close()
    deadline = now + remaining if remaining is not None else None
    with _token_cache_lock:
        if generation == _token_cache_generation:
            if len(_token_cache) > _TOKEN_CACHE_MAX:
                for k in list(_token_cache.keys())[: _TOKEN_CACHE_MAX // 2]:
                    _token_cache.pop(k, None)
            _token_cache[token] = (now, result, deadline)
    return result


def invalidate_token_cache(token: str | None = None) -> None:
    """Drop one or all entries from the token cache.

    Called by logout / revoke flows so a revoked token cannot continue
    to be accepted until the TTL elapses. Also stops lookups already in
    flight from storing what they read.
    """
    global _token_cache_generation
    with _token_cache_lock:
        _token_cache_generation += 1
        if token is None:
            _token_cache.clear()
        else:
            _token_cache.pop(token, None)


_login_attempts: dict[str, list[float]] = {}
_login_attempts_lock = threading.Lock()
_RATE_LIMIT_WINDOW = 60.0
_RATE_LIMIT_MAX = 5
_RATE_LIMIT_MAX_KEYS = 10_000

# Second login limit, keyed on the username being tried. Failed attempts are
# counted for the username from one address, and for the username over all
# addresses with a higher limit: somebody guessing from one place is stopped
# after a few tries without keeping the user out from everywhere else, and
# guesses spread over many addresses are still bounded. Only failed attempts
# use it up (a success hands its slot back), so a user who signs in often is
# never limited, and one colleague's typos do not lock out another account.
#
# The limit over all addresses is for places the user has not signed in from.
# An address with a sign-in of theirs behind it keeps its own count and is
# not held up by guesses from elsewhere, so nobody can keep a user out of the
# place they work from by guessing from many others.
_LOGIN_USER_WINDOW = 900.0
_LOGIN_USER_MAX = 10
_LOGIN_USER_MAX_ALL = 50
_LOGIN_KNOWN_DAYS = 90
_LOGIN_KNOWN_PER_USER = 16
_login_known: dict[str, list[str]] = {}
#: How the count of one user name from one address is keyed: this, the address, an @ and the name's key.
_LOGIN_FROM = "login-from:"

# Longest window of any limit above: keys idle for longer are evicted.
_RATE_LIMIT_SWEEP_WINDOW = max(_RATE_LIMIT_WINDOW, _LOGIN_USER_WINDOW)


def login_user_key(username: str) -> str:
    """Rate-limit key for a username: case variants share one bucket.

    Applied to whatever is typed, before the user is looked up, so the limit
    behaves the same for usernames that exist and ones that do not.
    """
    return "login-user:" + unicodedata.normalize("NFKC", username).strip().casefold()


def check_rate_limit(
    key: str,
    *,
    max_attempts: int | None = None,
    window: float | None = None,
) -> None:
    """Enforce rate limiting. Raises 429 if too many attempts.

    Defaults to the per-address login limit (5 per 60 seconds).
    """
    limit = _RATE_LIMIT_MAX if max_attempts is None else max_attempts
    span = _RATE_LIMIT_WINDOW if window is None else window
    now = time.time()
    # FastAPI runs sync handlers on a threadpool, so concurrent logins hit this
    # from several threads at once. Without the lock the read-modify-write below
    # loses updates (letting attempts past the cap) and the eviction sweep can
    # raise "dictionary changed size during iteration" out of the login handler.
    with _login_attempts_lock:
        attempts = _login_attempts.get(key, [])
        attempts = [t for t in attempts if now - t < span]
        over_limit = len(attempts) >= limit
        if not over_limit:
            attempts.append(now)
        _login_attempts[key] = attempts
        if len(_login_attempts) > _RATE_LIMIT_MAX_KEYS:
            stale = [
                k
                for k, v in list(_login_attempts.items())
                if not v or now - v[-1] > _RATE_LIMIT_SWEEP_WINDOW
            ]
            for k in stale:
                del _login_attempts[k]
    if over_limit:
        logger.warning("Rate limit exceeded for %s", key)
        raise HTTPException(429, "Too many login attempts. Try again later.")


def _signed_in_from(key: str, username: str, address: str | None) -> bool:
    """Whether this user has signed in from this address before.

    From memory first. After a restart the audit log is asked, and only when
    the limit over all addresses is used up, which is when the answer matters.
    """
    if not address or address == "unknown":
        return False
    with _login_attempts_lock:
        if address in _login_known.get(key, ()):
            return True
        now = time.time()
        used = sum(1 for t in _login_attempts.get(key, ()) if now - t < _LOGIN_USER_WINDOW)
    if used < _LOGIN_USER_MAX_ALL:
        return False
    try:
        cur = cursor_for(get_shared_conn())
        try:
            # Sign-ins are few; the name is compared the way the limit's key is made.
            rows = cur.execute(
                'SELECT DISTINCT "user" FROM _havn.audit_log '
                "WHERE action = 'login' AND detail = 'success' AND ip_address = ? "
                f"AND timestamp > now() - INTERVAL {_LOGIN_KNOWN_DAYS} DAY",
                [address],
            ).fetchall()
        finally:
            cur.close()
    except Exception:
        return False
    if not any(login_user_key(str(r[0])) == key for r in rows):
        return False
    _remember_sign_in(key, address)
    return True


def _remember_sign_in(key: str, address: str) -> None:
    with _login_attempts_lock:
        if len(_login_known) > _RATE_LIMIT_MAX_KEYS:
            _login_known.clear()
        places = _login_known.setdefault(key, [])
        if address in places:
            places.remove(address)
        places.append(address)
        del places[:-_LOGIN_KNOWN_PER_USER]


def check_login_user_limit(username: str, address: str | None = None) -> tuple[str, ...]:
    """Apply the per-username login limits; returns the keys to release on success.

    ``address`` is where the attempt comes from. Without one (a proxy that
    does not say who is behind it) every such attempt counts as one place.
    """
    key = login_user_key(username)
    here = f"{_LOGIN_FROM}{address or 'unknown'}@{key}"
    taken: tuple[str, ...] = ()
    if not _signed_in_from(key, username, address):
        check_rate_limit(key, max_attempts=_LOGIN_USER_MAX_ALL, window=_LOGIN_USER_WINDOW)
        taken = (key,)
    try:
        check_rate_limit(here, max_attempts=_LOGIN_USER_MAX, window=_LOGIN_USER_WINDOW)
    except HTTPException:
        release_rate_limit(taken, signed_in=False)
        raise
    return (*taken, here)


def release_rate_limit(key: str | tuple[str, ...], *, signed_in: bool = True) -> None:
    """Hand back one attempt recorded by ``check_rate_limit``.

    The slot is taken before the password is checked, so concurrent guesses
    cannot all slip past the limit while the hash runs; a successful login
    then returns it, and the address it came from is remembered for the user.
    """
    keys = (key,) if isinstance(key, str) else key
    with _login_attempts_lock:
        for one in keys:
            attempts = _login_attempts.get(one)
            if attempts:
                attempts.pop()
                if not attempts:
                    del _login_attempts[one]
    if signed_in:
        for one in keys:
            if one.startswith(_LOGIN_FROM):
                # The address first: a user name may hold an @, an address never does.
                address, _, name = one[len(_LOGIN_FROM):].partition("@")
                if address != "unknown":
                    _remember_sign_in(name, address)
