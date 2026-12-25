"""docs/ is one set of pages: the website and the in-app wiki."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from havn import wiki

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
PAGES = {p.stem: p.read_text(encoding="utf-8") for p in sorted(DOCS.glob("*.md"))}

FENCE = re.compile(r"^( *)```.*?^\1```", re.M | re.S)


def _prose(text: str) -> str:
    """The page without its fenced code blocks and code spans."""
    return re.sub(r"`[^`\n]*`", "``", FENCE.sub("", text))


def _anchors(text: str) -> set[str]:
    """Heading ids as Python-Markdown's toc extension makes them."""
    ids: list[str] = []
    for heading in re.findall(r"^#{1,6} +(.+)$", FENCE.sub("", text), re.M):
        heading = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", heading).replace("`", "").replace("*", "")
        slug = unicodedata.normalize("NFKD", heading).encode("ascii", "ignore").decode()
        slug = re.sub(r"[-\s]+", "-", re.sub(r"[^\w\s-]", "", slug).strip().lower())
        repeats = sum(1 for i in ids if re.fullmatch(rf"{re.escape(slug)}(_\d+)?", i))
        ids.append(f"{slug}_{repeats}" if repeats else slug)
    return set(ids)


@pytest.fixture
def client():
    from havn.server.app import app

    return TestClient(app)


def test_every_page_is_in_the_navigation_once():
    nav = yaml.safe_load((ROOT / "mkdocs.yml").read_text(encoding="utf-8"))["nav"]
    listed = [page for section in nav for pages in section.values() for page in pages]
    assert sorted(listed) == sorted(f"{slug}.md" for slug in PAGES)


@pytest.mark.parametrize("slug", PAGES)
def test_internal_links_resolve(slug):
    broken = []
    for target in re.findall(r"\]\(([^)\s]+)\)", _prose(PAGES[slug])):
        if re.match(r"https?://|mailto:", target):
            continue
        page, _, anchor = target.partition("#")
        linked = PAGES.get(page.removesuffix(".md")) if page else PAGES[slug]
        if (page and not page.endswith(".md")) or linked is None or (anchor and anchor not in _anchors(linked)):
            broken.append(target)
    assert not broken, f"docs/{slug}.md has links that lead nowhere: {broken}"


@pytest.mark.parametrize("slug", PAGES)
def test_lists_render_on_the_website(slug):
    """Python-Markdown reads a list right under a paragraph as part of it."""
    item = re.compile(r"^(\s*)([-*+]|\d+\.) ")
    glued = []
    previous = ""
    for line in FENCE.sub("", PAGES[slug]).splitlines():
        if item.match(line) and not line.startswith(" ") and previous and not previous.startswith(" "):
            if not item.match(previous):
                glued.append(line)
        # A wrapped line of an item is indented, so only the item itself and
        # its continuation lines may precede the next item directly.
        previous = line
    assert not glued, f"docs/{slug}.md needs a blank line before: {glued}"


def test_wiki_serves_the_docs_pages(client):
    assert wiki.PAGES_DIR == DOCS
    listed = client.get("/api/wiki").json()
    assert [p["slug"] for p in listed][:2] == ["index", "getting-started"]
    assert {p["slug"] for p in listed} == set(PAGES)
    assert all(p["title"] and p["category"] != "Other" for p in listed)
    for page in listed:
        assert client.get(f"/api/wiki/{page['slug']}").json()["content"] == PAGES[page["slug"]]
    assert client.get("/api/wiki/no-such-page").status_code == 404
    assert "masking" in {hit["slug"] for hit in client.get("/api/wiki/search/consistent_hash").json()}


def test_agent_prompt_carries_the_wiki_index(tmp_path):
    from havn.server.routes.agent import _build_system_prompt

    prompt = _build_system_prompt(str(tmp_path))
    assert PAGES["index"] in prompt
    assert "simple-view, dashboards-sharing" in prompt
