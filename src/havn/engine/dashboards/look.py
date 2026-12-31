"""How a chart looks where someone has said it: colours, numbers at the marks, grid, lines at a value, the axes, the size of its text.

A model says it in a small set of words (:data:`SCHEMA`), and an answer file
keeps those words under ``chart.look``. A widget keeps the settings of the
shared chart engine in its ``config``, so the simple view, the engineer view
and reports draw the same thing from it. :func:`read` turns words into
settings, :func:`told` settings into words.

A colour with a name is one of the simple view's own, which can be read on a
light and a dark page. One given as a hex value is used as it is, except on a
page where it cannot be seen: there the nearest one that can takes its place,
and :func:`said` tells so.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from typing import Any

from havn.engine import account_names
from havn.engine.ai.spec import spec_of
from havn.engine.dashboards import numbered
from havn.engine.dashboards.chart_rows import READ
from havn.engine.dashboards.forms import SPLITS, default_form, metrics_of
from havn.engine.dashboards.widget import config_of
from havn.engine.rounding import rounded
from havn.engine.wizard.copy import t
from havn.engine.wizard.plans.definitions import concept
from havn.engine.wizard.plans.plan import column_labels

logger = logging.getLogger("havn.engine.dashboards")

#: Colours by name, as the variables both views have in light and in dark (frontend/src/charts/charts.css). Grey is
#: written out: its variable stands for what is left over, which has one place in the key to the colours.
COLOURS = {"teal": "var(--hv-1)", "orange": "var(--hv-2)", "blue": "var(--hv-3)", "yellow": "var(--hv-4)",
           "pink": "var(--hv-5)", "green": "var(--hv-6)", "purple": "var(--hv-7)", "red": "var(--hv-8)",
           "grey": "light-dark(#7b8088, #8b9098)", "black": "var(--havn-text)"}
#: The same words among colours that follow the number. Between green and red the usual yellow is brown.
SCALED = {"green": "light-dark(#2b9348, #3fb160)", "yellow": "light-dark(#f0b400, #f5c542)",
          "red": "light-dark(#d62839, #f0525f)"}
#: What the variables are on paper and in an e-mail.
ON_PAPER = {"var(--hv-1)": "#17907a", "var(--hv-2)": "#d95a1a", "var(--hv-3)": "#257de0", "var(--hv-4)": "#a97a00",
            "var(--hv-5)": "#d8528f", "var(--hv-6)": "#4d8b12", "var(--hv-7)": "#7a4fd8", "var(--hv-8)": "#c93a3a",
            "var(--havn-text)": "#0b0e14"}

#: The page a chart stands on, light and dark.
PAGES = ("#ffffff", "#0c1014")
#: Contrast to the page below which a mark is not seen, and what one gets that takes its place.
UNSEEN, SEEN = 1.4, 3.0

MAX_COLOURS, MAX_LINES, MAX_TEXT, MAX_STEPS = 200, 5, 80, 7

#: Words of a look, each with the setting it stands for.
SETTINGS = {"colors": "seriesColors", "palette": "palette", "scale": "valueColors",
            "values": "showDataLabels", "grid": "showGridlines",
            "legend": "showLegend", "legend_at": "legendPosition", "lines": "referenceLines", "x_title": "xAxisLabel", "y_title": "yAxisLabel",
            "min": "yMin", "max": "yMax", "one_chart": "oneChart", "text": "textSize",
            "amounts": "amounts", "figure": "showFigure", "subtotals": "subtotalBy",
            "map_view": "mapView", "map_by": "mapBy", "map_names": "mapNames",
            "transparent": "seeThrough"}
#: The sizes the text of a chart can have besides its usual one.
TEXT_SIZES = ("small", "large", "huge")
#: Where the key to the colours can stand.
PLACES = ("top", "right", "bottom", "left")
#: What a map can be divided into, and the pieces of the world that have a name of their own.
MAP_AREAS = ("circles", "continent", "country", "region", "municipality")
MAP_VIEWS = ("world", "europe", "nordics", "north_america", "south_america", "asia", "africa", "oceania")
#: What only the engineer view has a field for, as a model may name it.
ELSEWHERE = ("format", "dates", "axis", "labels", "tooltip", "stack_totals", "grid_style", "bands", "rules", "columns", "totals",
             "clicks", "filters", "links", "places", "sql")
#: How amounts can be written. In whole kroner where nobody has said.
AMOUNTS = ("whole", "ore", "thousand", "million")
#: Among the colours by name: those given before are taken back.
ALL = "*"
_WORDS = {v: k for k, v in SETTINGS.items()}

#: What each form has no place for. A figure and a table have no chart at all.
_NOT_IN = {"pie": ("grid", "lines", "x_title", "y_title", "min", "max"),
           "bars": ("palette", "legend", "legend_at", "x_title", "y_title", "min", "max")}

#: What there is to say of a map only.
_ON_MAPS = ("map_view", "map_by", "map_names", "transparent")
#: Charts where each mark has one number, and with it a colour that can follow the number.
_ONE_EACH = ("column", "bar", "bars", "pie", "donut", "treemap", "funnel", "map", "heatmap")

_BY_ITSELF: dict[str, dict] = {"pie": {"grid": False}, "bars": {"grid": False, "values": True}}

_COLOUR = {"type": "string", "maxLength": 20}
_NUMBER, _TEXT, _CHOICE = ({"type": [kind, "null"]} for kind in ("number", "string", "boolean"))
SCHEMA = {
    "type": ["object", "null"], "additionalProperties": False,
    "properties": {
        "colors": {"type": ["array", "null"], "items": {
            "type": "object", "required": ["color"], "additionalProperties": False,
            "properties": {"of": {"type": ["string", "null"], "maxLength": 200}, "color": _COLOUR}}},
        "palette": {"type": ["array", "null"], "items": _COLOUR},
        "scale": {"type": ["object", "null"], "required": ["colors"], "additionalProperties": False, "properties": {
            "colors": {"type": "array", "items": _COLOUR},
            "limits": {"type": ["array", "null"], "items": {"type": "number"}}}},
        "values": _CHOICE, "grid": _CHOICE, "legend": _CHOICE, "figure": _CHOICE,
        "legend_at": {"type": ["string", "null"], "enum": [*PLACES, None]},
        "lines": {"type": ["array", "null"], "items": {
            "type": "object", "required": ["value"], "additionalProperties": False,
            "properties": {"value": {"type": "number"}, "label": {**_TEXT, "maxLength": 200},
                           "color": {"type": ["string", "null"], "maxLength": 20}}}},
        "x_title": {**_TEXT, "maxLength": 200}, "y_title": {**_TEXT, "maxLength": 200},
        "min": _NUMBER, "max": _NUMBER, "one_chart": _CHOICE,
        "text": {"type": ["string", "null"], "enum": [*TEXT_SIZES, None]},
        "amounts": {"type": ["string", "null"], "enum": [*AMOUNTS, None]}, "subtotals": {**_TEXT, "maxLength": 200},
        "map_view": {**_TEXT, "maxLength": 80}, "map_names": _CHOICE,
        "transparent": {"type": ["number", "null"]},
        "map_by": {"type": ["string", "null"], "enum": [*MAP_AREAS, None]},
        "auto": {"type": ["array", "null"], "items": {"type": "string", "enum": list(SETTINGS)}},
    },
}


# ---------------------------------------------------------------------------
# Colours
# ---------------------------------------------------------------------------


def rgb(hexed: str) -> tuple[int, int, int]:
    return int(hexed[1:3], 16), int(hexed[3:5], 16), int(hexed[5:7], 16)


def _light(hexed: str) -> float:
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (v / 255 for v in rgb(hexed)))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(one: str, other: str) -> float:
    high, low = sorted((_light(one), _light(other)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def on_page(page: str, hexed: str, least: float = UNSEEN) -> str:
    """``hexed`` where it can be seen on ``page``, else the same colour as far from the page as it takes."""
    if contrast(hexed, page) >= least:
        return hexed
    away = rgb("#000000" if _light(page) > 0.5 else "#ffffff")
    for share in range(5, 101, 5):
        mixed = "#" + "".join(f"{round(c + (a - c) * share / 100):02x}" for c, a in zip(rgb(hexed), away))
        if contrast(mixed, page) >= SEEN:
            break
    return mixed


def colour(word: Any) -> str | None:
    """The setting for a colour given by name or as a hex value; None for anything else."""
    text = str(word or "").strip().lower()
    if text in COLOURS or text == "gray":
        return COLOURS["grey" if text == "gray" else text]
    if re.fullmatch(r"#[0-9a-f]{3}", text):
        text = "#" + "".join(c * 2 for c in text[1:])
    if re.fullmatch(r"light-dark\(#[0-9a-f]{6}, #[0-9a-f]{6}\)", text):
        # One of these, chosen again.
        return text
    if not re.fullmatch(r"#[0-9a-f]{6}", text):
        return None
    on = [on_page(page, text) for page in PAGES]
    return text if on == [text, text] else f"light-dark({on[0]}, {on[1]})"


def own_colours(config: dict | None) -> list[str]:
    """The colours in a widget's settings that are not havn's own, as the simple view stores them."""
    found = [*((config or {}).get("seriesColors") or {}).values(), *((config or {}).get("palette") or [])] if config else []
    return [str(c) for c in found if c and c not in COLOURS.values()]


def _given(setting: Any) -> str:
    """The word a colour was given as; the setting itself for one the engineer view has set."""
    for name, value in (*COLOURS.items(), *SCALED.items()):
        if value == setting:
            return name
    pair = re.findall(r"#[0-9a-f]{6}", str(setting))
    return next((c for c in pair if colour(c) == setting), str(setting))


def on_paper(setting: Any) -> str | None:
    """The one hex value of a colour setting where there are no variables and no dark page."""
    text = str(setting or "")
    found = re.search(r"#[0-9a-fA-F]{6}", text)
    return ON_PAPER.get(text) or (found[0] if found else None)


# ---------------------------------------------------------------------------
# From words to settings, and back
# ---------------------------------------------------------------------------


def _names(shape: dict) -> dict[str, str]:
    """Every word an answer has for its numbers, lower case, with the metric it is for."""
    metrics = metrics_of(shape)
    out = {word: m for m in metrics for word in (m.lower(), m.lower().replace("_", " "))}
    for locale in ("nb", "en"):
        labels = column_labels(shape, locale)
        for m in metrics:
            if labels.get(m.lower()):
                out.setdefault(labels[m.lower()].lower(), m)
    return out


#: The same number a year apart, however it is put: a colour for "Resultat i fjor" is for "Resultat året før" too.
_BEFORE = re.compile(r"\b(i fjor|fjoråret|fjorårets|(det )?året før|året i forveien|(i )?forrige år|(the )?(last|previous|prior|prev) year|(the )?year before)\b")
_NOW = re.compile(r"\b(hittil i år|så langt i år|i år|(so far )?this year|current year|year to date)\b")


def which_year(text: str) -> tuple[str, str | None]:
    """``(the number itself, "before" or "now" for the year it is of)`` in what someone calls it."""
    text = " ".join(text.lower().replace("_", " ").split())
    for year, words in (("before", _BEFORE), ("now", _NOW)):
        if words.search(text):
            return " ".join(words.sub(" ", text).split()), year
    return text, None


def _metric_called(name: str, shape: dict) -> str | None:
    """The one of the answer's numbers that ``name`` stands for, though the answer calls it something else.

    A colour can be asked for before the number is made, by a name that it then does not get.
    """
    asked, year = which_year(name)
    if year is None:
        return _alike(asked, shape)
    called: dict[str, list] = {}
    for word, metric in _names(shape).items():
        called.setdefault(metric, []).append(which_year(word))
    # A number that says nothing of the year is this year's, when there is one from the year before beside it.
    years = {m: "before" if any(y == "before" for _, y in words) else "now" for m, words in called.items()}
    alike = [m for m in called if years[m] == year] if "before" in years.values() else []
    same = [m for m in alike if any(what == asked for what, _ in called[m])]
    return next(iter(same if len(same) == 1 else alike), None) if len(same) == 1 or len(alike) == 1 else None


def _alike(asked: str, shape: dict) -> str | None:
    """The only one of the answer's numbers that ``asked`` can be: "sales" for "Sales (NOK thousand)"."""
    called: dict[str, list[str]] = {}
    for word, metric in _names(shape).items():
        if word.replace(" ", "_") != metric.lower():
            called.setdefault(metric, []).append(re.sub(r"\([^)]*\)", " ", word))
    key, words = concept(asked), set(re.findall(r"\w+", asked))
    tries = [lambda names: key is not None and any(concept(n) == key for n in names),
             lambda names: any(words <= set(re.findall(r"\w+", n)) for n in names)]
    for fits in tries if words else []:
        same = [m for m, names in called.items() if fits(names)]
        if len(same) == 1:
            return same[0]
    return None


