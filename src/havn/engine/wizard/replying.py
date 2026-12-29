"""What havn says back at once when somebody objects to an answer, or asks on about one of the names in it.

"Det kan ikke stemme, vi selger masse driller" is answered from the rows the
person has in front of them: how many were sold, what each one gives, and what
it carries. No language model is asked and nothing is built. "Drillen koster jo 2390 alt" is answered
about that price, "hva må de koste da" with what each is sold for now and must
cost, and "hvilke 3 skal vi slutte med" with those three. A sentence that
asks for another calculation, or that names nothing in the answer, is left to
the flow that changes answers.

Module map:

- :func:`reply`: the lines, or None when the sentence is for somebody else.
- :func:`elsewhere`: that a saved answer has another number of the same name, and why.
- :func:`wants_a_reply`, :func:`named`: what the sentence asks for, and about whom.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger("havn.wizard")

#: So many names are answered for at once.
MOST = 3
#: What an objection of so few words names is nothing: it is about the first one.
_SHORT = 7
#: So few words that name something in the answer ask about it: "batteri da?"
_BARE = 3
#: A word and a name are the same thing in another form: "drillene" is a drill.
_ENDINGS = ("", "s", "e", "r", "n", "t", "er", "en", "et", "a", "ene", "ne", "ers", "ens", "enes", "es")
_DOUBT = re.compile(r"\b(stemm\w*|feil|galt?|riktig|rett|umulig|sikker\w*|tro(?:r|dde)?|virkelig|hvorfor|hvordan kan|kan ikke|masse|mange|right|wrong|true"
                    r"|correct|impossible|sure|really|why|how (?:can|come)|cannot|can't|lots)\b", re.IGNORECASE)
_EARNS = re.compile(r"\b(tjen\w*|tap\w*|gir|koster?|solgt|selger?|bærer?|skylder|lønnsom\w*|earns?|los(?:e|es|ing)|makes?|sold|sells?|costs?|owes?)\b", re.IGNORECASE)
#: Asking on about a name that is there already: "hva med batteri da".
_ALSO = re.compile(r"^\W*(?:og |and |men |but )?(?:hva med|hva da med|enn|hva er det med|hvordan er det med|what about|how about|and)\b", re.IGNORECASE)
_CHANGE = re.compile(r"\b(i stedet|ta med|ta bort|ta ut|legg til|vis meg|endre|bytt|del opp|fordel\w*|sorter\w*|regn\w*|per (?:dag|uke|måned|kvartal|år)|i fjor|i år"
                     r"|bare|uten å|instead|include|leave out|add|show me|change|split|divide|sort|calculate|per (?:day|week|month|quarter|year)|last year"
                     r"|this year|only)\b", re.IGNORECASE)
_WORD = re.compile(r"[^\W\d_]{4,}", re.UNICODE)


def wants_a_reply(text: str) -> bool:
    """Whether ``text`` doubts the numbers or asks what they are, and does not ask for others."""
    from havn.engine.wizard import pricing
    from havn.engine.wizard.openings import _STOP

    return not _CHANGE.search(text) and bool(_DOUBT.search(text) or _EARNS.search(text) or _STOP.search(text) or _ALSO.search(text)
                                             or pricing.asks(text) or len(text.split()) <= _BARE)


def named(text: str, names: list[str]) -> list[str]:
    """Which of ``names`` the sentence is about, as they stand in the answer."""
    folded = text.casefold()
    whole = [n for n in names if len(n) > 2 and re.search(rf"(?<!\w){re.escape(n.casefold())}(?!\w)", folded)]
    if whole:
        return whole
    said = _WORD.findall(folded)

    def alike(name: str) -> int:
        words = _WORD.findall(name.casefold())
        return sum(any(s.startswith(w) and s[len(w):] in _ENDINGS or w.startswith(s) and w[len(s):] in _ENDINGS for s in said) for w in words)

    hits = {n: alike(n) for n in names}
    best = max(hits.values(), default=0)
    return [n for n in names if best and hits[n] == best]


def reply(conn, answer: dict, metrics: dict, user: dict, text: str, locale: str, project_dir: Path) -> dict | None:
    """``{"asked", "first", "rows", "prices", "lines"}`` about what ``text`` names in the answer, or None when it is no question for a reply.

    ``rows`` are of the kind an answer opens with (:mod:`openings`), and ``prices`` is whether it is their prices that were asked for.

    ``user`` is whoever reads the page: a name that is hidden from them is neither found nor said.
    """
    from havn.engine.wizard import answers, pricing
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.openings import _STOP, how_many

    text = " ".join(str(text or "").split())
    if not text or not wants_a_reply(text):
        return None
    got = answers.read_answer(conn, answer, metrics, user, locale)
    head = answers.headline(conn, answer, metrics, user, got, locale, project_dir=project_dir)
    if not head.get("opening") or head["impossible"]:
        return None
    every = answers.opening_of(conn, answer, metrics, user, got, head, locale, project_dir, count=len(got["rows"]))
    names = [r["label"] for r in (every or {}).get("rows") or []]
    drops = isinstance(answer.get("drop"), dict)
    if drops and pricing.asks(text) and not pricing.named_in(text):
        about = named(text, names)
        one_by_one = [answers.opening_of(conn, {**answer, "drop": {**answer["drop"], "about": n}}, metrics, user, got, head, locale, project_dir) or {} for n in about[:MOST]]
        return _must_cost([r for o in one_by_one for r in o.get("rows") or []] if about else head["opening"]["rows"], text, locale)
    about = named(text, names)
    if drops and not about and _STOP.search(text):
        some = answers.opening_of(conn, {**answer, "question": text}, metrics, user, got, head, locale, project_dir, count=how_many({**answer, "question": text}))
        return {"asked": text, "first": some["first"], "rows": some["rows"], "prices": False, "lines": [some["said"]] if some["said"] else []} if some else None
    if not about and _DOUBT.search(text) and len(text.split()) <= _SHORT:
        about = names[:1]
    if not about or len(about) > MOST:
        return None
    if not drops:
        lines = [t("reply.place", locale, name=r["label"], amount=r["text"], place=names.index(r["label"]) + 1, total=len(names))
                 for r in every["rows"] if r["label"] in about]
        return {"asked": text, "first": None, "rows": [], "prices": False, "lines": lines}
    lines, first = [], None
    theirs = pricing.named_in(text)
    for name in about:
        one = {**answer, "question": text, "drop": {**answer["drop"], "about": name}}
        found: dict[str, Any] = answers.opening_of(conn, one, metrics, user, got, head, locale, project_dir) or {}
        row = next(iter(found.get("rows") or []), None)
        if row is None:
            continue
        detail = row.get("detail") or {}
        if theirs is not None and detail.get("price"):
            # What they say it costs is what the reply is about.
            lines += pricing.against(detail["price"], theirs, locale)
            continue
        # What one of them gives, and what it carries, is the first of the reasons.
        told = next(iter(detail.get("lines") or []), None)
        lines += [f"{told} {t('reply.sum', locale, amount=row['text'])}" if told else t("reply.is", locale, name=name, amount=row["text"])]
        if detail.get("price"):
            lines.append(detail["price"]["said"])
        if _STOP.search(text):
            first = first or found["first"]
            lines += [found["said"]] if found["said"] else []
    return {"asked": text, "first": first, "rows": [], "prices": False, "lines": lines} if lines else None


def _must_cost(rows: list[dict], text: str, locale: str) -> dict | None:
    """What each of ``rows`` is sold for now and must cost, as far as it is known."""
    from havn.engine.wizard.copy import t

    rows = [r for r in rows if (r.get("detail") or {}).get("price")]
    if not rows:
        return None
    note = rows[0]["detail"]["price"]["note"] if len(rows) == 1 else None
    return {"asked": text, "first": t("price.first" if len(rows) > 1 else "price.first_one", locale), "rows": rows, "prices": True, "lines": [note] if note else []}


def elsewhere(conn, answer: dict, metrics: dict, user: dict, locale: str, project_dir: Path) -> str | None:
    """Why a product that earns money in ``answer`` loses it in a saved one: that one takes off a part of the shared costs too."""
    from havn.engine.wizard import answers, within
    from havn.engine.wizard.copy import pick, t
    from havn.engine.wizard.openings import question
    from havn.engine.wizard.splitting import costs

    text = question(answer)
    if isinstance(answer.get("drop"), dict) or not _EARNS.search(text):
        return None
    for other in answers.list_answers(project_dir):
        drop = other.get("drop")
        if not isinstance(drop, dict) or not drop.get("carries") or other.get("slug") == answer.get("slug"):
            continue
        try:
            other = within.put_on(conn, other, metrics, user, locale)
            got = answers.read_answer(conn, other, metrics, user, locale)
            head = answers.headline(conn, other, metrics, user, got, locale, project_dir=project_dir)
            rows = (answers.opening_of(conn, other, metrics, user, got, head, locale, project_dir, count=len(got["rows"])) or {}).get("rows") or []
        except Exception:  # noqa: BLE001 - an answer that cannot be read says nothing about this one
            logger.debug("Answer %s could not be read", other.get("slug"), exc_info=True)
            continue
        about = named(text, [r["label"] for r in rows])
        row = next((r for r in rows if about == [r["label"]]), None)
        if row and row["value"] < 0:
            shared = costs(other, locale)
            shared = t("split.some", locale) if shared == t("split.costs", locale) else shared
            return t("reply.elsewhere", locale, title=pick(other.get("title"), locale), name=row["label"], amount=row["text"], costs=shared)
    return None
