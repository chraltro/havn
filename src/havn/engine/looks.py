"""How the company's dashboards look: colours, a background, a font and how amounts are written, under names of their own.

They are kept in one readable file, ``simple/looks.yml``. The one under ``company`` goes for every dashboard, answer
and report that has not chosen another; a dashboard can name one of the others, or have colours of its own.

A theme file from Power BI can be read into one (:func:`read_power_bi`). What havn has no place for is named, not
quietly dropped.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

import yaml

from havn.engine.dashboards import look as drawn
from havn.engine.dashboards.themes import FONTS
from havn.engine.dashboards.widget import config_of

MOST_COLOURS, MOST_LOOKS, MOST_NAME, MOST_FILE = 8, 40, 60, 2_000_000
#: How amounts can be written: with whole kroner, two decimals, or in thousands or millions.
AMOUNTS = ("whole", "ore", "thousand", "million")
#: In place of a look: the way havn itself looks.
NONE = "none"
_HEX = re.compile(r"#[0-9a-f]{6}")
_FONT = re.compile(r"[\w][\w .&+'-]{0,59}")


class LookError(ValueError):
    """The words for it are ``looks.<reason>`` in wizard/copy.py."""


def hexed(value: Any) -> str | None:
    """``#rrggbb`` for a colour written that way, short, without its ``#`` or with an alpha; None for anything else."""
    text = str(value or "").strip().lower().removeprefix("#")
    if re.fullmatch(r"[0-9a-f]{3}", text):
        text = "".join(c * 2 for c in text)
    return f"#{text[:6]}" if re.fullmatch(r"[0-9a-f]{6}([0-9a-f]{2})?", text) else None


def _font(value: Any) -> str | None:
    """The first name in a font setting, which may be a list of them with quotes."""
    text = str(value or "").split(",")[0].strip().strip("'\"").strip()
    return text if _FONT.fullmatch(text) else None


def checked(raw: Any) -> dict:
    """A look with what is chosen in it. :class:`LookError` for a value that is none."""
    if not isinstance(raw, dict):
        raise LookError("unknown")
    name = " ".join(str(raw.get("name") or "").split())
    if not name or len(name) > MOST_NAME:
        raise LookError("name")
    out: dict[str, Any] = {"name": name}
    colours = raw.get("colors") or []
    if not isinstance(colours, list) or len(colours) > MOST_COLOURS:
        raise LookError("colours")
    read = [hexed(c) for c in colours]
    if None in read:
        raise LookError("colour")
    if read:
        out["colors"] = list(dict.fromkeys(read))
    for key in ("background", "text", "accent"):
        if raw.get(key) in (None, ""):
            continue
        out[key] = hexed(raw[key])
        if out[key] is None:
            raise LookError("colour")
    if raw.get("font") not in (None, ""):
        out["font"] = _font(raw["font"])
        if out["font"] is None:
            raise LookError("font")
    for key, words in (("fallback", FONTS), ("amounts", AMOUNTS)):
        if raw.get(key) in (None, ""):
            continue
        if raw[key] not in words:
            raise LookError("unknown")
        out[key] = raw[key]
    return out


def path(project_dir: Path) -> Path:
    return Path(project_dir) / "simple" / "looks.yml"


def load(project_dir: Path | None) -> dict:
    """``{"company": id or None, "looks": {id: look}}``. What makes no sense in the file counts as absent."""
    out: dict[str, Any] = {"company": None, "looks": {}}
    try:
        raw = yaml.safe_load(path(project_dir).read_text(encoding="utf-8")) if project_dir is not None else None
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return out
    if not isinstance(raw, dict):
        return out
    for key, value in (raw.get("looks") if isinstance(raw.get("looks"), dict) else {}).items():
        try:
            out["looks"][str(key)] = checked(value)
        except LookError:
            continue
    if str(raw.get("company")) in out["looks"]:
        out["company"] = str(raw["company"])
    return out


def _write(project_dir: Path, kept: dict) -> dict:
    at = path(project_dir)
    at.parent.mkdir(parents=True, exist_ok=True)
    tmp = at.with_name(f".{at.name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(yaml.safe_dump(kept, sort_keys=False, allow_unicode=True), encoding="utf-8")
    os.replace(tmp, at)
    return load(project_dir)


def _id(name: str, taken) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower().translate(str.maketrans("æøå", "eoa"))).strip("-") or "look"
    base = f"look-{base}" if base == NONE else base
    return next(i for i in (base, *(f"{base}-{n}" for n in range(2, MOST_LOOKS + 3))) if i not in taken)