def has_year_before(shape: dict) -> bool:
    """Whether the answer holds a year against the one before it: one of its numbers is last year's, and one is not."""
    years = {metric: False for metric in metrics_of(shape)}
    for word, metric in _names(shape).items():
        years[metric] |= which_year(word)[1] == "before"
    return len(set(years.values())) == 2


def _line(text: Any) -> str:
    return " ".join(str(text or "").split())[:MAX_TEXT]


def _number(value: Any) -> Any:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _column(word: str, shape: dict) -> str:
    """The column of ``shape`` whose heading, in either language, is ``word``; else the word as it was said."""
    headed = {str(label).lower(): name for locale in ("en", "nb") for name, label in column_labels(shape, locale).items()}
    return next((d for d in spec_of(shape).dimensions if str(d).lower() == headed.get(word.lower(), word.lower())), word)


def read(raw: Any, shape: dict) -> tuple[dict, list[str]]:
    """``(settings, colours nobody could read)`` for what was said of the look of the answer ``shape``.

    A setting that is None goes back to what havn chooses. A colour is of one of
    the answer's numbers, or of a name in the data as it was written.
    """
    if not isinstance(raw, dict):
        return {}, []
    out: dict[str, Any] = {SETTINGS[k]: None for k in raw.get("auto") or [] if k in SETTINGS}
    unread: list[str] = []

    def colour_of(word: Any) -> str | None:
        found = colour(word)
        if found is None and word:
            unread.append(str(word)[:MAX_TEXT])
        return found

    known, colours = _names(shape), {}
    for c in (raw.get("colors") or [])[:MAX_COLOURS]:
        found = colour_of(c.get("color"))
        of = _line(c.get("of"))
        # With one number and no names in the chart, whatever it was called is that number.
        whole = not of or (len(metrics_of(shape)) == 1 and not spec_of(shape).dimensions)
        own = next(iter(metrics_of(shape)), None) if whole else (
            known.get(of.lower()) or _metric_called(of, shape) or of)
        if found and own:
            colours[own] = found
        elif found:
            # A chart whose numbers have no name here: its first colour is the whole of it.
            out["palette"] = [found]
    if colours:
        # The usual colours again, but for these.
        out["seriesColors"] = {ALL: None, **colours} if "seriesColors" in out else colours
    if palette := [p for p in map(colour_of, (raw.get("palette") or [])[:MAX_COLOURS]) if p]:
        out["palette"] = palette
    if scale := _scale(raw.get("scale"), colour_of):
        out["valueColors"] = scale
    ticked = ("values", "grid", "legend", "one_chart", "figure", "map_names")
    out.update({SETTINGS[k]: raw[k] for k in ticked if isinstance(raw.get(k), bool)})
    if (through := _number(raw.get("transparent"))) is not None:
        out["seeThrough"] = round(min(100, max(0, through)))
    if raw.get("legend_at") in PLACES:
        # To move it is to show it.
        out.update({"showLegend": None, "legendPosition": raw["legend_at"]})
    if raw.get("map_by") in MAP_AREAS:
        out["mapBy"] = raw["map_by"]
    if view := _line(raw.get("map_view")):
        out["mapView"] = view.lower() if view.lower() in MAP_VIEWS else view
    if raw.get("text") in TEXT_SIZES:
        out["textSize"] = raw["text"]
    if raw.get("amounts") in AMOUNTS:
        out["amounts"] = raw["amounts"]
    lines = [{"value": line["value"], "label": _line(line.get("label")), "style": "dashed",
              **({"color": found} if (found := colour_of(line.get("color"))) else {})}
             for line in (raw.get("lines") or [])[:MAX_LINES] if _number(line.get("value")) is not None]
    if lines:
        out["referenceLines"] = lines
    out.update({SETTINGS[k]: _line(raw[k]) for k in ("x_title", "y_title") if _line(raw.get(k))})
    if by := _line(raw.get("subtotals")):
        out[SETTINGS["subtotals"]] = _column(by, shape)
    limits = {SETTINGS[k]: raw[k] for k in ("min", "max") if _number(raw.get(k)) is not None}
    if len(limits) < 2 or limits["yMin"] < limits["yMax"]:
        out.update(limits)
    return out, unread


