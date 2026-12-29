"""SQLFluff integration for linting SQL transform files."""

from __future__ import annotations

import logging
from pathlib import Path

from havn.console import HavnConsole
from rich.table import Table

from havn.engine.sql_analysis import _META_PREFIXES, strip_config_comments

console = HavnConsole()
logger = logging.getLogger("havn.lint")

PACKAGES_DIRNAME = "havn_packages"


class LintRefused(Exception):
    """A lint run was asked to rewrite a file it must not rewrite."""


def _in_installed_package(path: Path) -> bool:
    """True when ``path`` sits inside an installed package checkout.

    ``havn_packages/`` is gitignored and rebuilt by ``havn packages install``,
    so a fix written there is lost on the next install and never reaches the
    package's own repository.
    """
    return PACKAGES_DIRNAME in Path(path).parts


def _refuse_fixing_packages(path: Path) -> None:
    """Refuse a ``--fix`` aimed inside ``havn_packages/``.

    Lint deliberately does not walk installed packages; this is the case where
    the user points it at one anyway.
    """
    if not _in_installed_package(path):
        return
    raise LintRefused(
        f"Refusing to fix {path}: it is inside {PACKAGES_DIRNAME}/, which "
        "'havn packages install' rebuilds, so the fix would be lost. Fix it "
        "in the package's own repository and bump the rev in project.yml."
    )


def _header_line_count(lines: list[str]) -> int:
    """Length of the leading run of blank and directive lines.

    Used only to split a file for ``--fix``: the header is set aside, SQLFluff
    rewrites the body, and the two are joined back together.
    """
    count = 0
    for line in lines:
        stripped = line.strip()
        if stripped == "" or any(stripped.startswith(p) for p in _META_PREFIXES):
            count += 1
        else:
            break
    return count


def _rejoin_header(lines: list[str], header_count: int, fixed_sql: str) -> str:
    """Put the directive header back on top of SQLFluff's rewritten body.

    A file with no header at all gets nothing put back. Joining an empty
    header list and then adding the separator prepended a blank line to every
    such file on each ``--fix``.
    """
    if header_count <= 0:
        return fixed_sql
    return "\n".join(lines[:header_count]) + "\n" + fixed_sql


def _lint_text(sql: str) -> str:
    """The text to hand SQLFluff: the file with its directive lines blanked.

    ``strip_config_comments`` blanks directives in place, so SQLFluff's line
    numbers are the file's line numbers with no offset to add back, and a
    directive that sits below the SQL (a trailing ``@assert``, say) no longer
    shows up as an unparsable section.

    Each blanked directive line is then filled with a bare ``--`` comment.
    Left blank, a file that opens with ``@config`` starts with newlines and a
    run of blank lines, which LT13/LT15 report as violations no one can fix
    (every scaffolded model tripped them).
    """
    stripped = strip_config_comments(sql)
    original_lines = sql.split("\n")
    stripped_lines = stripped.split("\n")
    if len(original_lines) != len(stripped_lines):
        return stripped
    return "\n".join(
        "--" if new.strip() == "" and old.strip() != "" else new
        for old, new in zip(original_lines, stripped_lines)
    )

# `havn lint` separates correctness from style.
#
# Default behaviour ("correctness mode") runs only the rules that catch real
# bugs: ambiguity (AM*), references (RF*), select-list duplication (AL07),
# unused CTEs (ST03), nested joins (ST01), and the handful of CV rules that
# flag NULL-equality, blocked words, and broken control flow. Layout, naming,
# and capitalisation rules are excluded so a 9-line SQL file with aligned
# `AS` columns doesn't produce 130 violations.
#
# `--style` (or `rules` in a project-level `.sqlfluff`) opts back into the full SQLFluff
# rule set for a one-off spring clean.
#
# NB: SQLFluff's FluffConfig.from_kwargs expects ``rules`` and ``exclude_rules``
# as Python lists (not comma-separated strings). Passing a string causes it
# to iterate character by character and silently produce nonsense.
_CORRECTNESS_RULES = [
    # Ambiguity -- catches "can't tell what this means"
    "AM01", "AM02", "AM03", "AM04", "AM05", "AM06", "AM07", "AM08", "AM09",
    # References -- unqualified columns, missing references, etc.
    # RF03 (unqualified reference in single-table SELECT) is intentionally
    # omitted: it fires on idiomatic SQL where only one table is in scope and
    # produced ~37 violations on a 12-model project in user testing.
    "RF01", "RF02", "RF04", "RF05", "RF06",
    # Aliasing correctness (AL07 = duplicate aliases; rest are style)
    "AL07",
    # Structure correctness (avoid 02/05/06/07/09 -- those are style)
    "ST01",  # nested joins
    "ST03",  # unused CTEs
    "ST04",  # nested CASE
    "ST08",  # DISTINCT redundant parens
    "ST10",  # constant join condition
    "ST11",  # unused sources
    "ST12",  # joins/set operators must be one-per-line keywords
    # Convention correctness (avoid 01/02/03/04/06/07/10 -- those are style)
    "CV05",  # NULL = NULL is wrong, use IS NULL
    "CV08",  # PRIOR (Oracle-only, blocks portable SQL)
    "CV09",  # blocked words
    "CV11",  # cast type
    "CV12",  # control flow correctness
]

