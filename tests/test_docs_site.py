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
    listed = [p for p in client.get("/api/wiki").json() if p["slug"] in PAGES]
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


# --- The references list everything there is ---


def _commands():
    """Every command of havn's own that a user can see, as (name, command)."""
    import typer

    from havn.cli import app

    def walk(group, prefix):
        for name, command in group.commands.items():
            if command.hidden or not (command.callback is None or command.callback.__module__.startswith("havn.")):
                continue
            if hasattr(command, "commands"):
                yield from walk(command, f"{prefix} {name}")
                if command.invoke_without_command:
                    yield f"{prefix} {name}", command
            else:
                yield f"{prefix} {name}", command

    return dict(walk(typer.main.get_command(app), "havn"))


def test_cli_reference_names_every_command():
    page = (DOCS / "cli-reference.md").read_text(encoding="utf-8")
    missing = [name for name in _commands() if not re.search(re.escape(name) + r"(?![\w-])", page)]
    assert not missing, f"Not in docs/cli-reference.md: {missing}"


def test_cli_reference_names_every_option():
    """An option counts when it is in the section of its command."""
    page = (DOCS / "cli-reference.md").read_text(encoding="utf-8")
    sections: dict[str, str] = {}
    for block in re.split(r"^### ", page, flags=re.MULTILINE)[1:]:
        title, _, body = block.partition("\n")
        sections[title.strip()] = body

    missing = []
    for name, command in _commands().items():
        words = name.split()
        body = next(
            (sections[" ".join(words[:n])] for n in range(len(words), 1, -1) if " ".join(words[:n]) in sections),
            None,
        )
        assert body is not None, f"docs/cli-reference.md has no section for {name}"
        for param in command.params:
            long = [o for o in param.opts if o.startswith("--")]
            if param.param_type_name != "option" or not long or long[0] in ("--project", "--help"):
                continue
            if not any(re.search(re.escape(o) + r"(?![\w-])", body) for o in long):
                missing.append(f"{name} {long[0]}")
    assert not missing, f"Not in docs/cli-reference.md: {missing}"


def _routes():
    """Every route of havn's own that is meant for other programs, as (method, path)."""
    from havn import parts
    from havn.server.app import app

    # The page is the web app itself; the last two belong to the simple view's own screens.
    skip = ("/{path}", "/api/simple/", "/api/wizard/")
    return {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        if path != "/" and not path.startswith(skip)
    } - {(method, route.path) for router in parts.brought("routes") for route in router.routes for method in route.methods}


def test_api_reference_lists_every_route_and_no_other():
    page = (DOCS / "api-reference.md").read_text(encoding="utf-8")
    listed = set(re.findall(r"^\| (GET|POST|PUT|PATCH|DELETE) \| `([^`]+)` \|", page, re.MULTILINE))
    routes = _routes()
    assert not routes - listed, f"Not in docs/api-reference.md: {sorted(routes - listed)}"
    assert not listed - routes, f"In docs/api-reference.md, but not in havn: {sorted(listed - routes)}"
