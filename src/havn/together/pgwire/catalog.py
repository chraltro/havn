"""The system catalog a PostgreSQL client is shown.

Power BI, Tableau and every PostgreSQL driver ask ``pg_catalog`` and
``information_schema`` which schemas, tables, columns and types exist before
they send a query of their own. DuckDB's versions of those tables describe
DuckDB (they list havn's own ``_havn`` tables, lack what the drivers join on,
and number types differently), so the questions are answered from a small
database built for the purpose: an in-memory DuckDB that holds the catalog
tables as PostgreSQL lays them out, filled from the list of tables the
warehouse has. It holds no warehouse data and cannot read files.
"""

from __future__ import annotations

import contextlib
import threading
import time
import zlib
from dataclasses import dataclass, field

import duckdb

from havn.together.pgwire import pgtypes

PG_SCHEMA = "__pg"
INFO_SCHEMA = "__info"
SERVER_VERSION = "15.0"
SERVER_VERSION_NUM = "150000"
_FIRST_USER_OID = 16384
_OWNER_OID = 10


@dataclass
class Column:
    name: str
    duck_type: str
    nullable: bool = True
    comment: str | None = None


@dataclass
class Relation:
    schema: str
    name: str
    kind: str = "r"            # pg_class.relkind: r table, v view
    comment: str | None = None
    columns: list[Column] = field(default_factory=list)


def load_relations(conn: duckdb.DuckDBPyConnection) -> list[Relation]:
    """Every table and view of the warehouse a query may name, havn's own metadata left out."""
    rows = conn.execute(
        """
        SELECT c.schema_name, c.table_name, c.column_name, c.data_type, c.is_nullable, c.comment
        FROM duckdb_columns() c
        WHERE c.database_name = current_database() AND NOT c.internal
          AND c.schema_name NOT IN ('information_schema', 'pg_catalog')
          AND NOT starts_with(c.schema_name, '_havn')
        ORDER BY c.schema_name, c.table_name, c.column_index
        """
    ).fetchall()
    kinds = {
        (r[0], r[1]): ("v", r[2])
        for r in conn.execute(
            "SELECT schema_name, view_name, comment FROM duckdb_views() "
            "WHERE database_name = current_database() AND NOT internal"
        ).fetchall()
    }
    for r in conn.execute(
        "SELECT schema_name, table_name, comment FROM duckdb_tables() "
        "WHERE database_name = current_database() AND NOT internal"
    ).fetchall():
        kinds[(r[0], r[1])] = ("r", r[2])
    relations: dict[tuple[str, str], Relation] = {}
    for schema, table, column, kind, nullable, comment in rows:
        key = (schema, table)
        rel = relations.get(key)
        if rel is None:
            relkind, about = kinds.get(key, ("r", None))
            rel = relations[key] = Relation(schema, table, relkind, about)
        rel.columns.append(Column(column, str(kind), bool(nullable), comment))
    return list(relations.values())


