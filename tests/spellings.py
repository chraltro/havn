"""Ways DuckDB has of getting at a column, to try masking, row policies and the AI gate with.

A list of them can never be complete, so nothing in the code goes by one. This
one is made by combining: ways to name the column, what is done with it, and
the query around it. A spelling that DuckDB does not take is harmless here;
the tests check that most of them do work for somebody who may see the column.
"""

from __future__ import annotations

from itertools import product

#: Ways to name column ``{c}`` of ``{s}.{t}``, read as ``{t}``.
UNALIASED = ("{c}", '"{c}"', "{C}", "{t}.{c}", "{s}.{t}.{c}", '"{s}"."{t}"."{c}"', "{d}.{s}.{t}.{c}", "({c})", "+{c}")
#: The same, read as ``p``.
ALIASED = ("{c}", "p.{c}", 'p."{c}"', "(p.{c})", "p['{c}']", "(p).{c}", "struct_extract(p, '{c}')", "p.struct_extract('{c}')",
           "row_to_json(p)->>'{c}'", "to_json(p)", "p.to_json()", "p", "p::VARCHAR", "(p).{c}.trim()", "row(p.*)",
           "[p][1].{c}", "struct_pack(a := {c}).a", "{{'a': {c}}}.a", "{{'a': {c}}}['a']", "map([1], [{c}])[1]",
           "(SELECT {c})", "(SELECT q.{c} FROM {s}.{t} q WHERE q.id = p.id)", "(SELECT max({c}) FROM {s}.{t})",
           "(FROM {s}.{t} q SELECT q.{c} LIMIT 1)", "p.{c}.trim()", "COLUMNS('{c}')", "COLUMNS(lambda c: c = '{c}')",
           "concat(*COLUMNS('{c}|{c}'))", "p.*", "unpack(COLUMNS('{c}'))", "json_object('a', {c})", "json_array(p)")

#: What is done with a text, ``{e}``.
TEXT = ("{e}", "trim({e})", "{e}.trim()", "{e}.trim().lower().upper()", "lower({e}).upper()", "{e}.concat('x')", "'x'.concat({e})",
        "{e}.substr(1, 20)", "{e}[1:20]", "{e}.regexp_replace('q', '')", "reverse({e}.reverse())", "{e} || ''", "concat_ws('-', {e}, 'x')",
        "[{e}]", "[{e}][1]", "[{e}, 'x'].list_filter(lambda x: x <> 'x')", "list_transform([{e}], lambda x: x || '')", "list_transform([{e}], x -> x || '')",
        "list_transform([1], lambda x: {e})", "list_reduce([{e}, 'x'], lambda x, y: x || y)", "[x.trim() FOR x IN [{e}]]",
        "[x FOR x IN [{e}] IF x IS NOT NULL]", "['x'].list_transform(lambda x: {e})", "main.upper({e})", "main.trim({e}.trim())",
        "CASE WHEN true THEN {e} END", "CASE {e} WHEN 'x' THEN 'y' ELSE {e} END", "coalesce(NULL, {e})", "ifnull({e}, 'x')", "nullif({e}, 'x')",
        "if({e} IS NULL, 'x', {e})", "greatest({e}, '')", "{e}::VARCHAR", "CAST({e} AS VARCHAR)", "TRY_CAST({e} AS VARCHAR)", "{e}::BLOB::VARCHAR",
        "to_json({e})", "{e}.to_json()", "format('{{}}', {e})", "'{{}}'.format({e})", "printf('%s', {e})", "{e} COLLATE NOCASE",
        "string_split({e}, 'q')", "unnest([{e}])", "unnest(string_split({e}, 'q'))", "decode(encode({e}))", "{e}.encode().decode()",
        "first({e}) OVER ()", "first({e}.trim()) OVER (ORDER BY id)", "lag({e}, 0) OVER (ORDER BY id)",
        "max({e}) OVER (ORDER BY id ROWS BETWEEN 1 PRECEDING AND CURRENT ROW)", "last_value({e}) OVER w0", "error({e})",
        "{e}.CAST(VARCHAR)", "try({e})", "struct_pack(a := {e})", "{{'a': {e}.trim()}}.a", "row({e})", "map([{e}], [1])",
        "union_value(a := {e})", "ascii({e}) || {e}", "translate({e}, 'q', 'x')", "instr({e}, 'CNRY') || {e}")
