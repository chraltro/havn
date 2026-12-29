# Coming from Snowflake

havn runs **DuckDB**. Most SQL from Snowflake works as it is: `QUALIFY`, `GROUP BY ALL`, `EXCLUDE`, `ILIKE`, `PIVOT`, `ASOF JOIN`, `::` casts, `DATE_TRUNC`, `DATEDIFF('day', a, b)` and `LISTAGG`. This page lists what has another name or another place. An error about one of these names says the same.

## What it is called here

| In Snowflake | In havn |
|--------------|---------|
| A warehouse and its size | One machine runs everything. Limits are in [Resources](resources.md) |
| Database, schema | One file with the schemas `landing`, `bronze`, `silver` and `gold`. [Environments](environments.md) are separate files |
| `CREATE TABLE ... AS`, `CREATE VIEW` | A [model](transforms.md): a file in `transform/` with the `SELECT` in it |
| A dynamic table | A [live model](live-models.md) |
| Tasks | [Jobs](orchestration-jobs.md) under **Build > Orchestration** |
| Streams | Incremental [models](transforms.md), and [CDC](cdc.md) for sources |
| Stages, pipes, `COPY INTO` | [Connectors](connectors.md) under **Data > Data Sources**, or a script in `ingest/` |
| Zero-copy `CLONE` | A warehouse for each [git branch](branches.md): `havn branch enable` |
| Time travel, `AT` and `BEFORE` | Rewind under **Data > DAG**, and `havn version timeline --table gold.orders`. See [Versioning](versioning.md) |
| `UNDROP` | `havn version restore`. See [Versioning](versioning.md) |
| `ACCOUNT_USAGE` | The schema `_havn`, for administrators: `_havn.run_log`, `_havn.slow_queries`, `_havn.audit_log` |
| Masking and row access policies | [Masking](masking.md) and [Governance](governance.md) |
| Snowsight dashboards | [Dashboards](dashboards-sharing.md) |
| The Python connector, ODBC, JDBC | [Power BI, Tableau and Excel](bi-tools.md), [SQL API](sql-api.md), [Flight SQL](flight-sql.md) |

## Functions with another name

| Instead of | Write |
|------------|-------|
| `iff()`, `iif()` | if(condition, a, b) |
| `nvl()` | coalesce(a, b) |
| `nvl2()` | if(a IS NOT NULL, b, c) |
| `isnull()` | coalesce(a, b), or a IS NULL |
| `zeroifnull()` | coalesce(a, 0) |
| `nullifzero()` | nullif(a, 0) |
| `div0()` | coalesce(a / nullif(b, 0), 0) |
| `safe_divide()` | a / nullif(b, 0) |
| `equal_null()` | a IS NOT DISTINCT FROM b |
| `dateadd()`, `timestampadd()` | day + INTERVAL 7 DAY, or day + to_days(n) for a column |
| `add_months()` | day + INTERVAL 3 MONTH, or day + to_months(n) for a column |
| `months_between()` | datediff('month', from, to) |
| `timestampdiff()`, `timestamp_diff()` | datediff('day', from, to) |
| `date_from_parts()` | make_date(year, month, day) |
| `to_date()` | a::DATE, or strptime(a, '%d.%m.%Y')::DATE for a text in another order |
| `try_to_date()` | TRY_CAST(a AS DATE), or try_strptime(a, '%d.%m.%Y')::DATE |
| `parse_date()`, `str_to_date()` | strptime(a, '%d.%m.%Y')::DATE |
| `to_char()`, `to_varchar()` | strftime(day, '%Y-%m') for a date, a::VARCHAR for the rest |
| `format_date()`, `date_format()` | strftime(day, '%Y-%m') |
| `to_number()`, `to_decimal()` | a::DECIMAL(18, 2) |
| `to_double()` | a::DOUBLE |
| `to_boolean()` | a::BOOLEAN |
| `try_to_number()`, `try_to_decimal()` | TRY_CAST(a AS DECIMAL(18, 2)) |
| `try_to_timestamp()` | TRY_CAST(a AS TIMESTAMP) |
| `to_timestamp_ntz()` | a::TIMESTAMP |
| `convert_timezone()` | time AT TIME ZONE 'Europe/Oslo' |
| `sysdate()`, `getdate()`, `sysdatetime()` | now() |
| `curdate()` | current_date |
| `dayofweekiso()` | isodow(day) |
| `weekiso()` | week(day) |
| `startswith()` | starts_with(a, b) |
| `endswith()` | ends_with(a, b) |
| `charindex()` | strpos(text, part) |
| `strtok()` | split_part(text, ' ', 1) |
| `regexp_like()`, `rlike()` | regexp_matches(text, pattern) |
| `regexp_substr()` | regexp_extract(text, pattern) |
| `regexp_count()` | len(regexp_extract_all(text, pattern)) |
| `replicate()` | repeat(text, n) |
| `editdistance()` | levenshtein(a, b) |
| `sha2()` | sha256(a) |
| `md5_hex()` | md5(a) |
| `uuid_string()` | uuid() |
| `square()` | a * a |
| `boolor_agg()` | bool_or(a) |
| `booland_agg()` | bool_and(a) |
| `ratio_to_report()` | a / sum(a) OVER () |
| `percentile_cont()` | quantile_cont(a, 0.5) |
| `parse_json()` | a::JSON |
| `try_parse_json()` | TRY_CAST(a AS JSON) |
| `get_path()` | a->>'$.b.c' |
| `object_construct()` | json_object('name', value) |
| `object_keys()` | json_keys(a) |
| `array_size()` | len(list), or json_array_length(a) for JSON |
| `array_construct()` | [a, b] |
| `seq4()`, `generator()` | range(n), as in FROM range(10) |
| `flatten()` | unnest(list) for a list, json_each(a) for JSON |

## Small differences

- Names are not made upper case. `gold.Orders` and `gold.orders` are the same table, and columns keep the case they were written in.
- `a / b` of two whole numbers gives a decimal number. `a // b` gives a whole one.
- JSON is read with `a->>'$.field'`, not with `a:field`. `a->'$.field'` keeps it as JSON.
- `DATEDIFF` and `DATE_TRUNC` take the part as text: `'day'`, not `day`.
