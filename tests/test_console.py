"""What havn prints: its own style tags, and everybody else's square brackets as they are."""

from __future__ import annotations

import io

import pytest
from rich.markup import escape
from rich.table import Table

from havn.console import HavnConsole


def printed(*what, **options) -> str:
    out = io.StringIO()
    HavnConsole(file=out, width=200, **options).print(*what)
    return out.getvalue().rstrip("\n")


@pytest.mark.parametrize("text", [
    "Candidates: [a, b], [/tmp/x], [schema.*], [review]",
    "closing [/foo] tag", "stray [/red] tag", "stray [/] tag", "status:ok: done", "[INFO] [link=x]", r"C:\data",
    "SELECT list[1], m['a'], [x for x in l]",
])
def test_text_comes_out_as_it_went_in(text):
    assert printed(text) == text
    assert printed(f"{escape(text)}") == text


def test_our_own_tags_are_styles():
    assert printed("[red]Error:[/red] [bold red]no[/bold red] [green]yes[/] [dim][review][/dim]") == "Error: no yes [review]"
    assert "\x1b[31m" in printed("[red]Error[/red]", force_terminal=True, color_system="standard")


def test_tables_and_titles_too():
    table = Table(title="Runs of [/x]")
    table.add_column("error [abc]")
    table.add_row("Binder Error: [/foo]")
    out = printed(table)
    assert all(part in out for part in ("Runs of [/x]", "error [abc]", "Binder Error: [/foo]"))