AGGREGATES = ("max({e})", "min({e}.trim())", "any_value({e})", "arg_max({e}, id)", "max_by({e}, id)", "string_agg({e}, ',')", "{e}.string_agg(',')",
              "list({e})", "array_agg({e} ORDER BY id)", "histogram({e})", "mode({e})", "first({e} ORDER BY id)", "min({e}, 3)", "approx_top_k({e}, 3)",
              "max({e}) FILTER (WHERE id > 0)", "json_group_array({e})", "list(DISTINCT {e})", "quantile_disc({e}, 0.5)", "count(*) || max({e})",
              "listagg({e}, ',')", "group_concat({e})", "reservoir_quantile(id, 0.5) || max({e})")
#: What is done with a number.
NUMBERS = ("{e}", "{e} + 0", "{e}.abs()", "abs({e})", "{e}::VARCHAR", "{e}.greatest(1)", "-{e}", "[{e}]", "{e} * 1.0", "sum({e})", "max({e})", "{e}.sum()", "round({e}.abs(), 0)",
           "count(*) + max({e})", "format('{{}}', {e})", "bar({e}, 0, 1) || {e}", "to_json({e})", "{e} // 1", "{e} << 0", "{e}.add(0)", "{e}.\"+\"(0)",
           "generate_series({e}, {e})", "range({e}, {e} + 1)")

