"""What a word from another database is called here, said in the error itself.

People who come from Snowflake, BigQuery, SQL Server or MySQL write what they know. DuckDB says that ``iff`` does not
exist; :func:`with_hint` adds what does.
"""

from __future__ import annotations

import re

#: ``name: (what to write here, a query that does it)``. The query is run by a test, so nothing is promised that is not there.
FUNCTIONS: dict[str, tuple[str, str]] = {
    "iff": ("if(condition, a, b)", "SELECT if(1 > 0, 'a', 'b')"),
    "nvl": ("coalesce(a, b)", "SELECT coalesce(NULL, 1)"),
    "nvl2": ("if(a IS NOT NULL, b, c)", "SELECT if(1 IS NOT NULL, 2, 3)"),
    "isnull": ("coalesce(a, b), or a IS NULL", "SELECT coalesce(NULL, 1), 1 IS NULL"),
    "zeroifnull": ("coalesce(a, 0)", "SELECT coalesce(NULL, 0)"),
    "nullifzero": ("nullif(a, 0)", "SELECT nullif(1, 0)"),
    "div0": ("coalesce(a / nullif(b, 0), 0)", "SELECT coalesce(1 / nullif(0, 0), 0)"),
    "safe_divide": ("a / nullif(b, 0)", "SELECT 1 / nullif(0, 0)"),
    "equal_null": ("a IS NOT DISTINCT FROM b", "SELECT 1 IS NOT DISTINCT FROM 1"),
    "dateadd": ("day + INTERVAL 7 DAY, or day + to_days(n) for a column", "SELECT DATE '2026-01-01' + INTERVAL 7 DAY, DATE '2026-01-01' + to_days(3)"),
    "add_months": ("day + INTERVAL 3 MONTH, or day + to_months(n) for a column", "SELECT DATE '2026-01-01' + to_months(3)"),
    "months_between": ("datediff('month', from, to)", "SELECT datediff('month', DATE '2026-01-01', DATE '2026-03-01')"),
    "timestampdiff": ("datediff('day', from, to)", "SELECT datediff('day', DATE '2026-01-01', DATE '2026-03-01')"),
    "timestamp_diff": ("datediff('day', from, to)", "SELECT datediff('day', DATE '2026-01-01', DATE '2026-03-01')"),
    "date_from_parts": ("make_date(year, month, day)", "SELECT make_date(2026, 1, 31)"),
    "to_date": ("a::DATE, or strptime(a, '%d.%m.%Y')::DATE for a text in another order", "SELECT '2026-01-31'::DATE, strptime('31.01.2026', '%d.%m.%Y')::DATE"),
    "try_to_date": ("TRY_CAST(a AS DATE), or try_strptime(a, '%d.%m.%Y')::DATE", "SELECT TRY_CAST('x' AS DATE), try_strptime('x', '%d.%m.%Y')::DATE"),
    "parse_date": ("strptime(a, '%d.%m.%Y')::DATE", "SELECT strptime('31.01.2026', '%d.%m.%Y')::DATE"),
    "str_to_date": ("strptime(a, '%d.%m.%Y')::DATE", "SELECT strptime('31.01.2026', '%d.%m.%Y')::DATE"),
    "to_char": ("strftime(day, '%Y-%m') for a date, a::VARCHAR for the rest", "SELECT strftime(DATE '2026-01-31', '%Y-%m'), 1::VARCHAR"),
    "to_varchar": ("strftime(day, '%Y-%m') for a date, a::VARCHAR for the rest", "SELECT strftime(DATE '2026-01-31', '%Y-%m'), 1::VARCHAR"),
    "format_date": ("strftime(day, '%Y-%m')", "SELECT strftime(DATE '2026-01-31', '%Y-%m')"),
    "date_format": ("strftime(day, '%Y-%m')", "SELECT strftime(DATE '2026-01-31', '%Y-%m')"),
    "to_number": ("a::DECIMAL(18, 2)", "SELECT '1.5'::DECIMAL(18, 2)"),
    "to_decimal": ("a::DECIMAL(18, 2)", "SELECT '1.5'::DECIMAL(18, 2)"),
    "to_double": ("a::DOUBLE", "SELECT '1.5'::DOUBLE"),
    "to_boolean": ("a::BOOLEAN", "SELECT 'true'::BOOLEAN"),
    "try_to_number": ("TRY_CAST(a AS DECIMAL(18, 2))", "SELECT TRY_CAST('x' AS DECIMAL(18, 2))"),
    "try_to_decimal": ("TRY_CAST(a AS DECIMAL(18, 2))", "SELECT TRY_CAST('x' AS DECIMAL(18, 2))"),
    "try_to_timestamp": ("TRY_CAST(a AS TIMESTAMP)", "SELECT TRY_CAST('x' AS TIMESTAMP)"),
    "to_timestamp_ntz": ("a::TIMESTAMP", "SELECT '2026-01-31'::TIMESTAMP"),
    "convert_timezone": ("time AT TIME ZONE 'Europe/Oslo'", "SELECT TIMESTAMP '2026-01-31 12:00:00' AT TIME ZONE 'Europe/Oslo'"),
    "sysdate": ("now()", "SELECT now()"),
    "getdate": ("now()", "SELECT now()"),
    "sysdatetime": ("now()", "SELECT now()"),
    "curdate": ("current_date", "SELECT current_date"),
    "dayofweekiso": ("isodow(day)", "SELECT isodow(DATE '2026-01-31')"),
    "weekiso": ("week(day)", "SELECT week(DATE '2026-01-31')"),
    "startswith": ("starts_with(a, b)", "SELECT starts_with('ab', 'a')"),
    "endswith": ("ends_with(a, b)", "SELECT ends_with('ab', 'b')"),
    "charindex": ("strpos(text, part)", "SELECT strpos('abc', 'c')"),
    "strtok": ("split_part(text, ' ', 1)", "SELECT split_part('a b', ' ', 1)"),
    "regexp_like": ("regexp_matches(text, pattern)", "SELECT regexp_matches('ab', 'a.')"),
    "rlike": ("regexp_matches(text, pattern)", "SELECT regexp_matches('ab', 'a.')"),
    "regexp_substr": ("regexp_extract(text, pattern)", "SELECT regexp_extract('ab', 'b')"),
    "regexp_count": ("len(regexp_extract_all(text, pattern))", "SELECT len(regexp_extract_all('abab', 'b'))"),
    "replicate": ("repeat(text, n)", "SELECT repeat('a', 3)"),
    "editdistance": ("levenshtein(a, b)", "SELECT levenshtein('ab', 'ac')"),
    "sha2": ("sha256(a)", "SELECT sha256('a')"),
    "md5_hex": ("md5(a)", "SELECT md5('a')"),
    "uuid_string": ("uuid()", "SELECT uuid()"),
    "square": ("a * a", "SELECT 2 * 2"),
    "boolor_agg": ("bool_or(a)", "SELECT bool_or(true)"),
    "booland_agg": ("bool_and(a)", "SELECT bool_and(true)"),
    "ratio_to_report": ("a / sum(a) OVER ()", "SELECT a / sum(a) OVER () FROM (VALUES (1), (2)) t(a)"),
    "percentile_cont": ("quantile_cont(a, 0.5)", "SELECT quantile_cont(a, 0.5) FROM (VALUES (1), (2)) t(a)"),
    "parse_json": ("a::JSON", """SELECT '{"a": 1}'::JSON"""),
    "try_parse_json": ("TRY_CAST(a AS JSON)", "SELECT TRY_CAST('{' AS JSON)"),
    "get_path": ("a->>'$.b.c'", """SELECT '{"b": {"c": 1}}'::JSON->>'$.b.c'"""),
    "object_construct": ("json_object('name', value)", "SELECT json_object('name', 1)"),
    "object_keys": ("json_keys(a)", """SELECT json_keys('{"a": 1}'::JSON)"""),
    "array_size": ("len(list), or json_array_length(a) for JSON", "SELECT len([1, 2]), json_array_length('[1, 2]'::JSON)"),
    "array_construct": ("[a, b]", "SELECT [1, 2]"),
    "seq4": ("range(n), as in FROM range(10)", "SELECT * FROM range(10)"),
    "generator": ("range(n), as in FROM range(10)", "SELECT * FROM range(10)"),
    "flatten": ("unnest(list) for a list, json_each(a) for JSON", """SELECT unnest([1, 2]) UNION ALL SELECT value::INT FROM json_each('[3]'::JSON)"""),
}
FUNCTIONS["iif"] = FUNCTIONS["iff"]
FUNCTIONS["timestampadd"] = FUNCTIONS["dateadd"]

