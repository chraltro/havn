"""The company's own rules, in ``simple/rules.yml``: what a word means here, and which accounts a group holds.

Whoever may change answers writes them, and the language model gets them with each
question (:func:`for_model`). A ready question that counts something a rule is
about is planned anew, so that the rule holds there too (:func:`.row_details`).
Answers that are saved already are not changed.
"""

from __future__ import annotations

import calendar
import os
import re
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import yaml

from havn.engine.semantic import week_in
from havn.engine.wizard import house
from havn.engine.wizard.copy import pick
from havn.engine.wizard.numbers import past_balances
from havn.engine.wizard.saved import answers

_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MAX_WORDS, MAX_GROUPS = 40, 60
MAX_NAME, MAX_MEANING, MAX_ACCOUNTS = 60, 400, 400
_RANGE = re.compile(r"^(\d{3,8})(?:\s*(?:-|–|til|to)\s*(\d{3,8}))?$", re.IGNORECASE)


class RulesError(ValueError):
    """What cannot be kept: ``fields`` is ``{"words.0.means": (copy key, values)}``."""

    def __init__(self, fields: dict[str, tuple[str, dict]]) -> None:
        super().__init__(", ".join(fields))
        self.fields = fields


def path(project_dir: Path) -> Path:
    return Path(project_dir) / "simple" / "rules.yml"


def ranges(text: str) -> list[tuple[int, int]] | None:
    """``"5000-5999, 7100"`` as pairs, both included. None when it is something else."""
    out = []
    for part in filter(None, (p.strip() for p in re.split(r"[,;\n]", str(text or "")))):
        m = _RANGE.match(part)
        if not m or int(m[2] or m[1]) < int(m[1]):
            return None
        out.append((int(m[1]), int(m[2] or m[1])))
    return sorted(out)


def _written(found: list[tuple[int, int]]) -> str:
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in found)


def _line(value: Any, most: int) -> str:
    return " ".join(str(value or "").split())[:most]


def _items(raw: Any) -> list[dict]:
    return [x for x in raw if isinstance(x, dict)] if isinstance(raw, list) else []


def load(project_dir: Path | None) -> dict[str, list[dict]]:
    """``{"words": [{"word", "means"}], "groups": [{"name", "accounts"}]}``. What makes no sense in the file is left out."""
    raw: Any = {}
    if project_dir is not None and path(project_dir).is_file():
        try:
            raw = yaml.safe_load(path(project_dir).read_text(encoding="utf-8"))
        except yaml.YAMLError:
            raw = {}
    raw = raw if isinstance(raw, dict) else {}
    words = [{"word": _line(x.get("word"), MAX_NAME), "means": _line(x.get("means"), MAX_MEANING)} for x in _items(raw.get("words"))]
    groups = [{"name": _line(x.get("name"), MAX_NAME), "accounts": _written(found)} for x in _items(raw.get("groups"))
              if (found := ranges(x.get("accounts") or ""))]
    return {"words": [w for w in words if w["word"] and w["means"]][:MAX_WORDS], "groups": [g for g in groups if g["name"]][:MAX_GROUPS]}


_LINES = {"words": ("word", "means"), "groups": ("name", "accounts")}


def _keyed(rules: dict[str, list[dict]]) -> dict[str, dict]:
    """Each line under a key of its own, ``words:omsetning``."""
    return {f"{part}:{_line(x.get(name), MAX_NAME).casefold()}": x for part, (name, _) in _LINES.items() for x in rules.get(part) or [] if x.get(name)}


def by_line(rules: dict[str, list[dict]], lines: Any) -> dict[str, str]:
    """What each of ``lines`` says in ``rules``. One that is not there says nothing."""
    found = _keyed(rules)
    return {k: str((found.get(k) or {}).get(_LINES[k.partition(":")[0]][1]) or "") for k in lines}


def changed(was: dict[str, list[dict]], now: dict[str, list[dict]]) -> dict[str, tuple[str, str]]:
    """``{line: (before, after)}`` for the lines somebody has added, changed or taken out."""
    lines = {**_keyed(was), **_keyed(now)}
    before, after = by_line(was, lines), by_line(now, lines)
    return {k: (before[k], after[k]) for k in lines if before[k] != after[k]}


