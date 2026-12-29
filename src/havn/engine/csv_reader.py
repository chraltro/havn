"""Reading CSV files without losing lines.

DuckDB finds the delimiter and the header by itself. When one line has a value
too many it can decide that the lines above are a title, and leave them out
without a word: a file with twenty good lines and one bad gives one row.
"""

from __future__ import annotations

import csv
import re
import sys
from typing import Any

_DELIMITERS = ",;\t|"


def engine_errors() -> tuple[type[Exception], ...]:
    """What a statement raises when it fails, also where the script's ``db`` is not DuckDB itself."""
    if duckdb := sys.modules.get("duckdb"):
        return (duckdb.Error,)
    # The process of a governed script, which python_child.py is the main module of
    return (getattr(sys.modules.get("__main__"), "GovernedError", RuntimeError),)


def _text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _fields(line: str | None, delimiter: str) -> int:
    return len(next(csv.reader([line], delimiter=delimiter), [])) if line else 0


def _first_lines(conn: Any, path: str, count: int, more: str) -> list[str | None]:
    """The first ``count`` lines of a file DuckDB can open, None for an empty one."""
    rows = conn.execute(
        f"SELECT line FROM read_csv({_text(path)}, columns={{'line': 'VARCHAR'}}, header=false, auto_detect=false, "
        f"delim='\x01', quote='', escape='', ignore_errors=true{more}) LIMIT {count}"
    ).fetchall()
    return [line for (line,) in rows]


def _table_from_the_top(conn: Any, path: str, more: str) -> str:
    """The delimiter when the first line is the header after all, or an empty string.

    Raises ValueError naming the first line that has more or fewer values than the header.
    """
    skipped, has_header, columns, found = conn.execute(
        f"SELECT SkipRows, HasHeader, len(Columns), Delimiter FROM sniff_csv({_text(path)}{more})"
    ).fetchall()[0]
    if not skipped and columns > 1:
        return ""
    top = _first_lines(conn, path, max(skipped, 1) + 2, more)
    first = top[0] if top else None
    delimiter = max(_DELIMITERS, key=(first or "").count)
    if _fields(first, delimiter) < 2:
        # One column, and a last line that happens to have a comma in it
        return "\x01" if skipped and has_header and len(top) == skipped + 1 else ""
    if columns == 1:
        if all(_fields(line, delimiter) < 2 for line in top[1:]):
            return ""
    elif skipped == 1:
        if has_header and found == delimiter:
            return ""
    elif len({_fields(line, delimiter) for line in top[:skipped]}) > 1:
        return ""

    lines = csv.reader([line or "" for line in top], delimiter=delimiter)
    header = next(lines)
    for line in lines:
        if line and len(line) != len(header):
            shown = delimiter.join(line)[:80]
            raise ValueError(_uneven(lines.line_num, shown, len(line), len(header)))
    return delimiter


def _uneven(line: int | str, shown: str, values: int | str, header: int | str) -> str:
    return (f"Line {line} has {values} values and the header has {header}: {shown}. "
            "A value with the separator in it must stand in quotes.")


def csv_reader(conn: Any, path: str, header: bool = False, as_text: tuple[str, ...] = ()) -> str:
    """The ``read_csv(...)`` for a file, a pattern or an address, which leaves no line out.

    ``header`` says that the first line is one, also when every value could be data.
    Raises ValueError with the number of the line when one does not fit the header.
    """
    # The files of a pattern may have their columns in another order, or one more.
    more = ", union_by_name=true" if not path.lower().startswith("http") and any(c in path for c in "*?[") else ""
    delimiter = ""
    try:
        delimiter = _table_from_the_top(conn, path, more)
    except engine_errors() as e:
        # Any other fault, reading the file will tell.
        if re.search(r"utf-8|unicode|encod", str(e), re.IGNORECASE):
            more += _encoding(conn, path)
            try:
                delimiter = _table_from_the_top(conn, path, more)
            except engine_errors():
                pass
    if header and not delimiter:
        more += ", header=true"
    if delimiter:
        more += f", header=true, skip=0, delim={_text(delimiter)}"
    if as_text:
        # Read so from the start: a number has lost the zeros in front of it.
        have = {n.lower(): n for n, *_ in conn.execute(f"SELECT * FROM read_csv({_text(path)}, auto_detect=true{more}) LIMIT 0").description}
        kept = ", ".join(f"{_text(have[n.lower()])}: 'VARCHAR'" for n in as_text if n.lower() in have)
        more += f", types={{{kept}}}" if kept else ""
    return f"read_csv({_text(path)}, auto_detect=true{more})"


