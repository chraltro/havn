"""The in-app wiki: the user documentation in docs/, read from disk.

The pages have one source, docs/ at the root of the repository, which also
builds the website. A wheel carries a copy (hatch_build.py puts docs/ at
havn/wiki/pages and mkdocs.yml next to it); a source checkout or an editable
install reads docs/ itself.

The order and the categories of the wiki are the ``nav`` of mkdocs.yml. The
pages of a part (:mod:`havn.parts`) come after them.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from havn import parts

_HERE = Path(__file__).resolve().parent
_REPO = _HERE.parent.parent.parent


def _locate() -> tuple[Path, Path]:
    """The directory with the pages, and the mkdocs.yml that lists them."""
    if (_HERE / "mkdocs.yml").is_file():
        return _HERE / "pages", _HERE / "mkdocs.yml"
    return _REPO / "docs", _REPO / "mkdocs.yml"


PAGES_DIR, NAV_FILE = _locate()


def page_title(content: str) -> str:
    """The text of the first top-level heading, or an empty string."""
    for line in content.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


def _nav_entries() -> list[tuple[str, str]]:
    """(slug, category) for every page in the nav, in nav order."""
    try:
        config = yaml.safe_load(NAV_FILE.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return []
    entries: list[tuple[str, str]] = []
    for section in config.get("nav") or []:
        for category, items in section.items():
            for item in [items] if isinstance(items, str) else items:
                target = item if isinstance(item, str) else next(iter(item.values()))
                entries.append((target.removesuffix(".md"), category))
    return entries


def _files() -> dict[str, Path]:
    """Every page there is, by its slug."""
    folders = [PAGES_DIR, *parts.brought("wiki")]
    return {f.stem: f for folder in folders for f in sorted(folder.glob("*.md"))}


def list_pages() -> list[dict[str, str]]:
    """Slug, title and category of every page: nav order, then the rest by name."""
    files = _files()
    entries = [(slug, category) for slug, category in _nav_entries() if slug in files]
    listed = {slug for slug, _ in entries}
    entries += [(slug, "Other") for slug in files if slug not in listed]
    return [
        {
            "slug": slug,
            "title": page_title(files[slug].read_text(encoding="utf-8")) or slug.replace("-", " ").title(),
            "category": category,
        }
        for slug, category in entries
    ]


def read_page(slug: str) -> str | None:
    """The markdown of one page, or None when there is no such page."""
    path = _files().get(slug)
    return path.read_text(encoding="utf-8") if path else None