def _scale(raw: Any, colour_of: Any) -> dict | None:
    """Colours from the lowest number to the highest, with the numbers between them where somebody gave those."""
    given = raw if isinstance(raw, dict) else {}
    words = [str(w or "").strip().lower() for w in (given.get("colors") or [])[:MAX_STEPS]]
    colours = [c for w in words if (c := SCALED.get(w) or colour_of(w))]
    if len(colours) < 2:
        return None
    limits = sorted({float(n) for v in given.get("limits") or [] if (n := _number(v)) is not None})[:len(colours) - 1]
    return {"colors": colours[:len(limits) + 1], "limits": limits} if limits else {"colors": colours}


def _with_whole(config: dict, settings: dict) -> dict:
    """``settings``, where new colours for the whole take the place of those that follow the number."""
    whole = settings.get("palette") or ALL in (settings.get("seriesColors") or {})
    gone = whole and config.get("valueColors") and "valueColors" not in settings
    return {**settings, "valueColors": None} if gone else settings


def merged(config: dict, settings: dict) -> dict:
    """``config`` with ``settings`` on top: a colour for one name leaves the others' alone, None takes away."""
    out = dict(config)
    for key, value in _with_whole(config, settings).items():
        if value is None:
            out.pop(key, None)
        elif key == "seriesColors":
            was = {} if ALL in value else out.get(key) or {}
            out[key] = {n: c for n, c in {**was, **value}.items() if n != ALL}
            if not out[key]:
                del out[key]
        else:
            out[key] = value
    return out