def save(project_dir: Path, look: Any, look_id: str | None = None) -> tuple[str, dict]:
    """Keep a look, new or in place of the one it was, and ``(its id, all of them)``."""
    clean, now = checked(look), load(project_dir)
    if look_id is None:
        if len(now["looks"]) >= MOST_LOOKS:
            raise LookError("many")
        look_id = _id(clean["name"], now["looks"])
    elif look_id not in now["looks"]:
        raise LookError("gone")
    now["looks"][look_id] = clean
    return look_id, _write(project_dir, now)


def delete(project_dir: Path, look_id: str) -> dict:
    now = load(project_dir)
    now["looks"].pop(look_id, None)
    if now["company"] == look_id:
        now["company"] = None
    return _write(project_dir, now)


def choose(project_dir: Path, look_id: str | None) -> dict:
    """Which of them is the company's."""
    now = load(project_dir)
    if look_id is not None and look_id not in now["looks"]:
        raise LookError("gone")
    return _write(project_dir, {**now, "company": look_id})


# ---------------------------------------------------------------------------
# What it is drawn with
# ---------------------------------------------------------------------------


def _apart(one: str, other: str) -> float:
    return sum((a - b) ** 2 for a, b in zip(drawn.rgb(one), drawn.rgb(other))) ** 0.5


def _mixed(one: str, other: str, share: float) -> str:
    return "#" + "".join(f"{round(a * share + b * (1 - share)):02x}" for a, b in zip(drawn.rgb(one), drawn.rgb(other)))


#: Contrast to the dark page below which a line of a colour is hard to see. A light page shows the colour as it was given.
_DIM = 1.8


def _seen(colour: str) -> str:
    """``colour``, and in its place on a dark page a lighter one where it would hardly be seen there."""
    dark = drawn.PAGES[1]
    both = re.findall(r"#[0-9a-f]{6}", drawn.colour(colour) or colour)
    on_dark = drawn.on_page(dark, colour, _DIM)
    return both[0] if both[0] == on_dark else f"light-dark({both[0]}, {on_dark})"


def palette(colours: list[str]) -> list[str]:
    """Eight colours for the series of a chart: those chosen, then lighter and darker ones of them that can be told from
    the others. Each as :func:`.look.colour` writes it, so that it is seen on a light and on a dark page."""
    if not colours:
        return []
    out = list(colours)
    for least in (60, 30, 0):
        for share, into in ((0.55, "#ffffff"), (0.65, "#000000"), (0.35, "#ffffff"), (0.4, "#000000"), (0.75, "#ffffff"), (0.2, "#ffffff"), (0.25, "#000000"), (0.88, "#000000")):
            for colour in colours:
                made = _mixed(colour, into, share)
                if len(out) < MOST_COLOURS and made not in out and all(_apart(made, c) >= least for c in out):
                    out.append(made)
    return [_seen(c) for c in out]


def _ready(look: dict, look_id: str | None) -> dict:
    return {**look, "id": look_id, **({"palette": palette(look["colors"])} if look.get("colors") else {})}


def company(project_dir: Path | None) -> dict | None:
    """The company's look as the pages draw it, or None where nobody has made one."""
    now = load(project_dir)
    return _ready(now["looks"][now["company"]], now["company"]) if now["company"] else None


def of_theme(theme: dict | None, project_dir: Path | None) -> dict | None:
    """What a dashboard with ``theme`` stands on: the look it names or else the company's, with its own colours over it."""
    theme, now = theme or {}, load(project_dir)
    named = theme.get("look")
    look_id = None if named == NONE else named if named in now["looks"] else now["company"]
    base = dict(now["looks"][look_id]) if look_id else {}
    own = {k: v for k, v in (("colors", theme.get("colors")), ("amounts", theme.get("amounts")), ("font", theme.get("face"))) if v}
    if not base and not own:
        return None
    return _ready({**base, **own}, look_id)


def on_widget(config: dict | None, base: dict | None) -> dict:
    """``config`` with the colours of the look where nobody chose others, for the charts the server draws."""
    config = dict(config or {})
    if base and base.get("palette") and config.get("palette") in (None, "", "default"):
        config["palette"] = base["palette"]
    return config


_UNITS = {"thousand": "thousands", "million": "millions"}
_CELLS = {"ore": {"format": "#,##0.00"}, "thousand": {"units": "thousands", "decimals": 0}, "million": {"units": "millions", "decimals": 1}}
#: Numbers along an axis, and not what is counted.
_PERIOD = {"year", "quarter", "month", "week", "day", "date", "år", "kvartal", "måned", "uke", "dag"}
_NUMBER = re.compile(r"INT|DECIMAL|NUMERIC|DOUBLE|FLOAT|REAL", re.IGNORECASE)


_OWN = {"chart": ("numberFormat", "decimalPrecision", "displayUnits", "amounts"), "kpi": ("kpiValueFormat", "kpiDecimals", "displayUnits", "amounts"),
        "table": ()}