#: ``type: the type here``. Its length or precision is taken along where the type here has one.
TYPES: dict[str, str] = {
    "number": "DECIMAL", "bignumeric": "DECIMAL", "money": "DECIMAL(19, 4)", "smallmoney": "DECIMAL(10, 4)",
    "byteint": "TINYINT", "mediumint": "INTEGER", "float64": "DOUBLE", "double_precision": "DOUBLE",
    "varchar2": "VARCHAR", "nvarchar2": "VARCHAR", "ntext": "VARCHAR", "clob": "VARCHAR",
    "tinytext": "VARCHAR", "mediumtext": "VARCHAR", "longtext": "VARCHAR",
    "timestamp_ntz": "TIMESTAMP", "datetime2": "TIMESTAMP", "smalldatetime": "TIMESTAMP",
    "timestamp_ltz": "TIMESTAMPTZ", "timestamp_tz": "TIMESTAMPTZ", "datetimeoffset": "TIMESTAMPTZ",
    "object": "JSON", "bytes": "BLOB", "image": "BLOB", "uniqueidentifier": "UUID",
}
#: What a number is when nothing is said about its precision.
_WHOLE = {"number": "DECIMAL(38, 0)", "bignumeric": "DECIMAL(38, 9)"}

#: Statements, and names that only another database has. The first that fits is said.
STATEMENTS: tuple[tuple[re.Pattern[str], str], ...] = tuple((re.compile(p, re.IGNORECASE), said) for p, said in (
    (r"^\s*create\b.*\bclone\b",
     "There is no CLONE here. The closest is a git branch: Ship builds it in a copy of the warehouse, and shows what differs before it is merged. havn snapshot create keeps how things are now."),
    (r"\b(?:at|before)\s*\(\s*(?:offset|timestamp|statement)\s*=>",
     "There is no AT or BEFORE here. Earlier versions of a table are under Data, DAG, Rewind, and in havn rewind SCHEMA.NAME."),
    (r"\bundrop\b", "There is no UNDROP here. Earlier versions of a table are under Data, DAG, Rewind, and in havn rewind SCHEMA.NAME."),
    (r"\b(?:snowflake\s*\.\s*)?account_usage\s*\.|\binformation_schema\s*\.\s*(?:query_history|jobs)\b",
     "havn keeps its own records in the schema _havn, which administrators can read: _havn.run_log for runs, _havn.slow_queries for slow queries and _havn.audit_log for who did what. "
     "Runs are under Observe, Runs as well."),
    (r"\b(?:use|create|alter|drop|show)\s+(?:or\s+replace\s+)?warehouses?\b", "There are no warehouses to start or size here. Everything runs in the one havn has."),
    (r"\b(?:create|alter)\s+(?:or\s+replace\s+)?task\b", "A task is a job here: Build, Orchestration, New job."),
    (r"\b(?:create|alter)\s+(?:or\s+replace\s+)?(?:stage|pipe)\b|^\s*copy\s+into\b", "Data is brought in under Data, Data Sources, or by a script in ingest/."),
    (r"^\s*create\s+(?:or\s+replace\s+)?(?:\w+\s+)*?(?:table|view)\b|^\s*(?:insert|merge)\s+into\b",
     "A table or view is made by a model here: put the SELECT in a file in transform/ and build it."),
))