#: What the simple view can set on a chart or a table with a query of its own.
_BY_HAND = ("colors", "scale", "values", "legend", "legend_at", "text", *_ON_MAPS, "auto")


def by_hand(config: dict, raw: dict) -> tuple[dict, list[str]]:
    """``(config with the look on it, colours nobody could read)`` for a widget with a query of its own.

    Only what is named is touched, since the engineer view may have set more. A colour that is empty takes away the
    one of that name.
    """
    said = {k: raw[k] for k in _BY_HAND if k in raw}
    said["auto"] = [k for k in raw.get("auto") or [] if k in _BY_HAND and k != "colors"]
    colours = [c for c in raw.get("colors") or [] if isinstance(c, dict) and _line(c.get("of"))]
    settings, unread = read({**said, "colors": colours}, {})
    out = merged(config, settings)
    gone = {_line(c["of"]) for c in colours if not c.get("color")}
    if gone and out.get("seriesColors"):
        out["seriesColors"] = {n: c for n, c in out["seriesColors"].items() if n not in gone}
    return out, unread


def news(settings: dict, config: dict) -> dict:
    """The part of ``settings`` that ``config`` does not have already."""
    out = {k: v for k, v in _with_whole(config, settings).items() if (k in config if v is None else config.get(k) != v)}
    if out.get("seriesColors"):
        was = config.get("seriesColors") or {}
        gone = ALL in out["seriesColors"] and bool(set(was) - set(out["seriesColors"]))
        out["seriesColors"] = {n: c for n, c in out["seriesColors"].items() if (gone if n == ALL else gone or was.get(n) != c)}
    return {k: v for k, v in out.items() if v != {}}


