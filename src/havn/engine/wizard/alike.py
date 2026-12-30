"""Names that look like one and the same: BERGLI BYGG and Bergli Bygg AS.

Somebody who registers a customer twice splits what the customer owes in two, and each half looks smaller than it is.
Nothing here decides that they are one: no number is changed, and the names are put beside each other for a person to
look at.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import Any

#: As many pairs as are named; the rest are counted.
NAMED = 3
_FORMS = frozenset("as asa ans da enk nuf sa ba ks iks kf sf aps ab oy gmbh ltd limited inc llc plc corp co bv nv sarl srl spa".split())
#: The same word with and without the Norwegian article: borettslag and borettslaget.
_ARTICLES = ("et", "en")
_LONG = 8


def _told_by(name: str) -> tuple[tuple[str, ...], str]:
    """``(the words of a name in one order, the kind of company it says it is)``."""
    words = re.findall(r"\w+", re.sub(r"\ba/s\b", "as", name.casefold()).replace("&", " og "))
    form = ""
    while len(words) > 1 and words[-1] in _FORMS:
        form = words.pop()
    return tuple(sorted(w[:-2] if len(w) >= _LONG and w.endswith(_ARTICLES) else w for w in words)), form


def groups(names: Iterable[Any]) -> list[list[str]]:
    """The names that look alike, in the order they came. Two kinds of company with one name are two companies."""
    found: dict[tuple[str, ...], list[str]] = {}
    forms: dict[tuple[str, ...], set[str]] = {}
    for name in dict.fromkeys(n for n in names if isinstance(n, str) and n.strip() and "***" not in n):
        key, form = _told_by(name)
        if key:
            found.setdefault(key, []).append(name)
            forms.setdefault(key, set()).add(form)
    return [same for key, same in found.items() if len(same) > 1 and len(forms[key] - {""}) < 2]


def like(name: str, names: Iterable[Any]) -> list[str]:
    """The others among ``names`` that look like ``name``."""
    return next(([n for n in same if n != name] for same in groups([name, *names]) if name in same), [])


def in_table(columns: Sequence[str], rows: Sequence[Sequence[Any]], split: Sequence[str]) -> list[dict]:
    """``[{"column", "names"}]`` of the columns in ``split``, for the rows of an answer."""
    at = {c.lower(): i for i, c in enumerate(columns)}
    return [{"column": columns[at[c.lower()]], "names": same} for c in split if c.lower() in at
            for same in groups(row[at[c.lower()]] for row in rows)]


def listed(names: Sequence[str], locale: str) -> str:
    from havn.engine.wizard.copy import t

    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {t('repeated.and', locale)} {names[-1]}"


def text(found: Sequence[dict], locale: str) -> str | None:
    """The sentence about :func:`in_table`."""
    from havn.engine.wizard.copy import t

    if not found:
        return None
    said = "; ".join(listed(f["names"], locale) for f in found[:NAMED])
    if len(found) > NAMED:
        return t("alike.more", locale, names=said, more=len(found) - NAMED)
    return t("alike.one" if len(found) == 1 else "alike.some", locale, names=said)