#: 196 000,00 and 1.250,5, and whole numbers beside them. Not 0123, which is a code.
#: Letters outside ASCII are written as codes: a governed connection counts the bytes of a statement.
_BETWEEN = r" \x{00a0}\x{202f}."
_AMOUNT = rf"[-+\x{{2212}}]?(0|[1-9]\d*|[1-9]\d{{0,2}}([{_BETWEEN}]\d{{3}})+)(,\d+)?"


def csv_rows(conn: Any, path: str, header: bool = False, text: tuple[str, ...] = (), as_text: tuple[str, ...] = ()) -> str:
    """The query for a file, with amounts written the Norwegian way as numbers.

    A column becomes numbers when every value in it is one and at least one has decimals after a comma. ``1,234``
    can be a thousand or a bit over one, so a column where every comma has three digits after it stays as text.
    ``text`` are columns to leave as they are, and ``as_text`` the ones to read as text whatever they hold.
    """
    reader = csv_reader(conn, path, header, as_text)
    kept = {c.lower() for c in text}
    words = [name for name, *_ in conn.execute(f"SELECT * FROM {reader} LIMIT 0").description if name.lower() not in kept]
    if not words:
        return f"SELECT * FROM {reader}"

    def quoted(name: str) -> str:
        return '"' + name.replace('"', '""') + '"'

    asked = ", ".join(
        f"coalesce(any_value(typeof({q})) = 'VARCHAR', false) AND coalesce(bool_and(regexp_full_match(trim({t}), {_text(_AMOUNT)})), false) "
        f"AND coalesce(bool_or(regexp_matches({t}, ',(\\d{{1,2}}|\\d{{4,}})\\s*$')), false) "
        f"AND NOT coalesce(bool_or(regexp_matches({t}, '\\.') AND NOT regexp_matches({t}, ',')), false)"
        for q, t in ((q, f"CAST({q} AS VARCHAR)") for q in map(quoted, words)))
    are = conn.execute(f"SELECT {asked} FROM {reader}").fetchall()[0]
    numbers = [quoted(name) for name, yes in zip(words, are) if yes]
    if not numbers:
        return f"SELECT * FROM {reader}"
    made = ", ".join(
        f"CAST(replace(regexp_replace(regexp_replace(trim({q}), '[{_BETWEEN}]', '', 'g'), '^\\x{{2212}}', '-'), ',', '.') AS DOUBLE) AS {q}"
        for q in numbers)
    return f"SELECT * REPLACE ({made}) FROM {reader}"


def _encoding(conn: Any, path: str) -> str:
    """The option for a file that is not UTF-8: what Excel on Windows saves, or UTF-16."""
    latin = ", encoding='latin-1'"
    try:
        first = _first_lines(conn, path, 1, latin)[0] or ""
    except (*engine_errors(), IndexError):
        return latin
    return ", encoding='utf-16'" if first.startswith(("\xff\xfe", "\xfe\xff")) or "\x00" in first else latin


def load_csv(conn: Any, path: str, table: str, header: bool = False) -> None:
    """Fill ``table``, given as SQL, from a CSV file. Raises ValueError with what is wrong with the file."""
    try:
        conn.execute(f"CREATE OR REPLACE TABLE {table} AS SELECT * FROM {csv_reader(conn, path, header)}")
    except engine_errors() as e:
        raise ValueError(csv_problem(e)) from e


def csv_problem(error: Exception) -> str:
    """What DuckDB says about a CSV file, without its list of settings nobody here can set."""
    text = str(error)
    at = re.search(r"CSV Error on Line: (\d+)\s*\n(?:Original Line: (.*)\n)?(.*)", text)
    if not at:
        return text
    if "not utf-8 encoded" in text:
        return f"Line {at[1]} has a letter that is not UTF-8. Save the file as CSV UTF-8 and try again."
    line, original, what = at.groups()
    counts = re.search(r"Expected Number of Columns: (\d+) Found: (\d+)", text)
    if counts:
        return _uneven(line, (original or "")[:80], counts[2], counts[1])
    return f"Line {line} cannot be read{f' ({original[:80]})' if original else ''}: {what}"