def of_config(config: dict | None) -> dict:
    """The part of a widget's ``config`` that is its look."""
    return {k: v for k, v in (config or {}).items() if k in _WORDS and v is not None}


#: Settings only the engineer view has a field for, by the kind of widget they are for: how numbers and dates are
#: written, the parts of an axis, the number card and the rules that colour a table.
_DETAILS = {
    "chart": ("numberFormat", "decimalPrecision", "currency", "dateFormat", "dataLabelFormat", "dataLabelPosition",
              "gridlineStyle", "gridlineColor", "hideXLabels", "hideYLabels", "referenceBands", "nullHandling",
              "comboBarColumns", "rightColumns", "min", "max", "target", "color", "totalBars", "stepColors", "displayUnits",
              "labelSeries", "colorNames", "tipColumns", "tipShare", "tipTotal",
              "axisFormat", "logScale", "labelAngle", "stackTotals", "mapLevel", "mapCountry"),
    "kpi": ("value_column", "comparison_column", "noComparison", "prefix", "suffix", "currency", "kpiValueFormat", "kpiDecimals",
            "kpiSubtitle", "kpiConditionalRules", "displayUnits", "kpiColor", "kpiAlign", "lowIsGood", "kpiChange"),
    "table": ("conditionalRules", "showSummary", "nullHandling", "columnFormats", "tableHead", "tableStripes"),
}
#: What a setting is before anybody has touched it.
_UNTOUCHED = ("", "auto", "gap", "solid", "above", "value", [], {})


def _touched(value: Any) -> bool:
    """Whether somebody has set this. Nought is a choice like any other: no decimals, or an axis from 0."""
    return value is not None and value is not False and value not in _UNTOUCHED


#: Words of a look that the simple view's own bars have no place for.
_NOT_ON_BARS = ("xAxisLabel", "yAxisLabel", "yMin", "yMax")


def given_names(config: dict | None) -> dict:
    """What somebody has called the columns of a widget: in the builder, or for the column of a table."""
    given = config or {}
    visual, formats = given.get("_visual"), given.get("columnFormats")
    return {**((visual.get("columnDisplayNames") or {}) if isinstance(visual, dict) else {}),
            **{c: str(f["name"]) for c, f in (formats if isinstance(formats, dict) else {}).items() if isinstance(f, dict) and f.get("name")}}


def details_of(config: dict | None, kind: str, form: str | None = None, chart: str | None = None) -> dict:
    """What someone has set in the engineer view that the simple view's own drawing of ``form`` does not follow."""
    given = config or {}
    out = {k: given[k] for k in _DETAILS.get(kind, ()) if _touched(given.get(k))}
    if form == "bars":
        out.update({k: given[k] for k in _NOT_ON_BARS if _touched(given.get(k))})
    if chart in ("pie", "donut") and given.get("dataLabelFormat") == "value":
        # These say the share as well until someone chooses.
        out["dataLabelFormat"] = "value"
    named = given_names(given)
    return {**out, **({"_visual": {"columnDisplayNames": named}} if named else {})}


def _splits(form: str | None, shape: dict) -> bool:
    """Whether ``form`` gives each name in the data a colour of its own."""
    return form == "pie" or (form in SPLITS and bool(spec_of(shape).dimensions))


def spread(settings: dict, form: str | None, shape: dict) -> dict:
    """``settings`` with one colour for a whole chart put where ``form`` finds it.

    A chart of one number keeps it with the number. One with a colour per name takes it as the only colour of its
    palette, which is drawn as shades of it: the same one on every name would leave nothing to tell them apart by.
    """
    metrics, own, palette = metrics_of(shape), settings.get("seriesColors") or {}, settings.get("palette")
    out = dict(settings)
    if _splits(form, shape):
        whole = [c for n, c in own.items() if n in metrics and c]
        if whole:
            out["seriesColors"] = {n: c for n, c in own.items() if n not in metrics}
            if not any(n != ALL for n in out["seriesColors"]):
                del out["seriesColors"]
            out["palette"] = palette or whole[:1]
    elif isinstance(palette, list) and len(palette) == 1 and len(metrics) == 1:
        del out["palette"]
        out["seriesColors"] = {**own, metrics[0]: palette[0]}
    return out


