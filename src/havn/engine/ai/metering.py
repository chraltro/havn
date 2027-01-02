"""Token metering for Ask, in the same table as the simple view's calls.

Every model call of ``havn ask``, the Ask page, the ``ask`` MCP tool and
``havn ask --eval`` becomes a row in ``_havn.ai_calls`` with one of
:data:`ASK_PURPOSES`. ``ai.wizard.monthly_token_cap`` does not count them; Ask
has a limit of its own, ``ai.ask_monthly_token_cap``, off unless it is set.

A call that cannot be recorded is still answered: metering must not be what
stops a question.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any, Callable

import duckdb

from havn.engine import why
from havn.engine.ai.providers import LLMProvider, ProviderError
from havn.engine.wizard.warehouse import month_start

logger = logging.getLogger("havn.ai")

ASK_PURPOSES = ("ask", "ask_summary", "ask_exploratory", "ask_eval")
_IN_ASK = "(" + ", ".join(f"'{p}'" for p in ASK_PURPOSES) + ")"
#: SQL condition on ``_havn.ai_calls`` for the calls that are not Ask's.
NOT_ASK_SQL = f"purpose NOT IN {_IN_ASK}"
#: SQL expression: which part of havn made the call.
USED_BY_SQL = f"CASE WHEN purpose IN {_IN_ASK} THEN 'ask' ELSE 'simple view' END"


class AskCapReached(ProviderError):
    """This month's token limit for Ask is used up."""


def billed_tokens(provider: Any, sent_chars: int, result: dict | None) -> dict[str, Any]:
    """Tokens of the call ``provider`` just made, as columns of ``ai_calls``.

    What the provider reported, which it also does for an answer that could
    not be used; else estimated at four characters a token.
    """
    usage = getattr(provider, "last_usage", None)
    if usage and usage.get("input_tokens") is not None:
        return {
            "input_tokens": int(usage.get("input_tokens") or 0),
            "output_tokens": int(usage.get("output_tokens") or 0),
            "estimated": False,
        }
    return {
        "input_tokens": sent_chars // 4,
        "output_tokens": len(json.dumps(result, ensure_ascii=False, default=str)) // 4 if result is not None else 0,
        "estimated": True,
    }


def ask_month_tokens(conn) -> int:
    """Input plus output tokens of Ask this calendar month (UTC).

    Works on a read-only connection; 0 when nothing was ever metered.
    """
    try:
        rows = conn.execute(
            "SELECT coalesce(sum(coalesce(input_tokens, 0) + coalesce(output_tokens, 0)), 0) "
            f"FROM _havn.ai_calls WHERE purpose IN {_IN_ASK} AND called_at >= ?",
            [month_start()],
        ).fetchall()
    except duckdb.CatalogException:
        return 0
    return int(rows[0][0])


class AskMeter:
    """Makes Ask's model calls: checks the limit, calls, records.

    ``used`` returns this month's Ask tokens, ``record`` stores one row.
    """

    def __init__(
        self, *, user: str | None, cap: int, used: Callable[[], int], record: Callable[[dict], None],
    ) -> None:
        self.user = user
        self.cap = cap
        self._used = used
        self._record = record

    def complete(
        self, purpose: str, provider: LLMProvider, *, system: str, messages: list[dict], schema: dict | None,
    ) -> dict:
        if purpose not in ASK_PURPOSES:
            raise ValueError(f"unknown model call purpose {purpose!r}")
        if self.cap and self._used() >= self.cap:
            raise AskCapReached(
                f"this month's limit of {self.cap:,} tokens for Ask is used up "
                "(ai.ask_monthly_token_cap in project.yml)"
            )
        sent = system + "\n" + json.dumps(messages, ensure_ascii=False, default=str, sort_keys=True)
        result: dict | None = None
        error: str | None = None
        provider.last_usage, began = None, time.monotonic()
        try:
            result = provider.complete_json(system=system, messages=messages, schema=schema)
            return result
        except Exception as e:
            from havn.engine.ai.gate import scrub_text

            # The provider's message quotes the start of the model's answer,
            # which for a summary is made of result rows.
            error = scrub_text(str(e), []).split(" JSON object: ")[0]
            raise
        finally:
            why.model(purpose, provider, began, result, error)
            try:
                self._record({
                    "username": self.user,
                    "purpose": purpose,
                    "provider": getattr(provider, "name", "unknown"),
                    "model": getattr(provider, "model", "") or "unknown",
                    "prompt_sha256": hashlib.sha256(sent.encode("utf-8")).hexdigest(),
                    "ok": error is None and result is not None,
                    "error": error,
                    **billed_tokens(provider, len(sent), result),
                })
            except Exception as e:
                logger.warning("Could not record the tokens of a language model call: %s", e)