#: Words DuckDB knows that are also what a date column is called in every warehouse. RF04 lets them be names,
#: unless the project's own .sqlfluff lists the words it lets through.
_DATE_WORDS = ["date", "day", "week", "month", "quarter", "year", "hour", "minute", "second", "timestamp", "time"]

#: What a fix may change in SQL havn has written itself: spaces, line breaks, capitals, AS and quotes nothing needs.
_TIDY_RULES = ["LT01", "LT02", "LT04", "LT06", "LT07", "LT08", "LT09", "LT10", "LT11", "LT12", "LT13",
               "CP01", "CP03", "CP04", "CP05", "AL01", "RF06"]


def _project_linter(project_dir: Path, dialect: str, rules: list[str] | None, style: bool):
    """The linter with the project's own rules: ``.sqlfluff`` if it is there, else havn's."""
    # Import here to avoid hard dependency at module level
    from sqlfluff.core import FluffConfig, Linter

    if (project_dir / ".sqlfluff").exists():
        overrides: dict = {}
        if rules:
            overrides["rules"] = ",".join(rules)
        config = FluffConfig.from_path(path=str(project_dir), overrides=overrides or None)
        # The file havn writes leaves rules out and names none to run. That must
        # not turn on every layout rule; a file that says `rules = ...` decides.
        if not rules and not style and str(config.get("rules") or "").lower() in ("", "none", "all"):
            config = FluffConfig.from_path(
                path=str(project_dir), overrides={"rules": ",".join(_CORRECTNESS_RULES)})
    else:
        config_kwargs: dict = {"dialect": dialect}
        if rules:
            config_kwargs["rules"] = rules
        elif not style:
            # Default: correctness-only. Pass the rule allow-list so SQLFluff
            # skips evaluating layout/naming/capitalisation rules entirely.
            config_kwargs["rules"] = _CORRECTNESS_RULES
        # else: style=True and no explicit rules -> use SQLFluff full default.
        config = FluffConfig.from_kwargs(**config_kwargs)
    own = (project_dir / ".sqlfluff").read_text(encoding="utf-8", errors="replace") if (project_dir / ".sqlfluff").exists() else ""
    if "implicit_indents" not in own:
        # Refused, `JOIN x AS y ON a = b` with an AND on the next line is broken in the middle of the join.
        config.set_value(["indentation", "implicit_indents"], "allow")
    keywords = ["rules", "references.keywords", "ignore_words"]
    if not config.get(keywords[2], section=keywords[:2]):
        config.set_value(keywords, ",".join(_DATE_WORDS))
    return Linter(config=config)


def _fixed(linter, sql: str) -> tuple[str, int]:
    """The file after a fix, and how many issues that takes away.

    The directive header is set aside and joined back on afterwards rather
    than blanked, because fixing rewrites the SQL.
    """
    lines = sql.split("\n")
    header_count = _header_line_count(lines)
    body = "\n".join(lines[header_count:])
    before = len(linter.lint_string(body).get_violations())
    fixed_sql = body
    # One fix can make room for another; the next save must not find more to do.
    for _ in range(4):
        again, changed = linter.lint_string(fixed_sql, fix=True).fix_string()
        if not changed or again == fixed_sql:
            break
        fixed_sql = again
    if fixed_sql == body:
        return sql, 0
    return _rejoin_header(lines, header_count, fixed_sql), before - len(linter.lint_string(fixed_sql).get_violations())


def fixed_text(sql: str, project_dir: Path, dialect: str = "duckdb", rules: list[str] | None = None) -> str:
    """``sql`` with its style set right by the project's rules, or by ``rules`` alone. Writes nothing."""
    return _fixed(_project_linter(project_dir, dialect, rules, True), sql)[0]


def tidied(sql: str, project_dir: Path, dialect: str = "duckdb") -> str:
    """``sql`` in the style of the project's own ``.sqlfluff``. As it was, when there is no such file or when the
    tidied text would not be the same query."""
    if not (project_dir / ".sqlfluff").exists():
        return sql
    try:
        after = fixed_text(sql, project_dir, dialect, _TIDY_RULES)
        return after if _same_query(sql, after) else sql
    except Exception:
        logger.warning("SQL havn wrote could not be tidied", exc_info=True)
        return sql


def _same_query(one: str, other: str) -> bool:
    import sqlglot
    from sqlglot import exp

    def read(sql: str) -> str:
        tree = sqlglot.parse_one(strip_config_comments(sql), dialect="duckdb")
        for name in tree.find_all(exp.Identifier):
            name.set("quoted", False)
        return tree.sql(dialect="duckdb", comments=False)

    return read(one) == read(other)