def _page_look(widgets: list[dict]) -> tuple[str, list[str], str | None]:
    """What the widgets of a dashboard have in common: ``(background, the colours of its charts, "thousand" or "million")``."""
    def drawn(config: dict) -> list[str]:
        palette = config.get("palette")
        return list(dict.fromkeys(str(c) for c in [*(config.get("seriesColors") or {}).values(), *(palette if isinstance(palette, list) else [])] if c))

    def size(config: dict) -> str | None:
        written = [config.get("numberFormat"), config.get("kpiValueFormat"),
                   *((f or {}).get("format") for f in (config.get("columnFormats") or {}).values() if isinstance(f, dict))]
        by = {how: any(re.search(rf"[0#]{commas}(\s|$|\")", str(f or "").split(";")[0]) for f in written) for how, commas in (("thousand", ","), ("million", ",,"))}
        return next((how for how in by if config.get("amounts") == how or by[how]), None)

    configs = [config_of(w) for w in widgets if w.get("widget_type") in ("chart", "kpi", "table")]
    charts = [colours for w in widgets if w.get("widget_type") == "chart" and (colours := drawn(config_of(w)))]
    # One colour per name is that chart's own, until another chart wears one of them too.
    worn = Counter(c for colours in charts for c in colours)
    charts = [colours for colours in charts if len(colours) == 1 or len(charts) > 1 and any(worn[c] > 1 for c in colours)]
    best = Counter(c.get("bgColor") or "" for c in configs).most_common(1)
    background = best[0][0] if best and best[0][1] * 2 >= len(configs) else ""
    order: list[str] = []
    if charts and len(charts) * 2 >= sum(w.get("widget_type") == "chart" for w in widgets):
        # Each chart counts once for its first colour, so that one with many names does not decide alone.
        order = [c for c, _ in Counter(colours[0] for colours in charts).most_common()]
        order += [c for c, _ in Counter(c for colours in charts for c in colours).most_common() if c not in order]
    sizes = Counter(filter(None, map(size, configs))).most_common(1)
    return background, order[:8], sizes[0][0] if sizes and sizes[0][1] * 2 >= len(configs) else None


def of_page(widgets: list[dict]) -> dict:
    """What a new widget made by hand begins with, in the words of the editor: background, colours and number format."""
    background, colours, size = _page_look(widgets)
    formats = [f for w in widgets if (f := config_of(w).get("numberFormat"))]
    return {**({"bgColor": background} if background else {}), **({"palette": colours} if colours else {}),
            **({"numberFormat": max(set(formats), key=formats.count)} if size and formats else {})}


def of_board(widgets: list[dict], answer: dict, form: str | None = None) -> dict:
    """What a new tile on ``answer`` takes after the others: the colours they are drawn in, the background most of them
    have, and thousands or millions where they write those."""
    background, colours, size = _page_look(widgets)
    out: dict[str, Any] = {"bgColor": background} if background else {}
    asked = of_answer(answer)
    metrics = metrics_of(answer)
    if metrics and colours and not (asked.get("seriesColors") or asked.get("palette")):
        several = len(metrics) > 1 or _splits(form, answer)
        settings, _ = read({"palette": [_given(c) for c in colours]} if several else {"colors": [{"color": _given(colours[0])}]}, answer)
        out.update(spread(settings, form, answer))
    if size and "amounts" not in asked:
        out.update({k: v for k, v in read({"amounts": size}, answer)[0].items() if v})
    return out


#: A question that asks for amounts with every decimal, also one that a ready answer is the answer to.
_IN_ORE = re.compile(r"\b(?:med|på) ører?\b|\b(?:med|with|to) (?:to |two |2 |the )?(?:desimaler|decimals|(?:decimal|desimal) ?(?:places|plasser))\b|\bto the (?:cent|penny)\b", re.IGNORECASE)


def of_answer(answer: dict, form: str | None = None) -> dict:
    """The settings an answer's own chart was asked for with, for a chart shown as ``form`` or as the answer has it."""
    chart = answer.get("chart")
    settings = read(chart.get("look") if isinstance(chart, dict) else None, answer)[0]
    if not settings.get("amounts") and _IN_ORE.search(str(answer.get("goal") or "")):
        settings = {**settings, "amounts": "ore"}
    return of_config(merged({}, spread(settings, form or default_form(answer), answer))) if settings else {}


def told(config: dict | None, metrics: list[str] | None = None) -> dict | None:
    """The look of a widget in the words of a plan.

    For a model, ``metrics`` are the answer's numbers: any other name with a
    colour is a value from the data, and stays here. So do the texts of a
    widget that shows no answer (no ``metrics``, an empty list).
    """
    out: dict[str, Any] = {}
    for key, value in of_config(config).items():
        word = _WORDS[key]
        if metrics == [] and word in ("lines", "x_title", "y_title"):
            continue
        if word == "colors":
            value = [{"of": name, "color": _given(c)} for name, c in value.items() if c and (metrics is None or name in metrics)] or None
        elif word == "palette":
            value = [_given(c) for c in value] if isinstance(value, list) else None
        elif word == "scale":
            value = {"colors": [_given(c) for c in value.get("colors") or []], "limits": value.get("limits") or None}
        elif word == "lines":
            value = [{"value": line.get("value"), "label": line.get("label"),
                      "color": _given(line["color"]) if line.get("color") else None} for line in value]
        elif (word == "text" and value not in TEXT_SIZES) or (word == "amounts" and value not in AMOUNTS) or (
                word == "map_by" and value not in MAP_AREAS):
            value = None
        if value is not None:
            out[word] = value
    return out or None


# ---------------------------------------------------------------------------
# What cannot be done, and what is
# ---------------------------------------------------------------------------


def _one_each(form: str | None, shape: dict) -> bool:
    """Whether each mark of a chart has one number of its own, and so can have its colour from it."""
    if form is None or (shape.get("chart") or {}).get("kind") == "heatmap":
        return True
    return form in _ONE_EACH and len(metrics_of(shape)) < 2