_UNKNOWN = re.compile(r"^Unknown function or type: ([^.]+)\. ")
_NO_COLUMN = re.compile(r'Referenced column "(year|quarter|month|week|day|hour|minute|second)" not found', re.IGNORECASE)
_MISSING = re.compile(r"(?:Function with name|Type with name|table function) \"?(\w+)\"?", re.IGNORECASE)


_PASSED_OVER = re.compile(r"--[^\n]*|/\*.*?(?:\*/|$)|'(?:[^']|'')*(?:'|$)", re.DOTALL)


def _blanked(sql: str) -> str:
    """``sql`` with its comments and texts blanked, every line where it was."""
    return _PASSED_OVER.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), sql)


def _line_of(sql: str, name: str) -> str:
    text = _blanked(sql)
    found = re.search(rf"\b{re.escape(name)}\s*\(", text, re.IGNORECASE)
    return f"Line {text.count(chr(10), 0, found.start()) + 1}: " if found else ""


def _said_type(name: str, sql: str) -> str:
    text = _blanked(sql)
    used = re.search(rf"(?:::|\bas)\s*{re.escape(name)}\b\s*(\([\d\s,]*\))?", text, re.IGNORECASE)
    size = re.sub(r"\s*,\s*", ", ", used.group(1)) if used and used.group(1) else ""
    here = TYPES[name]
    if name in _WHOLE:
        here = f"{here}{size}" if size else _WHOLE[name]
    line = f"Line {text.count(chr(10), 0, used.end()) + 1}: " if used else ""
    return f"{line}{'the' if line else 'The'} type {name}{size} is {here} here."


def _said(name: str, sql: str) -> str:
    if name in TYPES:
        return _said_type(name, sql)
    line = _line_of(sql, name)
    # flatten(list) is there, and is another thing than the table function.
    kind = "table function " if name == "flatten" else ""
    return f"{line}{'there' if line else 'There'} is no {kind}{name}() here. Use {FUNCTIONS[name][0]}."


def with_hint(message: str, sql: str) -> str:
    """``message`` about ``sql``, with what the closest thing is called here when it uses a word from elsewhere."""
    if unknown := _UNKNOWN.match(message):
        names = [n.strip() for n in unknown.group(1).split(",")]
        known = [n for n in names if n in FUNCTIONS or n in TYPES]
        if not known:
            return message
        rest = [n for n in names if n not in known]
        # No extension has these: the advice about one is for the others.
        said = [_said(n, sql) for n in known]
        return "\n".join([*said, *([f"Unknown function or type: {', '.join(rest)}. {message[unknown.end():]}"] if rest else [])])
    if (missing := _MISSING.search(message)) and missing.group(1).lower() in FUNCTIONS.keys() | TYPES.keys():
        return f"{_said(missing.group(1).lower(), sql)}\n{message}"
    text = _blanked(sql)
    if (part := _NO_COLUMN.search(message)) and (
        used := re.search(rf"\b(datediff|date_diff|date_trunc|date_part)\s*\(\s*{part.group(1)}\s*,", text, re.IGNORECASE)):
        line = text.count("\n", 0, used.start()) + 1
        return f"Line {line}: {used.group(1).lower()}() takes the part as text here: '{part.group(1).lower()}'.\n{message}"
    said = next((said for pattern, said in STATEMENTS if pattern.search(text)), None)
    return f"{said}\n{message}" if said else message