def lint_fixes(transform_dir: Path, dialect: str = "duckdb", rules: list[str] | None = None) -> list[dict]:
    """What a fix would change, without changing it: ``[{path, before, after}]``."""
    _refuse_fixing_packages(transform_dir)
    linter = _project_linter(transform_dir.parent, dialect, rules, False)
    changes = []
    for sql_file in sorted(transform_dir.rglob("*.sql")):
        before = sql_file.read_text(encoding="utf-8")
        after, _ = _fixed(linter, before)
        if after != before:
            changes.append({"path": sql_file.relative_to(transform_dir.parent).as_posix(), "before": before, "after": after})
    return changes


def lint(
    transform_dir: Path,
    fix: bool = False,
    dialect: str = "duckdb",
    rules: list[str] | None = None,
    style: bool = False,
) -> tuple[int, list[dict], int]:
    """Lint SQL files in the transform directory.

    Args:
        transform_dir: Path to transform/ directory
        fix: Whether to auto-fix violations
        dialect: SQL dialect for SQLFluff
        rules: Specific rules to check (None = correctness defaults; ignored
            if a project ``.sqlfluff`` says which rules to run).
        style: When True, run the full SQLFluff rule set (layout, naming,
            capitalisation, etc.) instead of just the correctness subset.

    Returns:
        Tuple of (violation_count, violations_list, fixed_count)
    """
    if fix:
        _refuse_fixing_packages(transform_dir)

    sql_files = sorted(transform_dir.rglob("*.sql"))
    if not sql_files:
        console.print("[yellow]No SQL files found in transform/[/yellow]")
        return 0, [], 0

    linter = _project_linter(transform_dir.parent, dialect, rules, style)

    all_violations: list[dict] = []
    total_fixed = 0

    for sql_file in sql_files:
        sql = sql_file.read_text(encoding="utf-8")

        if fix:
            fixed_sql, gone = _fixed(linter, sql)
            if fixed_sql != sql:
                sql = fixed_sql
                sql_file.write_text(sql, encoding="utf-8")
                total_fixed += gone

        result = linter.lint_string(_lint_text(sql))

        rel_path = sql_file.relative_to(transform_dir.parent)
        for violation in result.get_violations():
            all_violations.append({
                "file": rel_path.as_posix(),
                "line": violation.line_no,
                "col": violation.line_pos,
                "code": violation.rule_code(),
                "description": violation.desc(),
                "fixable": bool(violation.fixable),
            })

    return len(all_violations), all_violations, total_fixed


def lint_file(
    sql_file: Path,
    project_dir: Path,
    fix: bool = False,
    dialect: str = "duckdb",
    rules: list[str] | None = None,
    content: str | None = None,
    style: bool = False,
) -> tuple[int, list[dict], int, str]:
    """Lint (and optionally fix) a single SQL file.

    If content is provided, lint that instead of reading from disk.
    When fix=True and content is provided, the fixed content is written to disk.
    What is reported is the same as `havn lint` reports. A fix sets the layout and
    the capitals right too, since it is also "Format SQL" in the editor.

    Returns:
        Tuple of (violation_count, violations_list, fixed_count, file_content)
        file_content is the (possibly fixed) SQL content.
    """
    if fix:
        _refuse_fixing_packages(sql_file)

    linter = _project_linter(project_dir, dialect, rules, style)

    final_content = content if content is not None else sql_file.read_text(encoding="utf-8")
    total_fixed = 0

    if fix:
        fixed_sql, total_fixed = _fixed(_project_linter(project_dir, dialect, rules, True), final_content)
        if fixed_sql != final_content:
            final_content = fixed_sql
            sql_file.write_text(final_content, encoding="utf-8")

    result = linter.lint_string(_lint_text(final_content))

    transform_dir = project_dir / "transform"
    try:
        rel_path = sql_file.relative_to(transform_dir.parent)
    except ValueError:
        rel_path = sql_file

    all_violations: list[dict] = []
    for violation in result.get_violations():
        all_violations.append({
            "file": rel_path.as_posix(),
            "line": violation.line_no,
            "col": violation.line_pos,
            "code": violation.rule_code(),
            "description": violation.desc(),
            "fixable": bool(violation.fixable),
        })

    return len(all_violations), all_violations, total_fixed, final_content


def print_violations(violations: list[dict]) -> None:
    """Pretty-print lint violations."""
    if not violations:
        console.print("[green]All SQL files pass linting.[/green]")
        return

    table = Table(title="Lint Violations")
    table.add_column("File", style="cyan")
    table.add_column("Line", justify="right")
    table.add_column("Col", justify="right")
    table.add_column("Rule", style="yellow")
    table.add_column("Description")

    for v in violations:
        table.add_row(str(v["file"]), str(v["line"]), str(v["col"]), v["code"], v["description"])

    console.print(table)
