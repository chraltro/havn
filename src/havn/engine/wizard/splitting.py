"""How shared costs are divided between the names in an answer: one way in the whole company, whatever the question is about.

A plan says it in plain words in ``answer.divided``::

    {"how": "etter inntekten til hver, måned for måned", "another": null}

The first saved answer that divides settles it. Its words are kept with the
company's own rules (:func:`keep`), and every later plan is made from them, so
the same question does not give two results. ``another`` is why a plan does it
in another way than the company does: the user asked for it, and it is then the
company's way from there on, or it cannot be followed for these names.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from havn.engine.wizard import rules

ANOTHER = (None, "asked", "cannot")


def _same(one: Any, other: Any) -> bool:
    return " ".join(str(one or "").split()).rstrip(".").casefold() == " ".join(str(other or "").split()).rstrip(".").casefold()


def how(answer: dict) -> str:
    """The words for it, or nothing where nothing is divided."""
    divided = answer.get("divided")
    return " ".join(str(divided.get("how") or "").split()).rstrip(".") if isinstance(divided, dict) else ""


def problems(answer: dict, own: str | None = None, before: str = "") -> list[str]:
    """What is wrong with how a plan says it divides. ``own`` is the company's way, and ``before`` the way of the answer that is being changed."""
    divided = answer.get("divided")
    if divided is None:
        return []
    if not isinstance(divided, dict) or set(divided) - {"how", "another"} or divided.get("another") not in ANOTHER \
            or not isinstance(divided.get("how"), str) or not 0 < len(how(answer)) <= rules.MAX_MEANING:
        return ['answer.divided must be {"how": plain words, "another": null, "asked" or "cannot"}, or null.']
    if own and not divided.get("another") and not _same(how(answer), own) and not (before and _same(how(answer), before)):
        return [f"The company divides shared costs this way: {own}. Do that, and copy the words into answer.divided.how. When the user has asked for "
                'another way, another is "asked", and when it cannot be done here, "cannot".']
    return []


def said(answer: dict, locale: str) -> list[str]:
    """The sentence that stands with what the answer takes for granted."""
    from havn.engine.wizard.copy import t

    return [t("split.said", locale, how=how(answer))] if how(answer) else []


def own_way(project_dir: Path | None) -> str | None:
    """How the company divides shared costs, in its own rules."""
    from havn.engine.wizard.copy import COPY

    names = {w.casefold() for w in COPY["split.word"].values()}
    return next((w["means"] for w in rules.load(project_dir)["words"] if w["word"].casefold() in names), None)


def keep(project_dir: Path, answer: dict, locale: str) -> bool:
    """Make the way of a saved answer the company's, when it has none or the user asked for this one. Whether anything changed."""
    from havn.engine.wizard.copy import t

    before, now = own_way(project_dir), how(answer)
    if not now or _same(now, before) or (before and answer["divided"].get("another") != "asked"):
        return False
    held = rules.load(project_dir)
    words = [w for w in held["words"] if w["means"] != before]
    rules.save(project_dir, [*words, {"word": t("split.word", locale), "means": now}], held["groups"])
    return True