def chosen(widget: dict) -> bool:
    """Whether somebody has said for the widget itself how its numbers are written."""
    config = config_of(widget)
    return any(config.get(k) not in (None, "", "auto") for k in _OWN.get(str(widget.get("widget_type")), ()))


def written(widget: dict, columns: list[str], types: list[str], base: dict | None, amounts_in, other=lambda _: True) -> dict:
    """What a widget's settings get so that its amounts are written the way of the look: nothing where somebody has
    chosen for the widget itself, or where one of its numbers may not be an amount. ``amounts_in`` says it of a column, and
    ``other`` that a column is surely something else: thousands beside a number nobody knows the size of are misread."""
    how, kind, config = (base or {}).get("amounts"), widget.get("widget_type"), config_of(widget)
    if how not in _CELLS or kind not in ("chart", "kpi", "table"):
        return {}
    numbers = [c for c, t in zip(columns, types) if _NUMBER.search(str(t)) and (amounts_in(c) or not _PERIOD & set(c.lower().split("_")))]
    if kind == "table":
        formats = config.get("columnFormats") or {}
        # A name or a width says nothing of how the numbers are written.
        own = {c: f for c, f in formats.items() if set(f or {}) - {"name", "width", "align", "bar"}}
        if how != "ore" and any(not amounts_in(c) and not other(c) and not own.get(c) for c in numbers):
            return {}
        new = {c: {**(formats.get(c) or {}), **_CELLS[how]} for c in numbers if amounts_in(c) and not own.get(c)}
        return {"columnFormats": {**formats, **new}} if new else {}
    if chosen(widget) or not numbers or not all(map(amounts_in, numbers)):
        return {}
    if how == "ore":
        return {"decimalPrecision" if kind == "chart" else "kpiDecimals": 2}
    return {"displayUnits": _UNITS[how]}


# ---------------------------------------------------------------------------
# Power BI
# ---------------------------------------------------------------------------


def _page_of(theme: dict) -> str | None:
    """The colour of the page, which newer theme files have among the styles."""
    try:
        said = theme["visualStyles"]["page"]["*"]["background"][0]["color"]
        return hexed(said["solid"]["color"] if isinstance(said, dict) else said)
    except (KeyError, IndexError, TypeError):
        return None


def read_power_bi(text: str) -> tuple[dict, list[str]]:
    """A look from a theme file, and what is in the file that it has no place for."""
    try:
        theme = json.loads(text.removeprefix("\ufeff"))
    except (ValueError, RecursionError):
        raise LookError("file") from None
    if not isinstance(theme, dict) or not {"dataColors", "background", "foreground", "tableAccent", "textClasses", "visualStyles"} & set(theme):
        raise LookError("file")
    left: list[str] = []
    out: dict[str, Any] = {"name": " ".join(str(theme.get("name") or "Power BI").split())[:MOST_NAME] or "Power BI"}
    given = theme.get("dataColors") if isinstance(theme.get("dataColors"), list) else []
    colours = [c for c in map(hexed, given) if c]
    if len(colours) < len(given):
        left.append("dataColors: " + ", ".join(str(c)[:20] for c in given if not hexed(c))[:120])
    colours = list(dict.fromkeys(colours))
    out["colors"] = colours[:MOST_COLOURS]
    if len(colours) > MOST_COLOURS:
        left.append(f"dataColors {MOST_COLOURS + 1} - {len(colours)}")
    page = _page_of(theme)
    out["background"] = page or hexed(theme.get("background"))
    out["text"], out["accent"] = hexed(theme.get("foreground")), hexed(theme.get("tableAccent"))
    classes = theme.get("textClasses") if isinstance(theme.get("textClasses"), dict) else {}
    for name in sorted(classes, key=lambda n: n != "label"):
        style = classes[name] if isinstance(classes[name], dict) else {}
        for key, value in style.items():
            font, colour = (_font(value) if key == "fontFace" else None), (hexed(value) if key == "color" else None)
            if font and out.setdefault("font", font) == font or colour and (out["text"] or colour) == colour:
                out["text"] = out["text"] or colour
                continue
            left.append(f"textClasses.{name}.{key}")
    if out.get("background") == "#ffffff":
        # What both have where nothing is chosen. The page then follows the reader's light or dark view.
        del out["background"]
        if out["text"] and drawn.contrast(out["text"], "#ffffff") >= 12:
            out["text"] = None
    known = {"name", "dataColors", "background", "foreground", "tableAccent", "textClasses", "$schema", "visualStyles"}
    left += [str(k)[:60] for k in theme if k not in known]
    styles = theme.get("visualStyles")
    if isinstance(styles, dict):
        left += [f"visualStyles.{str(k)[:40]}" for k in styles if not (k == "page" and page and set(styles[k]) == {"*"} and set(styles[k]["*"]) == {"background"})]
    return checked({k: v for k, v in out.items() if v}), left