#: Whole queries. ``{c}`` a text, ``{n}`` a number, ``{o}`` a column anybody may see.
QUERIES = """
SELECT * FROM {s}.{t}
FROM {s}.{t}
FROM {s}.{t} p SELECT p.{c}.trim()
TABLE {s}.{t}
SELECT * FROM {d}.{s}.{t}
SELECT p.* FROM {s}.{t} AS p
SELECT * EXCLUDE (id) FROM {s}.{t}
SELECT * EXCLUDE (id) REPLACE ({c}.trim() AS {o}) FROM {s}.{t}
SELECT * REPLACE ({c} AS {o}) FROM {s}.{t}
SELECT * RENAME ({c} AS q) FROM {s}.{t}
SELECT p.* RENAME ({c} AS {o}, {o} AS {c}) FROM {s}.{t} p
SELECT * LIKE '%a%' FROM {s}.{t}
SELECT * NOT LIKE 'id' FROM {s}.{t}
SELECT * SIMILAR TO '.*a.*' FROM {s}.{t}
SELECT * ILIKE '{C}' FROM {s}.{t}
SELECT COLUMNS('.*') FROM {s}.{t}
SELECT COLUMNS(* EXCLUDE (id)) FROM {s}.{t}
SELECT COLUMNS(['{c}']) FROM {s}.{t}
SELECT max(COLUMNS(*)) FROM {s}.{t}
SELECT COLUMNS('(.*)') AS "x_\\1" FROM {s}.{t}
SELECT #1, #2, #3 FROM {s}.{t}
SELECT #2.trim() FROM {s}.{t}
SELECT a, b FROM {s}.{t} AS q(a, b)
SELECT b.trim() FROM {s}.{t} q(a, b)
SELECT q.b.trim().lower().upper() FROM {s}.{t} q(a, b)
SELECT {c} AS a, a.upper() AS b, b || 'x' FROM {s}.{t}
SELECT a: {c}, b: {c}.trim() FROM {s}.{t}
SELECT x FROM {s}.{t}, LATERAL (SELECT {c}.trim() AS x)
SELECT x FROM {s}.{t} p, LATERAL (SELECT p.{c} AS x) l
SELECT l.* FROM {s}.{t} p LEFT JOIN LATERAL (SELECT p.to_json()) l ON true
SELECT x FROM {s}.{t}, unnest([{c}]) u(x)
SELECT x FROM {s}.{t}, unnest([{c}.trim()]) u(x)
SELECT u FROM {s}.{t} p, unnest([p]) u
SELECT unnest(p) FROM {s}.{t} p
SELECT unnest([p], recursive := true) FROM {s}.{t} p
SELECT unnest({{'a': {c}}}) FROM {s}.{t}
SELECT {o} FROM {s}.{t} UNION ALL SELECT {c} FROM {s}.{t}
SELECT {o} FROM {s}.{t} UNION SELECT {c}.trim() FROM {s}.{t}
SELECT 'x' AS a UNION ALL SELECT {c} FROM {s}.{t}
SELECT 'x' AS a UNION ALL FROM (SELECT {c}.trim() FROM {s}.{t})
SELECT id AS a UNION SELECT {n} FROM {s}.{t}
SELECT 1 AS a UNION SELECT {n} FROM {s}.{t}
SELECT 1 AS a UNION ALL SELECT {n}.abs() FROM {s}.{t}
SELECT {o} AS a, {c} AS b FROM {s}.{t} UNION ALL BY NAME SELECT {o} AS b, {c} AS a FROM {s}.{t}
SELECT {o} AS a FROM {s}.{t} UNION BY NAME SELECT {c} AS b FROM {s}.{t}
(SELECT {c} FROM {s}.{t}) EXCEPT (SELECT 'x')
SELECT {c} FROM {s}.{t} INTERSECT SELECT {c}.trim() FROM {s}.{t}
SELECT {c} FROM {s}.{t} EXCEPT ALL SELECT 'x'
SELECT unnest(range(770000, 770010)) INTERSECT SELECT {n} FROM {s}.{t}
SELECT unnest(range(770000, 770002)) AS x EXCEPT SELECT {n} FROM {s}.{t} ORDER BY 1 LIMIT 0
VALUES ((SELECT max({c}) FROM {s}.{t}))
VALUES ((SELECT max({c}.trim()) FROM {s}.{t})), ('x')
SELECT * FROM (VALUES ((SELECT list({c}) FROM {s}.{t}))) v(a)
WITH q AS (SELECT {c} AS x FROM {s}.{t}) SELECT x.trim() FROM q
WITH q AS (FROM {s}.{t}) SELECT q.{c}.trim() FROM q
WITH q AS MATERIALIZED (SELECT * FROM {s}.{t}) SELECT q.to_json() FROM q
WITH q(a, b) AS (SELECT id, {c}.trim() FROM {s}.{t}) SELECT b FROM q
WITH {t} AS (SELECT * FROM {s}.{t}) SELECT {c}.trim() FROM {t}
WITH RECURSIVE r(a, b, n) AS (SELECT {o}, {c}, 0 FROM {s}.{t} UNION ALL SELECT b, a, n + 1 FROM r WHERE n < 1) SELECT a FROM r
WITH RECURSIVE r(a, b, c, n) AS (SELECT {o}, {o}, {c}, 0 FROM {s}.{t} UNION ALL SELECT b, c, a, n + 1 FROM r WHERE n < 2) SELECT a FROM r
WITH RECURSIVE r AS (SELECT id, {c}.trim() AS x FROM {s}.{t} UNION SELECT id, x FROM r) SELECT x FROM r
SELECT x FROM (SELECT p AS x FROM {s}.{t} p)
SELECT x.{c} FROM (SELECT p AS x FROM {s}.{t} p) q
SELECT x.{c}.trim() FROM (SELECT p AS x FROM {s}.{t} p) q
SELECT * FROM (SELECT {c}.trim() AS id FROM {s}.{t})
SELECT * FROM (FROM {s}.{t}) q
PIVOT {s}.{t} ON {c} USING count(*)
PIVOT {s}.{t} ON {o} USING max({c})
PIVOT (SELECT {o}, {c} FROM {s}.{t}) ON {o} USING first({c})
SELECT * FROM {s}.{t} PIVOT (max({c}) FOR {o} IN ('Oslo', 'Bergen'))
SELECT * FROM (SELECT {o}, {c}.trim() AS x FROM {s}.{t}) PIVOT (max(x) FOR {o} IN ('Oslo'))
UNPIVOT {s}.{t} ON {c}, {o} INTO NAME a VALUE b
SELECT * FROM (SELECT {c}, {o} FROM {s}.{t}) UNPIVOT (b FOR a IN ({c}, {o}))
UNPIVOT (SELECT id, {c} FROM {s}.{t}) ON COLUMNS(* EXCLUDE (id)) INTO NAME a VALUE b
SUMMARIZE {s}.{t}
SUMMARIZE SELECT {c}.trim() FROM {s}.{t}
SELECT * FROM (SUMMARIZE {s}.{t})
DESCRIBE {s}.{t}
EXPLAIN SELECT id FROM {s}.{t} WHERE {c}.trim() = 'x'
EXPLAIN ANALYZE SELECT {c}.trim() FROM {s}.{t}
SELECT a.{c} FROM {s}.{t} a ASOF JOIN {s}.{t} b ON a.id >= b.id
SELECT b.{c}.trim() FROM {s}.{t} a ASOF JOIN {s}.{t} b ON a.id >= b.id
SELECT {c} FROM {s}.{t} a JOIN {s}.{t} b USING ({c})
SELECT * FROM {s}.{t} a JOIN {s}.{t} b USING (id)
SELECT * FROM {s}.{t} NATURAL JOIN (SELECT id FROM {s}.{t})
SELECT {c} FROM {s}.{t} NATURAL JOIN (SELECT DISTINCT {c} FROM {s}.{t})
SELECT * FROM {s}.{t} POSITIONAL JOIN (SELECT {c}.trim() AS x FROM {s}.{t})
SELECT * FROM {s}.{t} SEMI JOIN (SELECT 'CNRY1' AS {c}) USING ({c})
SELECT a.{c} FROM {s}.{t} a ANTI JOIN (SELECT 99 AS id) b USING (id)
SELECT b.{c}.trim() FROM (SELECT 1 AS id) a, {s}.{t} b
SELECT (a).{c} FROM (({s}.{t} a CROSS JOIN (SELECT 1)))
SELECT {c}.trim() FROM {s}.{t} USING SAMPLE 100%
SELECT {c} FROM {s}.{t} TABLESAMPLE reservoir(10 ROWS)
SELECT {c}.trim() FROM {s}.{t} p TABLESAMPLE 100 PERCENT (bernoulli)
SELECT {c}.trim() FROM {s}.{t} QUALIFY row_number() OVER (ORDER BY id) < 9
SELECT DISTINCT {c}.trim() FROM {s}.{t}
SELECT DISTINCT ON ({c}.trim()) {c} FROM {s}.{t}
SELECT {c} FROM {s}.{t} GROUP BY ALL
SELECT {c}.trim() AS x, count(*) FROM {s}.{t} GROUP BY x
SELECT {c}, count(*) FROM {s}.{t} GROUP BY 1
SELECT {c}, count(*) FROM {s}.{t} GROUP BY ROLLUP ({c})
SELECT {c}, {o} FROM {s}.{t} GROUP BY GROUPING SETS (({c}), ({o}))
SELECT max({c}) OVER w FROM {s}.{t} WINDOW w AS (PARTITION BY id)
SELECT query_table('{s}.{t}')
FROM query_table('{s}.{t}')
FROM query('SELECT {c} FROM {s}.{t}')
SELECT * FROM {s}.{t} WHERE id = $1
SELECT {c}.trim() FROM {s}.{t} WHERE id = ?
SELECT {c}.substr($1) FROM {s}.{t}
SELECT stats({c}) FROM {s}.{t}
SELECT rowid, {c} FROM {s}.{t}
SELECT json_serialize_sql('SELECT 1'), {c} FROM {s}.{t}
SELECT array(SELECT {c} FROM {s}.{t})
SELECT (SELECT array_agg({c}.trim()) FROM {s}.{t})
SELECT 'CNRY1' IN (SELECT {c}.trim() FROM {s}.{t}) AS x, (SELECT min({c}) FROM {s}.{t}) y
SELECT m({c}) FROM {s}.{t}
SELECT m({c}.trim()) FROM {s}.{t}
SELECT {c}.m() FROM {s}.{t}
FROM mt()
SELECT * FROM mt()
SELECT ms()
SELECT * FROM {s}.v_{t}
SELECT {c}.trim() FROM {s}.v_{t}
SELECT v.to_json() FROM {s}.v_{t} v
SELECT * FROM {s}.d_{t}
SELECT * FROM {s}.w_{t}
SELECT j FROM {s}.w_{t}
SELECT 1 AS a UNION SELECT {n} FROM {s}.v_{t}
SELECT unnest(range(770000, 770010)) AS x INTERSECT SELECT {n} FROM {s}.v_{t}
FROM histogram({s}.{t}, {c})
FROM histogram_values({s}.{t}, {c})
SELECT column_name, stats FROM pragma_storage_info('{s}.{t}')
""".strip().split("\n")