def joined(was: dict[str, list[dict]], mine: dict[str, list[dict]], stored: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """``mine``, with what others have done to ``stored`` since ``was`` to lines I have not touched."""
    touched, theirs, there = changed(was, mine), changed(was, stored), _keyed(stored)
    out: dict[str, list[dict]] = {}
    for part, (name, _) in _LINES.items():
        lines = []
        for x in mine.get(part) or []:
            key = f"{part}:{_line(x.get(name), MAX_NAME).casefold()}"
            if key in theirs and key not in touched:
                if key in there:
                    lines.append(there[key])
                continue
            lines.append(x)
        have = _keyed({part: lines})
        out[part] = lines + [there[k] for k in theirs if k.startswith(f"{part}:") and k in there and k not in touched and k not in have]
    return out


def save(project_dir: Path, words: list[dict], groups: list[dict]) -> dict[str, list[dict]]:
    """Keep all the rules as given. A line that is empty altogether is left out."""
    wrong: dict[str, tuple[str, dict]] = {}
    kept: dict[str, list[dict]] = {"words": [], "groups": []}
    seen: set[str] = set()
    for i, w in enumerate(words):
        word, means = _line(w.get("word"), MAX_NAME), _line(w.get("means"), MAX_MEANING)
        if not word and not means:
            continue
        if not word or not means:
            wrong[f"words.{i}.{'means' if word else 'word'}"] = ("rules.missing", {})
        elif word.casefold() in seen:
            wrong[f"words.{i}.word"] = ("rules.twice", {"name": word})
        seen.add(word.casefold())
        kept["words"].append({"word": word, "means": means})
    held: list[tuple[int, int, str]] = []
    seen = set()
    for i, g in enumerate(groups):
        name, text = _line(g.get("name"), MAX_NAME), str(g.get("accounts") or "")[:MAX_ACCOUNTS]
        if not name and not text.strip():
            continue
        found = ranges(text)
        if not name:
            wrong[f"groups.{i}.name"] = ("rules.missing", {})
        elif name.casefold() in seen:
            wrong[f"groups.{i}.name"] = ("rules.twice", {"name": name})
        seen.add(name.casefold())
        if not found:
            wrong[f"groups.{i}.accounts"] = ("rules.accounts" if text.strip() else "rules.missing", {})
            continue
        for a, b in found:
            if also := next(((max(a, x), n) for x, y, n in held if a <= y and x <= b), None):
                wrong[f"groups.{i}.accounts"] = ("rules.in_two", {"account": also[0], "name": also[1]})
        held += [(a, b, name) for a, b in found]
        kept["groups"].append({"name": name, "accounts": _written(found)})
    if len(kept["words"]) > MAX_WORDS or len(kept["groups"]) > MAX_GROUPS:
        wrong.setdefault("words.0.word" if len(kept["words"]) > MAX_WORDS else "groups.0.name", ("rules.many", {}))
    if wrong:
        raise RulesError(wrong)
    at = path(project_dir)
    at.parent.mkdir(parents=True, exist_ok=True)
    tmp = at.with_name(f".{at.name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(yaml.safe_dump(kept, sort_keys=False, allow_unicode=True), encoding="utf-8")
    os.replace(tmp, at)
    return load(project_dir)


#: A company whose financial year is not the calendar year.
_BOOK_YEAR = """\
- The company's financial year (regnskapsåret) begins on {first}. Words for it always mean those dates and never the
  calendar year, and the one that began in 2026 is called "2026/27". A question about the one that is running has
  answer.window "book_year", and one about the year before it "last_book_year". They are used as "this_year" and
  "last_year" are: how much so far has spec.grain null, and only "per month" and the like has a grain.
  For a number per financial year, let the model have it as a text column, "2026/27" from the year of
  d - INTERVAL {ahead} MONTH, and use that as a dimension with spec.grain null. "The same time last year" is the same
  months of the financial year before. "This year" with no word for the financial year is still the calendar year: say in
  the assumptions which one it is."""


def for_model(project_dir: Path | None) -> str:
    """The rules as they stand in a prompt, or nothing."""
    rules = load(project_dir)
    lines = [f"- “{w['word']}” means: {w['means']}" for w in rules["words"]]
    decided = house.load(project_dir)
    if (month := decided["year_starts"]) != 1:
        lines.append(_BOOK_YEAR.format(first=f"1 {calendar.month_name[month]}", ahead=month - 1))
    if starts := decided["week_starts"]:
        ahead, day = 7 - starts, _DAYS[starts]
        lines.append(
            f"- A week begins on {day}, everywhere a week is meant: write date_trunc('week', d + INTERVAL {ahead} DAY) - INTERVAL {ahead} DAY, "
            f"in the drill too. Weekdays are numbered from there, \"1 {day}\".")
    lines += [f"- The group “{g['name']}” holds the accounts {g['accounts']} and no others." for g in rules["groups"]]
    return "\n".join(lines)


def on_overdue(project_dir: Path | None, tables: Iterable[str]) -> str:
    """How what is overdue is counted, for a plan where ``tables`` has the invoices. The ready answers follow it by themselves."""
    if past_balances.INVOICES not in tables:
        return ""
    against = "the customer's oldest invoice first" if house.load(project_dir)["payments"] == "oldest" else "the invoice they were posted on"
    return ("Unless the company has said otherwise, an invoice is overdue from the day after its due date: one that is due on the day itself "
            f"is not overdue. Payments and credit notes are counted against {against}. What a customer has overdue is the sum of what is "
            "unpaid on such invoices, never the balance less the invoices that are not yet due.")


def other_weeks(project_dir: Path, locale: str) -> list[dict[str, str]]:
    """The saved answers whose own calculation begins a week on another day than the company does now."""
    starts, out = house.load(project_dir)["week_starts"], []
    for a in answers.list_answers(project_dir):
        for model in a.get("models") or []:
            file = Path(project_dir) / "transform" / f"{str(model).replace('.', '/', 1)}.sql"
            if file.is_file() and week_in(file.read_text(encoding="utf-8")) not in (None, starts):
                out.append({"slug": a["slug"], "title": pick(a.get("title"), locale)})
                break
    return out


def about(project_dir: Path | None, *texts: str | None) -> bool:
    """Whether one of the rules is about a word that is in ``texts``."""
    said = " ".join(t for t in texts if t).casefold()
    rules = load(project_dir)
    names = [w["word"] for w in rules["words"]] + [g["name"] for g in rules["groups"]]
    # "forfalt" is the rule for "forfalte" too.
    return any(re.search(rf"\b{re.escape(n.casefold())}", said) for n in names)


def accounts(conn, project_dir: Path, user: dict) -> list[dict]:
    """The chart of accounts the books have, ``[{"number", "name"}]``, as ``user`` may read it. Empty without books."""
    try:
        got = answers.read_rows(conn, "SELECT account_number, any_value(account_name) FROM bronze.acc_ledger_account "
                                      "WHERE account_number IS NOT NULL GROUP BY 1 ORDER BY 1", user)
    except Exception:  # noqa: BLE001 - a company without books has no accounts to show
        return []
    return [{"number": int(n), "name": str(name or "")} for n, name in got["rows"] if str(n).isdigit()]