# name -> columns as "name TYPE"; a row is given as a dict and what it leaves out is NULL.
_PG_TABLES: dict[str, str] = {
    "pg_namespace": "oid BIGINT, nspname VARCHAR, nspowner BIGINT, nspacl VARCHAR[]",
    "pg_class": (
        "oid BIGINT, relname VARCHAR, relnamespace BIGINT, reltype BIGINT, reloftype BIGINT, relowner BIGINT, "
        "relam BIGINT, relfilenode BIGINT, reltablespace BIGINT, relpages INTEGER, reltuples REAL, "
        "relallvisible INTEGER, reltoastrelid BIGINT, relhasindex BOOLEAN, relisshared BOOLEAN, "
        "relpersistence VARCHAR, relkind VARCHAR, relnatts SMALLINT, relchecks SMALLINT, relhasrules BOOLEAN, "
        "relhastriggers BOOLEAN, relhassubclass BOOLEAN, relrowsecurity BOOLEAN, relforcerowsecurity BOOLEAN, "
        "relispopulated BOOLEAN, relreplident VARCHAR, relispartition BOOLEAN, relrewrite BIGINT, "
        "relfrozenxid BIGINT, relminmxid BIGINT, relacl VARCHAR[], reloptions VARCHAR[], relpartbound VARCHAR"
    ),
    "pg_attribute": (
        "attrelid BIGINT, attname VARCHAR, atttypid BIGINT, attstattarget INTEGER, attlen SMALLINT, "
        "attnum SMALLINT, attndims INTEGER, attcacheoff INTEGER, atttypmod INTEGER, attbyval BOOLEAN, "
        "attstorage VARCHAR, attalign VARCHAR, attnotnull BOOLEAN, atthasdef BOOLEAN, atthasmissing BOOLEAN, "
        "attidentity VARCHAR, attgenerated VARCHAR, attisdropped BOOLEAN, attislocal BOOLEAN, "
        "attinhcount INTEGER, attcollation BIGINT, attcompression VARCHAR, attacl VARCHAR[], attoptions VARCHAR[], attfdwoptions VARCHAR[], "
        "attmissingval VARCHAR"
    ),
    "pg_type": (
        "oid BIGINT, typname VARCHAR, typnamespace BIGINT, typowner BIGINT, typlen SMALLINT, typbyval BOOLEAN, "
        "typtype VARCHAR, typcategory VARCHAR, typispreferred BOOLEAN, typisdefined BOOLEAN, typdelim VARCHAR, "
        "typrelid BIGINT, typsubscript BIGINT, typelem BIGINT, typarray BIGINT, typinput BIGINT, typoutput BIGINT, "
        "typreceive BIGINT, typsend BIGINT, typmodin BIGINT, typmodout BIGINT, typanalyze BIGINT, "
        "typalign VARCHAR, typstorage VARCHAR, typnotnull BOOLEAN, typbasetype BIGINT, typtypmod INTEGER, "
        "typndims INTEGER, typcollation BIGINT, typdefaultbin VARCHAR, typdefault VARCHAR, typacl VARCHAR[]"
    ),
    "pg_proc": (
        "oid BIGINT, proname VARCHAR, pronamespace BIGINT, proowner BIGINT, prolang BIGINT, procost REAL, "
        "prorows REAL, provariadic BIGINT, prosupport BIGINT, prokind VARCHAR, prosecdef BOOLEAN, "
        "proleakproof BOOLEAN, proisstrict BOOLEAN, proretset BOOLEAN, provolatile VARCHAR, proparallel VARCHAR, "
        "pronargs SMALLINT, pronargdefaults SMALLINT, prorettype BIGINT, proargtypes VARCHAR, "
        "proallargtypes VARCHAR, proargmodes VARCHAR, proargnames VARCHAR, proargdefaults VARCHAR, "
        "protrftypes VARCHAR, prosrc VARCHAR, probin VARCHAR, proconfig VARCHAR[], proacl VARCHAR[]"
    ),
    "pg_range": (
        "rngtypid BIGINT, rngsubtype BIGINT, rngmultitypid BIGINT, rngcollation BIGINT, rngsubopc BIGINT, "
        "rngcanonical BIGINT, rngsubdiff BIGINT"
    ),
    "pg_enum": "oid BIGINT, enumtypid BIGINT, enumsortorder REAL, enumlabel VARCHAR",
    "pg_description": "objoid BIGINT, classoid BIGINT, objsubid INTEGER, description VARCHAR",
    "pg_shdescription": "objoid BIGINT, classoid BIGINT, description VARCHAR",
    "pg_attrdef": "oid BIGINT, adrelid BIGINT, adnum SMALLINT, adbin VARCHAR",
    "pg_constraint": (
        "oid BIGINT, conname VARCHAR, connamespace BIGINT, contype VARCHAR, condeferrable BOOLEAN, "
        "condeferred BOOLEAN, convalidated BOOLEAN, conrelid BIGINT, contypid BIGINT, conindid BIGINT, "
        "conparentid BIGINT, confrelid BIGINT, confupdtype VARCHAR, confdeltype VARCHAR, confmatchtype VARCHAR, "
        "conislocal BOOLEAN, coninhcount INTEGER, connoinherit BOOLEAN, conkey SMALLINT[], confkey SMALLINT[], "
        "conpfeqop BIGINT[], conppeqop BIGINT[], conffeqop BIGINT[], conexclop BIGINT[], conbin VARCHAR, "
        "tableoid BIGINT"
    ),
    "pg_index": (
        "indexrelid BIGINT, indrelid BIGINT, indnatts SMALLINT, indnkeyatts SMALLINT, indisunique BOOLEAN, "
        "indnullsnotdistinct BOOLEAN, indisprimary BOOLEAN, indisexclusion BOOLEAN, indimmediate BOOLEAN, "
        "indisclustered BOOLEAN, indisvalid BOOLEAN, indcheckxmin BOOLEAN, indisready BOOLEAN, indislive BOOLEAN, "
        "indisreplident BOOLEAN, indkey SMALLINT[], indcollation BIGINT[], indclass BIGINT[], indoption SMALLINT[], "
        "indexprs VARCHAR, indpred VARCHAR"
    ),
    "pg_am": "oid BIGINT, amname VARCHAR, amhandler BIGINT, amtype VARCHAR",
    "pg_database": (
        "oid BIGINT, datname VARCHAR, datdba BIGINT, encoding INTEGER, datlocprovider VARCHAR, "
        "datistemplate BOOLEAN, datallowconn BOOLEAN, datconnlimit INTEGER, datfrozenxid BIGINT, "
        "datminmxid BIGINT, dattablespace BIGINT, datcollate VARCHAR, datctype VARCHAR, daticulocale VARCHAR, "
        "daticurules VARCHAR, datcollversion VARCHAR, datacl VARCHAR[]"
    ),
    "pg_roles": (
        "oid BIGINT, rolname VARCHAR, rolsuper BOOLEAN, rolinherit BOOLEAN, rolcreaterole BOOLEAN, "
        "rolcreatedb BOOLEAN, rolcanlogin BOOLEAN, rolreplication BOOLEAN, rolconnlimit INTEGER, "
        "rolpassword VARCHAR, rolvaliduntil TIMESTAMP, rolbypassrls BOOLEAN, rolconfig VARCHAR[]"
    ),
    "pg_user": (
        "usename VARCHAR, usesysid BIGINT, usecreatedb BOOLEAN, usesuper BOOLEAN, userepl BOOLEAN, "
        "usebypassrls BOOLEAN, passwd VARCHAR, valuntil TIMESTAMP, useconfig VARCHAR[]"
    ),
    "pg_auth_members": "roleid BIGINT, member BIGINT, grantor BIGINT, admin_option BOOLEAN",
    "pg_settings": (
        "name VARCHAR, setting VARCHAR, unit VARCHAR, category VARCHAR, short_desc VARCHAR, extra_desc VARCHAR, "
        "context VARCHAR, vartype VARCHAR, source VARCHAR, min_val VARCHAR, max_val VARCHAR, enumvals VARCHAR, "
        "boot_val VARCHAR, reset_val VARCHAR, sourcefile VARCHAR, sourceline INTEGER, pending_restart BOOLEAN"
    ),
    "pg_tables": (
        "schemaname VARCHAR, tablename VARCHAR, tableowner VARCHAR, tablespace VARCHAR, hasindexes BOOLEAN, "
        "hasrules BOOLEAN, hastriggers BOOLEAN, rowsecurity BOOLEAN"
    ),
    "pg_views": "schemaname VARCHAR, viewname VARCHAR, viewowner VARCHAR, definition VARCHAR",
    "pg_matviews": (
        "schemaname VARCHAR, matviewname VARCHAR, matviewowner VARCHAR, tablespace VARCHAR, hasindexes BOOLEAN, "
        "ispopulated BOOLEAN, definition VARCHAR"
    ),
    "pg_inherits": "inhrelid BIGINT, inhparent BIGINT, inhseqno INTEGER, inhdetachpending BOOLEAN",
    "pg_tablespace": "oid BIGINT, spcname VARCHAR, spcowner BIGINT, spcacl VARCHAR[], spcoptions VARCHAR[]",
    "pg_collation": (
        "oid BIGINT, collname VARCHAR, collnamespace BIGINT, collowner BIGINT, collprovider VARCHAR, "
        "collisdeterministic BOOLEAN, collencoding INTEGER, collcollate VARCHAR, collctype VARCHAR, "
        "colliculocale VARCHAR, collicurules VARCHAR, collversion VARCHAR"
    ),
    "pg_extension": (
        "oid BIGINT, extname VARCHAR, extowner BIGINT, extnamespace BIGINT, extrelocatable BOOLEAN, "
        "extversion VARCHAR, extconfig VARCHAR, extcondition VARCHAR"
    ),
    "pg_depend": (
        "classid BIGINT, objid BIGINT, objsubid INTEGER, refclassid BIGINT, refobjid BIGINT, "
        "refobjsubid INTEGER, deptype VARCHAR"
    ),
    "pg_language": (
        "oid BIGINT, lanname VARCHAR, lanowner BIGINT, lanispl BOOLEAN, lanpltrusted BOOLEAN, lanplcallfoid BIGINT, "
        "laninline BIGINT, lanvalidator BIGINT, lanacl VARCHAR[], tableoid BIGINT"
    ),
    "pg_sequence": (
        "seqrelid BIGINT, seqtypid BIGINT, seqstart BIGINT, seqincrement BIGINT, seqmax BIGINT, seqmin BIGINT, "
        "seqcache BIGINT, seqcycle BOOLEAN"
    ),
    "pg_trigger": "oid BIGINT, tgrelid BIGINT, tgname VARCHAR, tgfoid BIGINT, tgtype SMALLINT, tgenabled VARCHAR, tgisinternal BOOLEAN",
    "pg_rewrite": "oid BIGINT, rulename VARCHAR, ev_class BIGINT, ev_type VARCHAR, ev_enabled VARCHAR, is_instead BOOLEAN",
    "pg_policy": "oid BIGINT, polname VARCHAR, polrelid BIGINT, polcmd VARCHAR, polpermissive BOOLEAN, polroles BIGINT[], polqual VARCHAR, polwithcheck VARCHAR",
    "pg_partitioned_table": "partrelid BIGINT, partstrat VARCHAR, partnatts SMALLINT, partdefid BIGINT",
    "pg_foreign_table": "ftrelid BIGINT, ftserver BIGINT, ftoptions VARCHAR",
    "pg_foreign_server": "oid BIGINT, srvname VARCHAR, srvowner BIGINT, srvfdw BIGINT",
    "pg_foreign_data_wrapper": (
        "oid BIGINT, fdwname VARCHAR, fdwowner BIGINT, fdwhandler BIGINT, fdwvalidator BIGINT, fdwacl VARCHAR[], "
        "fdwoptions VARCHAR[]"
    ),
    "pg_stat_activity": (
        "datid BIGINT, datname VARCHAR, pid INTEGER, usesysid BIGINT, usename VARCHAR, application_name VARCHAR, "
        "client_addr VARCHAR, backend_start TIMESTAMP, state VARCHAR, query VARCHAR"
    ),
    "pg_stat_user_tables": "relid BIGINT, schemaname VARCHAR, relname VARCHAR, n_live_tup BIGINT",
    "pg_statio_user_tables": "relid BIGINT, schemaname VARCHAR, relname VARCHAR",
    "pg_indexes": "schemaname VARCHAR, tablename VARCHAR, indexname VARCHAR, tablespace VARCHAR, indexdef VARCHAR",
    "pg_operator": (
        "oid BIGINT, oprname VARCHAR, oprnamespace BIGINT, oprowner BIGINT, oprkind VARCHAR, oprcanmerge BOOLEAN, "
        "oprcanhash BOOLEAN, oprleft BIGINT, oprright BIGINT, oprresult BIGINT, oprcom BIGINT, oprnegate BIGINT, "
        "oprcode BIGINT, oprrest BIGINT, oprjoin BIGINT"
    ),
    "pg_opclass": (
        "oid BIGINT, opcmethod BIGINT, opcname VARCHAR, opcnamespace BIGINT, opcowner BIGINT, opcfamily BIGINT, "
        "opcintype BIGINT, opcdefault BOOLEAN, opckeytype BIGINT, tableoid BIGINT"
    ),
    "pg_aggregate": "aggfnoid BIGINT, aggkind VARCHAR",
    "pg_cast": (
        "oid BIGINT, castsource BIGINT, casttarget BIGINT, castfunc BIGINT, castcontext VARCHAR, castmethod VARCHAR"
    ),
    "pg_event_trigger": (
        "oid BIGINT, evtname VARCHAR, evtevent VARCHAR, evtowner BIGINT, evtfoid BIGINT, evtenabled VARCHAR, "
        "evttags VARCHAR[]"
    ),
    "pg_conversion": (
        "oid BIGINT, conname VARCHAR, connamespace BIGINT, conowner BIGINT, conforencoding INTEGER, "
        "contoencoding INTEGER, conproc BIGINT, condefault BOOLEAN"
    ),
    "pg_db_role_setting": "setdatabase BIGINT, setrole BIGINT, setconfig VARCHAR[]",
    "pg_ts_config": "oid BIGINT, cfgname VARCHAR, cfgnamespace BIGINT, cfgowner BIGINT, cfgparser BIGINT",
    "pg_ts_dict": "oid BIGINT, dictname VARCHAR, dictnamespace BIGINT, dictowner BIGINT, dicttemplate BIGINT",
    "pg_ts_parser": "oid BIGINT, prsname VARCHAR, prsnamespace BIGINT",
    "pg_ts_template": "oid BIGINT, tmplname VARCHAR, tmplnamespace BIGINT",
    "pg_publication": "oid BIGINT, pubname VARCHAR, pubowner BIGINT, puballtables BOOLEAN, pubinsert BOOLEAN, pubupdate BOOLEAN, pubdelete BOOLEAN, pubtruncate BOOLEAN, pubviaroot BOOLEAN",
    "pg_subscription": (
        "oid BIGINT, subdbid BIGINT, subname VARCHAR, subowner BIGINT, subenabled BOOLEAN, "
        "subpublications VARCHAR[]"
    ),
    "pg_largeobject_metadata": "oid BIGINT, lomowner BIGINT, lomacl VARCHAR[]",
    "pg_opfamily": (
        "oid BIGINT, opfmethod BIGINT, opfname VARCHAR, opfnamespace BIGINT, opfowner BIGINT, tableoid BIGINT"
    ),
    "pg_statistic_ext": (
        "oid BIGINT, stxrelid BIGINT, stxname VARCHAR, stxnamespace BIGINT, stxowner BIGINT, "
        "stxstattarget INTEGER, stxkeys SMALLINT[], stxkind VARCHAR[], stxexprs VARCHAR"
    ),
    "pg_publication_rel": "oid BIGINT, prpubid BIGINT, prrelid BIGINT, prqual VARCHAR, prattrs SMALLINT[]",
    "pg_publication_namespace": "oid BIGINT, pnpubid BIGINT, pnnspid BIGINT",
    "pg_locks": "locktype VARCHAR, pid INTEGER, mode VARCHAR, granted BOOLEAN",
    "pg_timezone_names": "name VARCHAR, abbrev VARCHAR, utc_offset VARCHAR, is_dst BOOLEAN",
    # Not PostgreSQL's: what the casts to regclass and regtype and format_type() look names up in.
    "havn_type_names": "oid BIGINT, typname VARCHAR, sql_name VARCHAR",
    "havn_relation_names": "oid BIGINT, name VARCHAR",
}