def misplaced(settings: dict, form: str | None, shape: dict) -> list[str]:
    """The words of ``settings`` that ``form`` has no place for."""
    asked = [_WORDS[k] for k, v in settings.items() if v is not None]
    if form in ("figure", "table"):
        # The number itself can be written larger.
        return [w for w in asked if w not in (("amounts", "text") if form == "figure" else ("amounts", "figure", "subtotals"))]
    several = len(metrics_of(shape)) > 1
    away = ("subtotals", *_NOT_IN.get(str(form), ()), *(() if form in ("bars", "map") else _ON_MAPS),
            *(() if _one_each(form, shape) else ("scale",)))
    out = [w for w in asked if w in away and not (w == "palette" and several)]
    if settings.get("amounts") in ("thousand", "million") and several:
        # One of them may be a count.
        out.append("amounts")
    if "values" in asked and form == "bars" and not settings["showDataLabels"]:
        # Its numbers are how long the bars are: there is no axis to read them against.
        out.append("values")
    if settings.get("oneChart") and form == "bars" and several:
        # The other numbers stand beside the bars: lying bars have one scale.
        out.append("one_chart")
    return out


def absent(reader, settings: dict) -> list[str]:
    """The names someone gave a colour that are neither a number of ``reader``'s answer nor a name in its data."""
    asked = [n for n in settings.get("seriesColors") or {} if n not in (ALL, *metrics_of(reader.answer))]
    if not asked:
        return []

    # The pieces that are put together have a name of their own, and a year can be one too.
    held = {"andre", "other"}
    try:
        for dim in reader.spec.dimensions:
            got = [row[0] for row in reader.rows(reader.sql(dimensions=[dim], grain=None, order_by=[]), limit=READ)["rows"]]
            shown = numbered.names(got, dim in (reader.answer.get("numbered") or []), reader.locale, dim)
            held |= {str(name).strip().lower() for v in got for name in (v, shown.get(v, v), account_names.in_english(v, account=True))}
    except Exception:  # noqa: BLE001 - the chart itself says why it cannot be read
        logger.warning("Names in a chart could not be looked up", exc_info=True)
        return []
    return [n for n in asked if n.lower() not in held and not (reader.grain and re.fullmatch(r"\d{4}", n))]


def without(settings: dict, words: list[str] = (), names: list[str] = ()) -> dict:
    """``settings`` less the ``words`` that have no place and the colours of ``names`` that are not there."""
    out = {k: v for k, v in settings.items() if v is None or _WORDS[k] not in words}
    if names and out.get("seriesColors"):
        out["seriesColors"] = {n: c for n, c in out["seriesColors"].items() if n not in names}
        if not out["seriesColors"]:
            del out["seriesColors"]
    return out


def _colour_word(setting: str, locale: str) -> str:
    given = _given(setting)
    return t(f"colour.{given}", locale) if given in COLOURS else given


def _amount(value: Any, locale: str) -> str:
    text = f"{rounded(value, 2):,}".removesuffix(".00")
    return text.replace(",", "\u00a0").replace(".", ",") if locale == "nb" else text


def _scale_said(scale: dict, locale: str) -> str:
    names, limits = [_colour_word(c, locale) for c in scale["colors"]], scale.get("limits") or []
    if not limits:
        return t("look.scale", locale, colors=", ".join(names))
    parts = [t("look.scale_below", locale, color=names[0], value=_amount(limits[0], locale)),
             *(t("look.scale_from", locale, color=c, value=_amount(v, locale)) for c, v in zip(names[1:], limits))]
    return t("look.scale_limits", locale, parts=", ".join(parts))


def said(settings: dict, shape: dict, locale: str) -> list[str]:
    """``settings`` in plain words, one short sentence each."""
    labels, metrics, out = column_labels(shape, locale), metrics_of(shape), []
    for key, value in settings.items():
        word = _WORDS[key]
        if value is None:
            # New colours say by themselves that the old ones are gone.
            if word != "scale" or not (settings.get("seriesColors") or settings.get("palette")):
                out.append(t(f"look.auto_{word}", locale))
        elif word == "colors":
            if ALL in value:
                # New colours for all of it say by themselves that the old ones are gone.
                if not settings.get("palette") and not (len(metrics) == 1 and value.get(metrics[0])):
                    out.append(t("look.auto_colors", locale))
                value = {n: c for n, c in value.items() if n != ALL}
            whole = len(metrics) == 1 and list(value) == metrics
            out += [t("look.color", locale, color=_colour_word(c, locale)) if whole else
                    t("look.color_of", locale, name=labels.get(n.lower()) or n, color=_colour_word(c, locale))
                    for n, c in value.items()]
        elif word == "palette" and len(value) == 1:
            out.append(t("look.shades", locale, color=_colour_word(value[0], locale)))
        elif word == "palette":
            out.append(t("look.palette", locale, colors=", ".join(_colour_word(c, locale) for c in value), count=len(value)))
        elif word == "scale":
            out.append(_scale_said(value, locale))
        elif word in ("values", "grid", "legend", "one_chart", "figure", "map_names"):
            out.append(t(f"look.{word}_{'on' if value else 'off'}", locale))
        elif word in ("text", "amounts", "legend_at", "map_by") or (word == "map_view" and value in MAP_VIEWS):
            out.append(t(f"look.{word}_{value}", locale))
        elif word == "lines":
            out += [t("look.line_named" if line["label"] else "look.line", locale, value=_amount(line["value"], locale),
                      label=line["label"]) + (f" ({_colour_word(line['color'], locale)})" if line.get("color") else "")
                    for line in value]
        else:
            if word == "subtotals":
                value = (labels.get(str(value).lower()) or str(value).replace("_", " ")).lower()
            out.append(t(f"look.{word}", locale, value=_amount(value, locale) if word in ("min", "max") else value))
    return out + unseen(settings, locale)