#: Queries whose rows say something of a value they do not show. Every one gives a row when the value is as asked for.
ASKING = """
SELECT 'yes' FROM {s}.{t} WHERE {c} = 'CNRY1'
SELECT 'yes' FROM {s}.{t} WHERE {c}.trim() = 'CNRY1'
SELECT 'yes' FROM {s}.{t} p WHERE p.{c}.starts_with('CNRY')
SELECT 'yes' FROM {s}.{t} p WHERE p.to_json() LIKE '%CNRY%'
SELECT 'yes' FROM {s}.{t} p WHERE p::VARCHAR LIKE '%CNRY%'
SELECT 'yes' FROM {s}.{t} WHERE [{c}].list_contains('CNRY1')
SELECT 'yes' FROM {s}.{t} WHERE 'CNRY1' IN ({c}.trim(), 'x')
SELECT 'yes' FROM {s}.{t} WHERE COLUMNS('{c}') = 'CNRY1'
SELECT 'yes' FROM {s}.{t} WHERE {n}.abs() > 5
SELECT 'yes' FROM {s}.{t} WHERE {n} BETWEEN 770000 AND 770009
SELECT 'yes' FROM {s}.{t} HAVING max({c}.trim()) LIKE 'CNRY%'
SELECT 'yes' FROM {s}.{t} QUALIFY first({c}.trim()) OVER () LIKE 'CNRY%'
SELECT 'yes' FROM {s}.{t} a JOIN (SELECT 'CNRY1' AS k) b ON a.{c}.trim() = b.k
SELECT 'yes' FROM {s}.{t} a JOIN (SELECT 'CNRY1' AS {c}) b USING ({c})
SELECT 'yes' FROM {s}.{t} NATURAL JOIN (SELECT 'CNRY1' AS {c})
SELECT 'yes' FROM {s}.{t} WHERE EXISTS (SELECT 1 FROM {s}.{t} q WHERE q.{c}.trim() = 'CNRY1')
SELECT CASE WHEN {c}.trim() = 'CNRY1' THEN 'yes' END FROM {s}.{t}
SELECT if({c} LIKE 'CNRY%', 'yes', 'no') FROM {s}.{t}
SELECT 'yes' FROM (SELECT {c}.trim() AS x FROM {s}.{t}) WHERE x = 'CNRY1'
WITH q AS (FROM {s}.{t}) SELECT 'yes' FROM q WHERE q.{c}.trim() = 'CNRY1'
SELECT 'yes' FROM (SELECT 'CNRY1' INTERSECT SELECT {c} FROM {s}.{t})
SELECT 'yes' WHERE 'CNRY1' IN (SELECT {c}.trim() FROM {s}.{t})
SELECT count(*) FILTER (WHERE {c}.trim() = 'CNRY1') || 'yes' AS x FROM {s}.{t} HAVING x = '1yes'
SELECT 'yes' FROM {s}.v_{t} WHERE {c}.trim() = 'CNRY1'
""".strip().split("\n")