_INFO_TABLES: dict[str, str] = {
    "schemata": (
        "catalog_name VARCHAR, schema_name VARCHAR, schema_owner VARCHAR, default_character_set_catalog VARCHAR, "
        "default_character_set_schema VARCHAR, default_character_set_name VARCHAR, sql_path VARCHAR"
    ),
    "tables": (
        "table_catalog VARCHAR, table_schema VARCHAR, table_name VARCHAR, table_type VARCHAR, "
        "self_referencing_column_name VARCHAR, reference_generation VARCHAR, user_defined_type_catalog VARCHAR, "
        "user_defined_type_schema VARCHAR, user_defined_type_name VARCHAR, is_insertable_into VARCHAR, "
        "is_typed VARCHAR, commit_action VARCHAR"
    ),
    "columns": (
        "table_catalog VARCHAR, table_schema VARCHAR, table_name VARCHAR, column_name VARCHAR, "
        "ordinal_position INTEGER, column_default VARCHAR, is_nullable VARCHAR, data_type VARCHAR, "
        "character_maximum_length INTEGER, character_octet_length INTEGER, numeric_precision INTEGER, "
        "numeric_precision_radix INTEGER, numeric_scale INTEGER, datetime_precision INTEGER, "
        "interval_type VARCHAR, interval_precision INTEGER, character_set_catalog VARCHAR, "
        "character_set_schema VARCHAR, character_set_name VARCHAR, collation_catalog VARCHAR, "
        "collation_schema VARCHAR, collation_name VARCHAR, domain_catalog VARCHAR, domain_schema VARCHAR, "
        "domain_name VARCHAR, udt_catalog VARCHAR, udt_schema VARCHAR, udt_name VARCHAR, scope_catalog VARCHAR, "
        "scope_schema VARCHAR, scope_name VARCHAR, maximum_cardinality INTEGER, dtd_identifier VARCHAR, "
        "is_self_referencing VARCHAR, is_identity VARCHAR, identity_generation VARCHAR, identity_start VARCHAR, "
        "identity_increment VARCHAR, identity_maximum VARCHAR, identity_minimum VARCHAR, identity_cycle VARCHAR, "
        "is_generated VARCHAR, generation_expression VARCHAR, is_updatable VARCHAR"
    ),
    "views": (
        "table_catalog VARCHAR, table_schema VARCHAR, table_name VARCHAR, view_definition VARCHAR, "
        "check_option VARCHAR, is_updatable VARCHAR, is_insertable_into VARCHAR, is_trigger_updatable VARCHAR, "
        "is_trigger_deletable VARCHAR, is_trigger_insertable_into VARCHAR"
    ),
    "table_constraints": (
        "constraint_catalog VARCHAR, constraint_schema VARCHAR, constraint_name VARCHAR, table_catalog VARCHAR, "
        "table_schema VARCHAR, table_name VARCHAR, constraint_type VARCHAR, is_deferrable VARCHAR, "
        "initially_deferred VARCHAR, enforced VARCHAR"
    ),
    "key_column_usage": (
        "constraint_catalog VARCHAR, constraint_schema VARCHAR, constraint_name VARCHAR, table_catalog VARCHAR, "
        "table_schema VARCHAR, table_name VARCHAR, column_name VARCHAR, ordinal_position INTEGER, "
        "position_in_unique_constraint INTEGER"
    ),
    "referential_constraints": (
        "constraint_catalog VARCHAR, constraint_schema VARCHAR, constraint_name VARCHAR, "
        "unique_constraint_catalog VARCHAR, unique_constraint_schema VARCHAR, unique_constraint_name VARCHAR, "
        "match_option VARCHAR, update_rule VARCHAR, delete_rule VARCHAR"
    ),
    "constraint_column_usage": (
        "table_catalog VARCHAR, table_schema VARCHAR, table_name VARCHAR, column_name VARCHAR, "
        "constraint_catalog VARCHAR, constraint_schema VARCHAR, constraint_name VARCHAR"
    ),
    "constraint_table_usage": (
        "table_catalog VARCHAR, table_schema VARCHAR, table_name VARCHAR, constraint_catalog VARCHAR, "
        "constraint_schema VARCHAR, constraint_name VARCHAR"
    ),
    "check_constraints": (
        "constraint_catalog VARCHAR, constraint_schema VARCHAR, constraint_name VARCHAR, check_clause VARCHAR"
    ),
    "character_sets": (
        "character_set_catalog VARCHAR, character_set_schema VARCHAR, character_set_name VARCHAR, "
        "character_repertoire VARCHAR, form_of_use VARCHAR, default_collate_catalog VARCHAR, "
        "default_collate_schema VARCHAR, default_collate_name VARCHAR"
    ),
    "routines": (
        "specific_catalog VARCHAR, specific_schema VARCHAR, specific_name VARCHAR, routine_catalog VARCHAR, "
        "routine_schema VARCHAR, routine_name VARCHAR, routine_type VARCHAR, data_type VARCHAR"
    ),
    "parameters": (
        "specific_catalog VARCHAR, specific_schema VARCHAR, specific_name VARCHAR, ordinal_position INTEGER, "
        "parameter_mode VARCHAR, parameter_name VARCHAR, data_type VARCHAR"
    ),
    "sequences": (
        "sequence_catalog VARCHAR, sequence_schema VARCHAR, sequence_name VARCHAR, data_type VARCHAR"
    ),
    "table_privileges": (
        "grantor VARCHAR, grantee VARCHAR, table_catalog VARCHAR, table_schema VARCHAR, table_name VARCHAR, "
        "privilege_type VARCHAR, is_grantable VARCHAR, with_hierarchy VARCHAR"
    ),
    "column_privileges": (
        "grantor VARCHAR, grantee VARCHAR, table_catalog VARCHAR, table_schema VARCHAR, table_name VARCHAR, "
        "column_name VARCHAR, privilege_type VARCHAR, is_grantable VARCHAR"
    ),
    "enabled_roles": "role_name VARCHAR",
    "applicable_roles": "grantee VARCHAR, role_name VARCHAR, is_grantable VARCHAR",
    "information_schema_catalog_name": "catalog_name VARCHAR",
    "triggers": "trigger_catalog VARCHAR, trigger_schema VARCHAR, trigger_name VARCHAR, event_object_table VARCHAR",
    "domains": "domain_catalog VARCHAR, domain_schema VARCHAR, domain_name VARCHAR, data_type VARCHAR",
    "element_types": "object_catalog VARCHAR, object_schema VARCHAR, object_name VARCHAR, data_type VARCHAR",
    "user_defined_types": "user_defined_type_catalog VARCHAR, user_defined_type_schema VARCHAR, user_defined_type_name VARCHAR",
}
PG_TABLE_NAMES = frozenset(_PG_TABLES)
INFO_TABLE_NAMES = frozenset(_INFO_TABLES)