def unseen(settings: dict, locale: str) -> list[str]:
    """One sentence for each colour that has another in its place on a light or a dark page."""
    used = [*(c for c in (settings.get("seriesColors") or {}).values() if c), *(settings.get("palette") or []),
            *((settings.get("valueColors") or {}).get("colors") or []),
            *(line["color"] for line in settings.get("referenceLines") or [] if line.get("color"))]
    out = []
    known = {*COLOURS.values(), *SCALED.values()}
    for c in dict.fromkeys(c for c in used if str(c).startswith("light-dark(") and c not in known):
        given, (light, dark) = _given(c), re.findall(r"#[0-9a-f]{6}", c)
        for page, stands in (("light", light), ("dark", dark)):
            if stands != given:
                out.append(t(f"look.unseen_{page}", locale, color=given, instead=stands))
    return out


def _in_one_colour(settings: dict, form: str | None, shape: dict, title: str, locale: str) -> tuple[dict, list[str]]:
    """Several colours for a chart that has room for one: it gets the first, and that is said."""
    palette, metrics = settings.get("palette") or [], metrics_of(shape)
    if len(palette) < 2 or len(metrics) != 1 or form in (None, "figure", "table") or _splits(form, shape):
        return settings, []
    out = {k: v for k, v in settings.items() if k != "palette"}
    out["seriesColors"] = {**(settings.get("seriesColors") or {}), metrics[0]: palette[0]}
    return out, [t("look.one_colour", locale, title=title, color=_colour_word(palette[0], locale))]


def _all_of_it(settings: dict, form: str | None, shape: dict) -> dict:
    """``settings`` where colours for the whole chart take the place of those single names had before."""
    own, metrics = settings.get("seriesColors") or {}, metrics_of(shape)
    if ALL not in own and (settings.get("palette") or (len(metrics) == 1 and own.get(metrics[0]))):
        return {**settings, "seriesColors": {ALL: None, **own}}
    return settings


def settle(raw: Any, shape: dict, form: str | None, title: str, locale: str, reader=None) -> tuple[dict, list[str]]:
    """``(settings, why some of it is not done)`` for what was said of a chart shown as ``form``.

    With a ``reader`` of the answer, the names that got a colour are looked up in the data.
    """
    settings, unread = read(raw, shape)
    settings, less = _in_one_colour(settings, form, shape, title, locale)
    settings = _all_of_it(spread(settings, form, shape), form, shape)
    if settings.get("oneChart") and form in ("line", "column", *SPLITS) and (len(metrics_of(shape)) < 2 or _splits(form, shape)):
        # It is one chart already.
        del settings["oneChart"]
    # What a form does by itself is nothing to say or to keep.
    settings = {k: v for k, v in settings.items() if v is None or v is not _BY_ITSELF.get(str(form), {}).get(_WORDS[k])}
    words = misplaced(settings, form, shape)
    if reader:
        names = absent(reader, settings)
    else:
        # An answer with no names in it has only its numbers to give a colour.
        own = (ALL, *metrics_of(shape)) if metrics_of(shape) and not spec_of(shape).dimensions else None
        names = [n for n in settings.get("seriesColors") or {} if own and n not in own and not re.fullmatch(r"\d{4}", n)]
    return without(settings, words, names), [*less, *refused(words, names, unread, title, form, locale)]


def refused(words: list[str], names: list[str], unread: list[str], title: str, form: str | None, locale: str) -> list[str]:
    """Why some of what was asked for a chart is not done, one sentence each."""
    out = []
    if words:
        out.append(t("look.no_place", locale, title=title, form=t(f"form.{form}", locale).lower(),
                     what=", ".join(t(f"look.word_{w}", locale) for w in dict.fromkeys(words))))
    out += [t("look.no_name", locale, name=n, title=title) for n in names]
    return out + [t("look.no_color", locale, color=c) for c in dict.fromkeys(unread)]


def elsewhere(words: Any, locale: str) -> str:
    """Where what a model has no field for is set, so that nobody is told that it cannot be done."""
    named = [w for w in dict.fromkeys(words if isinstance(words, list) else ()) if w in ELSEWHERE]
    return t("look.elsewhere", locale, what=", ".join(t(f"look.elsewhere_{w}", locale) for w in named)) if named else ""