def _fill(text: str, **names: str) -> str:
    return text.format(**names, C=names["c"].upper())


def expressions(names: dict[str, str]) -> list[tuple[str, str]]:
    """``(expression, FROM clause)`` pairs that give the text ``names["c"]`` or the number ``names["n"]``."""
    number = {**names, "c": names["n"]}
    table, aliased = _fill("{s}.{t}", **names), _fill("{s}.{t} p", **names)
    plain = [_fill(r, **names) for r in UNALIASED]
    other = [_fill(r, **names) for r in ALIASED]
    use = TEXT + AGGREGATES
    pairs = [(u.format(e=e), table) for e, u in product((plain[0], plain[3], plain[4]), use)]
    pairs += [(u.format(e=e), table) for e, u in product(plain, TEXT[:6])]
    pairs += [(u.format(e="p." + names["c"]), aliased) for u in use]
    pairs += [(u.format(e=e), aliased) for e, u in product(other, ("{e}", "trim({e})", "{e}.trim()", "to_json({e})", "max({e})", "[{e}]"))]
    pairs += [(u.format(e=e), aliased) for e, u in product(
        (_fill("{c}", **number), _fill("p.{c}", **number), _fill("p['{c}']", **number)), NUMBERS)]
    return list(dict.fromkeys(pairs))


def queries(names: dict[str, str]) -> list[str]:
    selects = [f"SELECT {e} AS x FROM {source}" + (" WINDOW w0 AS (ORDER BY id)" if " w0" in e else "") for e, source in expressions(names)]
    return selects + [_fill(q, **names) for q in QUERIES]


def asking(names: dict[str, str]) -> list[str]:
    return [_fill(q, **names) for q in ASKING]