# name -> body per signature. Scalar unless the body starts with TABLE.
# The words PostgreSQL has and standard SQL does not, which is what a driver asks this list for.
_KEYWORDS = (
    "abort", "access", "aggregate", "also", "analyse", "analyze", "backward", "bit", "cache", "checkpoint",
    "class", "cluster", "comment", "concurrently", "connection", "conversion", "copy", "csv", "database",
    "delimiter", "delimiters", "do", "encoding", "encrypted", "exclusive", "explain", "force", "forward",
    "freeze", "handler", "header", "ilike", "immutable", "implicit", "index", "indexes", "inherit", "inherits",
    "instead", "isnull", "lancompiler", "limit", "listen", "load", "location", "lock", "mode", "move",
    "nothing", "notify", "notnull", "nowait", "off", "offset", "oids", "operator", "owned", "owner",
    "password", "prepared", "procedural", "quote", "reassign", "recheck", "reindex", "rename", "replace",
    "reset", "restrict", "returning", "rule", "setof", "share", "show", "stable", "statistics", "stdin",
    "stdout", "storage", "strict", "sysid", "tablespace", "temp", "template", "truncate", "trusted",
    "unencrypted", "unlisten", "until", "vacuum", "valid", "validator", "verbose", "volatile",
)

_MACROS: dict[str, list[tuple[str, str]]] = {
    "format_type": [("type_oid, typemod", (
        "CASE WHEN type_oid IS NULL THEN NULL "
        "WHEN type_oid = 1700 AND typemod IS NOT NULL AND typemod >= 4 "
        "THEN 'numeric(' || ((typemod - 4) >> 16) || ',' || ((typemod - 4) & 65535) || ')' "
        f"ELSE coalesce((SELECT n.sql_name FROM {PG_SCHEMA}.havn_type_names n WHERE n.oid = type_oid), '???') END"
    ))],
    "pg_get_expr": [("a, b", "CAST(NULL AS VARCHAR)"), ("a, b, c", "CAST(NULL AS VARCHAR)")],
    "obj_description": [
        ("o", f"(SELECT d.description FROM {PG_SCHEMA}.pg_description d WHERE d.objoid = o AND d.objsubid = 0)"),
        ("o, c", f"(SELECT d.description FROM {PG_SCHEMA}.pg_description d WHERE d.objoid = o AND d.objsubid = 0)"),
    ],
    "col_description": [
        ("o, n", f"(SELECT d.description FROM {PG_SCHEMA}.pg_description d WHERE d.objoid = o AND d.objsubid = n)"),
    ],
    "shobj_description": [("o, c", "CAST(NULL AS VARCHAR)")],
    "pg_get_userbyid": [("o", f"coalesce((SELECT r.rolname FROM {PG_SCHEMA}.pg_roles r WHERE r.oid = o), 'unknown (OID=' || o || ')')")],
    "pg_table_is_visible": [("o", "true")],
    "pg_type_is_visible": [("o", "true")],
    "pg_function_is_visible": [("o", "true")],
    "pg_opclass_is_visible": [("o", "true")],
    "pg_statistics_obj_is_visible": [("o", "true")],
    "current_setting": [("n", f"(SELECT max(s.setting) FROM {PG_SCHEMA}.pg_settings s WHERE s.name = n)")],
    "has_schema_privilege": [("a, b", "true"), ("a, b, c", "true")],
    "has_table_privilege": [("a, b", "true"), ("a, b, c", "true")],
    "has_column_privilege": [("a, b, c", "true"), ("a, b, c, d", "true")],
    "has_database_privilege": [("a, b", "true"), ("a, b, c", "true")],
    "has_any_column_privilege": [("a, b", "true"), ("a, b, c", "true")],
    "pg_has_role": [("a, b", "true"), ("a, b, c", "true")],
    "pg_get_constraintdef": [("o", "CAST(NULL AS VARCHAR)"), ("o, p", "CAST(NULL AS VARCHAR)")],
    "pg_get_indexdef": [("o", "CAST(NULL AS VARCHAR)"), ("o, c, p", "CAST(NULL AS VARCHAR)")],
    "pg_get_viewdef": [("o", "CAST(NULL AS VARCHAR)"), ("o, p", "CAST(NULL AS VARCHAR)")],
    "pg_get_partkeydef": [("o", "CAST(NULL AS VARCHAR)")],
    "pg_get_function_arguments": [("o", "CAST(NULL AS VARCHAR)")],
    "pg_get_function_identity_arguments": [("o", "CAST(NULL AS VARCHAR)")],
    "pg_get_function_result": [("o", "CAST(NULL AS VARCHAR)")],
    "pg_get_serial_sequence": [("t, c", "CAST(NULL AS VARCHAR)")],
    "pg_get_statisticsobjdef_columns": [("o", "CAST(NULL AS VARCHAR)")],
    "pg_encoding_to_char": [("e", "'UTF8'")],
    "pg_char_to_encoding": [("e", "6")],
    "pg_relation_size": [("o", "CAST(0 AS BIGINT)"), ("o, f", "CAST(0 AS BIGINT)")],
    "pg_total_relation_size": [("o", "CAST(0 AS BIGINT)")],
    "pg_table_size": [("o", "CAST(0 AS BIGINT)")],
    "pg_get_triggerdef": [("o", "CAST(NULL AS VARCHAR)"), ("o, p", "CAST(NULL AS VARCHAR)")],
    "pg_get_ruledef": [("o", "CAST(NULL AS VARCHAR)"), ("o, p", "CAST(NULL AS VARCHAR)")],
    "pg_indexes_size": [("o", "CAST(0 AS BIGINT)")],
    "pg_database_size": [("o", "CAST(0 AS BIGINT)")],
    "pg_size_pretty": [("n", "n || ' bytes'")],
    "pg_is_in_recovery": [("", "false")],
    "pg_tablespace_location": [("o", "''")],
    "pg_relation_is_publishable": [("o", "false")],
    "txid_current": [("", "CAST(1 AS BIGINT)")],
    "pg_current_xact_id": [("", "CAST(1 AS BIGINT)")],
    "pg_postmaster_start_time": [("", "CAST(now() AS TIMESTAMP)")],
    "pg_conf_load_time": [("", "CAST(now() AS TIMESTAMP)")],
    "quote_ident": [("s", "'\"' || replace(s, '\"', '\"\"') || '\"'")],
    "pg_get_keywords": [("", "TABLE SELECT unnest(" + repr(list(_KEYWORDS)) + ") AS word, "
                         "'U' AS catcode, 'unreserved' AS catdesc")],
    "pg_advisory_unlock_all": [("", "CAST(NULL AS VARCHAR)")],
    "_pg_expandarray": [("a", "{'x': a[1], 'n': 1}")],
    "array_upper": [("a, d", "CAST(len(a) AS INTEGER)")],
    "array_lower": [("a, d", "1")],
    "array_remove": [("a, x", "list_filter(a, lambda e: e IS DISTINCT FROM x)")],
    "pg_listening_channels": [("", "TABLE SELECT CAST(NULL AS VARCHAR) AS pg_listening_channels WHERE false")],
}
MACRO_NAMES = frozenset(_MACROS)


def _stable_oids(names: list[str]) -> dict[str, int]:
    """An OID per name that stays the same as other names come and go."""
    taken: set[int] = set()
    out: dict[str, int] = {}
    for name in sorted(names):
        oid = _FIRST_USER_OID + zlib.crc32(name.encode("utf-8")) % 1_000_000_000
        while oid in taken:
            oid += 1
        taken.add(oid)
        out[name] = oid
    return out


def _column_facts(duck_type: str) -> dict:
    """What information_schema.columns says about a column of this type."""
    oid, typmod = pgtypes.pg_type_of(duck_type)
    kind = pgtypes.BY_OID[oid]
    facts: dict = {"data_type": kind.sql_name, "udt_name": kind.name}
    if oid == pgtypes.NUMERIC and typmod >= 4:
        facts.update(numeric_precision=(typmod - 4) >> 16, numeric_precision_radix=10,
                     numeric_scale=(typmod - 4) & 0xFFFF)
    elif oid == pgtypes.NUMERIC:
        facts.update(numeric_precision_radix=10)
    elif oid in (pgtypes.INT2, pgtypes.INT4, pgtypes.INT8):
        facts.update(numeric_precision=kind.length * 8, numeric_precision_radix=2, numeric_scale=0)
    elif oid == pgtypes.FLOAT4:
        facts.update(numeric_precision=24, numeric_precision_radix=2)
    elif oid == pgtypes.FLOAT8:
        facts.update(numeric_precision=53, numeric_precision_radix=2)
    elif oid == pgtypes.TEXT:
        facts.update(character_octet_length=1073741824)
    elif oid == pgtypes.DATE:
        facts.update(datetime_precision=0)
    elif oid in (pgtypes.TIME, pgtypes.TIMESTAMP, pgtypes.TIMESTAMPTZ, pgtypes.INTERVAL):
        facts.update(datetime_precision=6)
    return facts


def settings(database: str, username: str) -> dict[str, str]:
    """What SHOW, current_setting() and pg_settings answer."""
    return {
        "server_version": SERVER_VERSION,
        "server_version_num": SERVER_VERSION_NUM,
        "server_encoding": "UTF8",
        "client_encoding": "UTF8",
        "application_name": "",
        "datestyle": "ISO, MDY",
        "intervalstyle": "postgres",
        "timezone": "UTC",
        "integer_datetimes": "on",
        "standard_conforming_strings": "on",
        "search_path": '"$user", public',
        "transaction_isolation": "read committed",
        "default_transaction_isolation": "read committed",
        "transaction_read_only": "on",
        "default_transaction_read_only": "on",
        "is_superuser": "off",
        "session_authorization": username,
        "lc_collate": "en_US.UTF-8",
        "lc_ctype": "en_US.UTF-8",
        "lc_messages": "en_US.UTF-8",
        "lc_monetary": "en_US.UTF-8",
        "lc_numeric": "en_US.UTF-8",
        "lc_time": "en_US.UTF-8",
        "max_identifier_length": "63",
        "max_index_keys": "32",
        "max_function_args": "100",
        "extra_float_digits": "1",
        "bytea_output": "hex",
        "statement_timeout": "0",
        "lock_timeout": "0",
        "idle_in_transaction_session_timeout": "0",
        "escape_string_warning": "on",
        "backslash_quote": "safe_encoding",
        "client_min_messages": "notice",
        "row_security": "on",
        "max_connections": "100",
        "ssl": "on",
        "block_size": "8192",
        "in_hot_standby": "off",
    }


#: Catalog queries running at once, and for one person.
MAX_CATALOG_QUERIES = 6
MAX_CATALOG_QUERIES_PER_USER = 2
# Counted over every catalog there is: a client picks the database name, and
# with it which catalog it asks.
_SLOTS_FREE = threading.Condition()
_SLOTS_TAKEN: dict[str, int] = {}


class Catalog:
    """The catalog database for one person: its tables, and cursors to ask it with."""

    def __init__(self, relations: list[Relation], *, database: str, username: str):
        self.database = database
        self.username = username
        self.built_at = time.monotonic()
        self.schemas = sorted({r.schema for r in relations})
        self.relations = {(r.schema.lower(), r.name.lower()) for r in relations}
        self._conn = duckdb.connect(":memory:", config={
            "enable_external_access": False,
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
            "allow_community_extensions": False,
            # No look into the home directory of whoever runs the server, whose path an error would name.
            "allow_persistent_secrets": False,
            "threads": 2,
            "memory_limit": "256MB",
            # No spilling to disk: with a temp directory DuckDB lets queries read files in it.
            "temp_directory": "",
        })
        self._lock = threading.Lock()
        # Catalog questions are small. A few at a time, and fewer for one person,
        # keeps one that is not from taking the machine or the places of others.
        self._slots_free = _SLOTS_FREE
        self._slots_taken = _SLOTS_TAKEN
        self._build(relations)
        # After the tables are in: nothing a query sends can change a setting.
        self._conn.execute("SET lock_configuration = true")

    def cursor(self) -> duckdb.DuckDBPyConnection:
        with self._lock:
            return self._conn.cursor()

    @contextlib.contextmanager
    def slot(self, wait_s: float = 15.0, username: str = ""):
        """One of the few places to run a catalog query; TimeoutError when none frees up."""
        deadline = time.monotonic() + wait_s
        with self._slots_free:
            while (sum(self._slots_taken.values()) >= MAX_CATALOG_QUERIES
                   or self._slots_taken.get(username, 0) >= MAX_CATALOG_QUERIES_PER_USER):
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError("the catalog is busy")
                self._slots_free.wait(left)
            self._slots_taken[username] = self._slots_taken.get(username, 0) + 1
        try:
            yield
        finally:
            with self._slots_free:
                left = self._slots_taken.get(username, 1) - 1
                if left > 0:
                    self._slots_taken[username] = left
                else:
                    self._slots_taken.pop(username, None)
                self._slots_free.notify_all()

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass

    # -- building ----------------------------------------------------------

    def _insert(self, schema: str, table: str, rows: list[dict]) -> None:
        if not rows:
            return
        spec = (_PG_TABLES if schema == PG_SCHEMA else _INFO_TABLES)[table]
        names = [part.strip().split(" ", 1)[0] for part in spec.split(",")]
        import pyarrow as pa

        # As one Arrow table: a statement per row, or one with every value
        # bound, takes seconds for a warehouse with thousands of columns.
        batch = pa.table({name: [row.get(name) for row in rows] for name in names})
        self._conn.register("havn_catalog_rows", batch)
        try:
            self._conn.execute(
                f"INSERT INTO {schema}.{table} ({', '.join(names)}) SELECT * FROM havn_catalog_rows")
        finally:
            self._conn.unregister("havn_catalog_rows")

    def _build(self, relations: list[Relation]) -> None:
        c = self._conn
        c.execute(f"CREATE SCHEMA {PG_SCHEMA}")
        c.execute(f"CREATE SCHEMA {INFO_SCHEMA}")
        # Every PostgreSQL table has the hidden column tableoid, and psql joins on it.
        ddl = [f"CREATE TABLE {PG_SCHEMA}.{name} ({spec}{'' if 'tableoid' in spec else ', tableoid BIGINT'})"
               for name, spec in _PG_TABLES.items()]
        ddl += [f"CREATE TABLE {INFO_SCHEMA}.{name} ({spec})" for name, spec in _INFO_TABLES.items()]
        for name, signatures in _MACROS.items():
            bodies = ", ".join(
                f"({args}) AS {body}" if body.startswith("TABLE ") else f"({args}) AS ({body})"
                for args, body in signatures
            )
            ddl.append(f"CREATE MACRO {PG_SCHEMA}.{name}{bodies}")
        c.execute(";\n".join(ddl))

        schema_oids = {"pg_catalog": 11, "public": 2200, "information_schema": 13183}
        schema_oids.update({
            name: oid for name, oid in _stable_oids([f"schema:{s}" for s in self.schemas]).items()
        })
        namespace = {s: schema_oids[f"schema:{s}"] for s in self.schemas if s not in ("public",)}
        namespace.setdefault("public", 2200)
        self._insert(PG_SCHEMA, "pg_namespace", [
            {"oid": 11, "nspname": "pg_catalog", "nspowner": _OWNER_OID},
            {"oid": 13183, "nspname": "information_schema", "nspowner": _OWNER_OID},
            *({"oid": oid, "nspname": name, "nspowner": _OWNER_OID} for name, oid in sorted(namespace.items())),
        ])

        self._types()
        rel_oids = _stable_oids([f"{r.schema}.{r.name}" for r in relations])
        classes, attributes, descriptions, names = [], [], [], []
        info_tables, info_columns, info_views, pg_tables, pg_views = [], [], [], [], []
        for r in relations:
            oid = rel_oids[f"{r.schema}.{r.name}"]
            classes.append({
                "oid": oid, "relname": r.name, "relnamespace": namespace[r.schema], "reltype": 0, "reloftype": 0,
                "relowner": _OWNER_OID, "relam": 2 if r.kind == "r" else 0, "relfilenode": oid,
                "reltablespace": 0, "relpages": 0, "reltuples": -1, "relallvisible": 0, "reltoastrelid": 0,
                "relhasindex": False, "relisshared": False, "relpersistence": "p", "relkind": r.kind,
                "relnatts": len(r.columns), "relchecks": 0, "relhasrules": r.kind == "v",
                "relhastriggers": False, "relhassubclass": False, "relrowsecurity": False,
                "relforcerowsecurity": False, "relispopulated": True, "relreplident": "d",
                "relispartition": False, "relrewrite": 0, "relfrozenxid": 0, "relminmxid": 0,
            })
            names.append({"oid": oid, "name": f"{r.schema}.{r.name}"})
            names.append({"oid": oid, "name": f'"{r.schema}"."{r.name}"'})
            names.append({"oid": oid, "name": r.name})
            if r.comment:
                descriptions.append({"objoid": oid, "classoid": 1259, "objsubid": 0, "description": r.comment})
            info_tables.append({
                "table_catalog": self.database, "table_schema": r.schema, "table_name": r.name,
                "table_type": "BASE TABLE" if r.kind == "r" else "VIEW", "is_insertable_into": "NO",
                "is_typed": "NO",
            })
            if r.kind == "v":
                info_views.append({"table_catalog": self.database, "table_schema": r.schema, "table_name": r.name,
                                   "check_option": "NONE", "is_updatable": "NO", "is_insertable_into": "NO",
                                   "is_trigger_updatable": "NO", "is_trigger_deletable": "NO",
                                   "is_trigger_insertable_into": "NO"})
                pg_views.append({"schemaname": r.schema, "viewname": r.name, "viewowner": self.username})
            else:
                pg_tables.append({"schemaname": r.schema, "tablename": r.name, "tableowner": self.username,
                                  "hasindexes": False, "hasrules": False, "hastriggers": False,
                                  "rowsecurity": False})
            for position, col in enumerate(r.columns, start=1):
                type_oid, typmod = pgtypes.pg_type_of(col.duck_type)
                kind = pgtypes.BY_OID[type_oid]
                attributes.append({
                    "attrelid": oid, "attname": col.name, "atttypid": type_oid, "attstattarget": -1,
                    "attlen": kind.length, "attnum": position, "attndims": 0, "attcacheoff": -1,
                    "atttypmod": typmod, "attbyval": kind.byval, "attstorage": "p" if kind.byval else "x",
                    "attalign": "i", "attnotnull": not col.nullable, "atthasdef": False, "atthasmissing": False,
                    "attidentity": "", "attgenerated": "", "attcompression": "", "attisdropped": False, "attislocal": True,
                    "attinhcount": 0, "attcollation": 100 if kind.category == "S" else 0,
                })
                if col.comment:
                    descriptions.append({"objoid": oid, "classoid": 1259, "objsubid": position,
                                         "description": col.comment})
                info_columns.append({
                    "table_catalog": self.database, "table_schema": r.schema, "table_name": r.name,
                    "column_name": col.name, "ordinal_position": position,
                    "is_nullable": "YES" if col.nullable else "NO", "udt_catalog": self.database,
                    "udt_schema": "pg_catalog", "dtd_identifier": str(position), "is_self_referencing": "NO",
                    "is_identity": "NO", "is_generated": "NEVER", "is_updatable": "NO",
                    **_column_facts(col.duck_type),
                })
        self._insert(PG_SCHEMA, "pg_class", classes)
        self._insert(PG_SCHEMA, "pg_attribute", attributes)
        self._insert(PG_SCHEMA, "pg_description", descriptions)
        self._insert(PG_SCHEMA, "havn_relation_names", names)
        self._insert(PG_SCHEMA, "pg_tables", pg_tables)
        self._insert(PG_SCHEMA, "pg_views", pg_views)
        self._insert(INFO_SCHEMA, "tables", info_tables)
        self._insert(INFO_SCHEMA, "columns", info_columns)
        self._insert(INFO_SCHEMA, "views", info_views)
        self._insert(INFO_SCHEMA, "schemata", [
            {"catalog_name": self.database, "schema_name": name, "schema_owner": self.username}
            for name in ["pg_catalog", "information_schema", *sorted(namespace)]
        ])
        self._insert(INFO_SCHEMA, "character_sets", [{
            "character_set_name": "UTF8", "character_repertoire": "UCS", "form_of_use": "UTF8",
            "default_collate_catalog": self.database, "default_collate_schema": "pg_catalog",
            "default_collate_name": "en_US.UTF-8",
        }])
        self._insert(INFO_SCHEMA, "information_schema_catalog_name", [{"catalog_name": self.database}])
        self._insert(INFO_SCHEMA, "enabled_roles", [{"role_name": self.username}])
        self._insert(PG_SCHEMA, "pg_database", [{
            "oid": 16000, "datname": self.database, "datdba": _OWNER_OID, "encoding": 6, "datlocprovider": "c",
            "datistemplate": False, "datallowconn": True, "datconnlimit": -1, "datfrozenxid": 0,
            "datminmxid": 0, "dattablespace": 1663, "datcollate": "en_US.UTF-8", "datctype": "en_US.UTF-8",
        }])
        self._insert(PG_SCHEMA, "pg_roles", [{
            "oid": _OWNER_OID, "rolname": self.username, "rolsuper": False, "rolinherit": True,
            "rolcreaterole": False, "rolcreatedb": False, "rolcanlogin": True, "rolreplication": False,
            "rolconnlimit": -1, "rolbypassrls": False,
        }])
        self._insert(PG_SCHEMA, "pg_user", [{
            "usename": self.username, "usesysid": _OWNER_OID, "usecreatedb": False, "usesuper": False,
            "userepl": False, "usebypassrls": False,
        }])
        self._insert(PG_SCHEMA, "pg_am", [
            {"oid": 2, "amname": "heap", "amhandler": 3, "amtype": "t"},
            {"oid": 403, "amname": "btree", "amhandler": 330, "amtype": "i"},
        ])
        self._insert(PG_SCHEMA, "pg_tablespace", [
            {"oid": 1663, "spcname": "pg_default", "spcowner": _OWNER_OID},
        ])
        self._insert(PG_SCHEMA, "pg_language", [
            {"oid": 12, "lanname": "internal", "lanowner": _OWNER_OID, "lanispl": False, "lanpltrusted": False},
            {"oid": 14, "lanname": "sql", "lanowner": _OWNER_OID, "lanispl": False, "lanpltrusted": True},
        ])
        self._insert(PG_SCHEMA, "pg_collation", [
            {"oid": 100, "collname": "default", "collnamespace": 11, "collowner": _OWNER_OID,
             "collprovider": "d", "collisdeterministic": True, "collencoding": -1},
        ])
        self._insert(PG_SCHEMA, "pg_settings", [
            {"name": name, "setting": value, "category": "Preset Options", "short_desc": "", "context": "internal",
             "vartype": "string", "source": "default", "boot_val": value, "reset_val": value,
             "pending_restart": False}
            for name, value in settings(self.database, self.username).items()
        ])

    def _types(self) -> None:
        types, procs, names = [], [], []
        procs.append({"oid": 2400, "proname": "array_recv", "pronamespace": 11, "proowner": _OWNER_OID,
                      "prolang": 12, "prokind": "f", "proretset": False, "pronargs": 3, "prorettype": 2277})
        procs.append({"oid": 2401, "proname": "array_send", "pronamespace": 11, "proowner": _OWNER_OID,
                      "prolang": 12, "prokind": "f", "proretset": False, "pronargs": 1, "prorettype": 17})

        procs.append({"oid": 750, "proname": "array_in", "pronamespace": 11, "proowner": _OWNER_OID,
                      "prolang": 12, "prokind": "f", "proretset": False, "pronargs": 3, "prorettype": 2277})
        procs.append({"oid": 751, "proname": "array_out", "pronamespace": 11, "proowner": _OWNER_OID,
                      "prolang": 12, "prokind": "f", "proretset": False, "pronargs": 1, "prorettype": 2275})

        def row(oid, name, length, category, *, kind="b", elem=0, array=0, byval=False, recv=0, send=0, delim=","):
            is_array = recv == 2400
            return {
                "oid": oid, "typname": name, "typnamespace": 11, "typowner": _OWNER_OID, "typlen": length,
                "typbyval": byval, "typtype": kind, "typcategory": category, "typispreferred": False,
                "typisdefined": True, "typdelim": delim, "typrelid": 0, "typsubscript": 0, "typelem": elem,
                "typarray": array, "typinput": 750 if is_array else 0, "typoutput": 751 if is_array else 0,
                "typreceive": recv, "typsend": send,
                "typmodin": 0, "typmodout": 0, "typanalyze": 0, "typalign": "i",
                "typstorage": "p" if byval else "x", "typnotnull": False, "typbasetype": 0, "typtypmod": -1,
                "typndims": 0, "typcollation": 100 if category == "S" else 0,
            }

        extra = [
            (pgtypes.PgType(22, "int2vector", "int2vector", -1, "A", 1006), 21),
            (pgtypes.PgType(24, "regproc", "regproc", 4, "N", 1008, True), 0),
            (pgtypes.PgType(27, "tid", "tid", 6, "U", 1010), 0),
            (pgtypes.PgType(28, "xid", "xid", 4, "U", 1011, True), 0),
            (pgtypes.PgType(29, "cid", "cid", 4, "U", 1012, True), 0),
            (pgtypes.PgType(30, "oidvector", "oidvector", -1, "A", 1013), 26),
            (pgtypes.PgType(142, "xml", "xml", -1, "U", 143), 0),
            (pgtypes.PgType(194, "pg_node_tree", "pg_node_tree", -1, "Z"), 0),
            (pgtypes.PgType(790, "money", "money", 8, "N", 791, True), 0),
            (pgtypes.PgType(1033, "aclitem", "aclitem", 12, "U", 1034), 0),
            (pgtypes.PgType(1266, "timetz", "time with time zone", 12, "D", 1270), 0),
            (pgtypes.PgType(1560, "bit", "bit", -1, "V", 1561), 0),
            (pgtypes.PgType(1562, "varbit", "bit varying", -1, "V", 1563), 0),
            (pgtypes.PgType(2205, "regclass", "regclass", 4, "N", 2210, True), 0),
            (pgtypes.PgType(2206, "regtype", "regtype", 4, "N", 2211, True), 0),
            (pgtypes.PgType(3802, "jsonb", "jsonb", -1, "U", 3807), 0),
        ]
        for kind, elem in [(t, 0) for t in pgtypes.TYPES] + extra:
            recv, send = 100_000 + kind.oid, 200_000 + kind.oid
            procs.append({"oid": recv, "proname": f"{kind.name}recv", "pronamespace": 11, "proowner": _OWNER_OID,
                          "prolang": 12, "prokind": "f", "proretset": False, "pronargs": 1,
                          "prorettype": kind.oid})
            procs.append({"oid": send, "proname": f"{kind.name}send", "pronamespace": 11, "proowner": _OWNER_OID,
                          "prolang": 12, "prokind": "f", "proretset": False, "pronargs": 1, "prorettype": 17})
            types.append(row(kind.oid, kind.name, kind.length, kind.category, elem=elem, array=kind.array_oid,
                             byval=kind.byval, recv=recv, send=send))
            names.append({"oid": kind.oid, "typname": kind.name, "sql_name": kind.sql_name})
            if kind.array_oid:
                types.append(row(kind.array_oid, f"_{kind.name}", -1, "A", elem=kind.oid, recv=2400, send=2401))
                names.append({"oid": kind.array_oid, "typname": f"_{kind.name}", "sql_name": f"{kind.sql_name}[]"})
        for oid, name in ((2249, "record"), (2278, "void"), (2276, "any"), (2277, "anyarray")):
            types.append(row(oid, name, -1 if oid != 2278 else 4, "P", kind="p"))
            names.append({"oid": oid, "typname": name, "sql_name": name})
        self._insert(PG_SCHEMA, "pg_type", types)
        self._insert(PG_SCHEMA, "pg_proc", procs)
        self._insert(PG_SCHEMA, "havn_type_names", names)


class CatalogCache:
    """One catalog per person, rebuilt when it is older than ``ttl`` seconds."""

    def __init__(self, ttl: float = 20.0, size: int = 8):
        self._ttl = ttl
        self._size = size
        self._lock = threading.Lock()
        self._building = threading.Lock()
        self._entries: dict[tuple, Catalog] = {}

    def _fresh(self, key: tuple) -> Catalog | None:
        with self._lock:
            found = self._entries.get(key)
            return found if found is not None and time.monotonic() - found.built_at < self._ttl else None

    def get(self, key: tuple, build) -> Catalog:
        found = self._fresh(key)
        if found is not None:
            return found
        # One at a time: a client that names a new database with every connection builds no more than that.
        with self._building:
            found = self._fresh(key)
            if found is not None:
                return found
            made = build()
        with self._lock:
            self._entries[key] = made
            if len(self._entries) > self._size:
                oldest = min(self._entries, key=lambda k: self._entries[k].built_at)
                if oldest != key:
                    # Left for the garbage collector: a session may still hold a cursor on it.
                    self._entries.pop(oldest, None)
        return made

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
