"""PostgreSQL types for DuckDB values: which type a column is announced as, and how a value is written.

A result column is announced with a PostgreSQL type OID, and each value is
sent in the text or the binary form of that type, whichever the client asked
for. Nested DuckDB types (lists, structs, maps) and the few with no close
PostgreSQL relative are sent as text.
"""

from __future__ import annotations

import datetime as dt
import decimal
import json
import math
import re
import struct
import uuid
from dataclasses import dataclass
from typing import Any, Callable

BOOL, BYTEA, INT8, INT2, INT4, TEXT, OID, JSON = 16, 17, 20, 21, 23, 25, 26, 114
FLOAT4, FLOAT8, UNKNOWN, VARCHAR, DATE, TIME = 700, 701, 705, 1043, 1082, 1083
TIMESTAMP, TIMESTAMPTZ, INTERVAL, NUMERIC, UUID, NAME, CHAR = 1114, 1184, 1186, 1700, 2950, 19, 18
BPCHAR = 1042


@dataclass(frozen=True)
class PgType:
    """One row of pg_type that the endpoint knows how to send."""

    oid: int
    name: str            # pg_type.typname
    sql_name: str        # as information_schema and format_type() spell it
    length: int          # pg_type.typlen: bytes, or -1 for variable
    category: str        # pg_type.typcategory
    array_oid: int = 0
    byval: bool = False


TYPES: tuple[PgType, ...] = (
    PgType(BOOL, "bool", "boolean", 1, "B", 1000, True),
    PgType(BYTEA, "bytea", "bytea", -1, "U", 1001),
    PgType(CHAR, "char", '"char"', 1, "Z", 1002, True),
    PgType(NAME, "name", "name", 64, "S", 1003),
    PgType(INT8, "int8", "bigint", 8, "N", 1016, True),
    PgType(INT2, "int2", "smallint", 2, "N", 1005, True),
    PgType(INT4, "int4", "integer", 4, "N", 1007, True),
    PgType(TEXT, "text", "text", -1, "S", 1009),
    PgType(OID, "oid", "oid", 4, "N", 1028, True),
    PgType(JSON, "json", "json", -1, "U", 199),
    PgType(FLOAT4, "float4", "real", 4, "N", 1021, True),
    PgType(FLOAT8, "float8", "double precision", 8, "N", 1022, True),
    PgType(UNKNOWN, "unknown", "unknown", -2, "X"),
    PgType(BPCHAR, "bpchar", "character", -1, "S", 1014),
    PgType(VARCHAR, "varchar", "character varying", -1, "S", 1015),
    PgType(DATE, "date", "date", 4, "D", 1182, True),
    PgType(TIME, "time", "time without time zone", 8, "D", 1183, True),
    PgType(TIMESTAMP, "timestamp", "timestamp without time zone", 8, "D", 1115, True),
    PgType(TIMESTAMPTZ, "timestamptz", "timestamp with time zone", 8, "D", 1185, True),
    PgType(INTERVAL, "interval", "interval", 16, "T", 1187),
    PgType(NUMERIC, "numeric", "numeric", -1, "N", 1231),
    PgType(UUID, "uuid", "uuid", 16, "U", 2951),
)
BY_OID: dict[int, PgType] = {t.oid: t for t in TYPES}

_DECIMAL_RE = re.compile(r"^(?:DECIMAL|NUMERIC)\((\d+),\s*(\d+)\)$")
_SIMPLE: dict[str, int] = {
    "BOOLEAN": BOOL, "BOOL": BOOL,
    "TINYINT": INT2, "SMALLINT": INT2, "UTINYINT": INT2,
    "INTEGER": INT4, "INT": INT4, "USMALLINT": INT4,
    "BIGINT": INT8, "UINTEGER": INT8,
    "HUGEINT": NUMERIC, "UBIGINT": NUMERIC, "UHUGEINT": NUMERIC,
    "FLOAT": FLOAT4, "REAL": FLOAT4, "DOUBLE": FLOAT8,
    "VARCHAR": TEXT, "TEXT": TEXT, "STRING": TEXT,
    "DATE": DATE, "TIME": TIME,
    "TIMESTAMP": TIMESTAMP, "TIMESTAMP_S": TIMESTAMP, "TIMESTAMP_MS": TIMESTAMP, "TIMESTAMP_NS": TIMESTAMP,
    "DATETIME": TIMESTAMP,
    "TIMESTAMP WITH TIME ZONE": TIMESTAMPTZ, "TIMESTAMPTZ": TIMESTAMPTZ,
    "INTERVAL": INTERVAL, "UUID": UUID, "BLOB": BYTEA, "JSON": JSON,
}


def pg_type_of(duck_type: str) -> tuple[int, int]:
    """``(type OID, type modifier)`` a DuckDB column type is announced as."""
    kind = str(duck_type).strip().upper()
    oid = _SIMPLE.get(kind)
    if oid is not None:
        return oid, -1
    m = _DECIMAL_RE.match(kind)
    if m:
        return NUMERIC, ((int(m.group(1)) << 16) | int(m.group(2))) + 4
    if kind.startswith("VARCHAR(") or kind.startswith("CHAR"):
        return TEXT, -1
    # Lists, structs, maps, unions, enums, bit strings, time with zone: text.
    return TEXT, -1


def type_length(oid: int) -> int:
    t = BY_OID.get(oid)
    return t.length if t else -1


# ---------------------------------------------------------------------------
# Values out
# ---------------------------------------------------------------------------

_PG_EPOCH_DATE = dt.date(2000, 1, 1)
_PG_EPOCH = dt.datetime(2000, 1, 1)
_PG_EPOCH_UTC = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)
_pack = struct.pack
NULL_CELL = b"\xff\xff\xff\xff"


def _cell(data: bytes) -> bytes:
    return _pack(">i", len(data)) + data


def _text(value: Any) -> str:
    """A value as PostgreSQL writes it in text form."""
    if isinstance(value, str):
        return value.replace("\x00", "") if "\x00" in value else value
    if value is True:
        return "t"
    if value is False:
        return "f"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value:
            return "NaN"
        if value in (math.inf, -math.inf):
            return "Infinity" if value > 0 else "-Infinity"
        return repr(value)
    if isinstance(value, decimal.Decimal):
        if value.is_nan():
            return "NaN"
        return format(value, "f")
    if isinstance(value, dt.datetime):
        if value.tzinfo is not None:
            return _clock_text(value.astimezone(dt.timezone.utc).replace(tzinfo=None).isoformat(sep=" ")) + "+00"
        return _clock_text(value.isoformat(sep=" "))
    if isinstance(value, dt.time):
        return _clock_text(value.isoformat())
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, dt.timedelta):
        return _interval_text(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "\\x" + bytes(value).hex()
    return _nested_text(value)


def _clock_text(text: str) -> str:
    """Fractions of a second without the zeros at the end, as PostgreSQL writes them."""
    return text.rstrip("0") if "." in text[-7:] else text


def _json_ready(value: Any) -> Any:
    if isinstance(value, decimal.Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "\\x" + bytes(value).hex()
    if isinstance(value, (set, frozenset, tuple)):
        return list(value)
    return _text(value)


def _nested_text(value: Any) -> str:
    """Lists, structs and maps as JSON text: PostgreSQL has no type a BI tool reads them as."""
    try:
        return json.dumps(value, ensure_ascii=False, default=_json_ready)
    except (TypeError, ValueError):
        return str(value)


_DAY_MICROS = 86_400_000_000


def _interval_parts(value: dt.timedelta) -> tuple[int, int]:
    """Whole days and the rest in microseconds, both with the sign of the interval."""
    total = (value.days * 86_400 + value.seconds) * 1_000_000 + value.microseconds
    sign = -1 if total < 0 else 1
    days, micros = divmod(abs(total), _DAY_MICROS)
    return sign * days, sign * micros


def _interval_text(value: dt.timedelta) -> str:
    days, micros = _interval_parts(value)
    seconds, fraction = divmod(abs(micros), 1_000_000)
    clock = f"{'-' if micros < 0 else ''}{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
    if fraction:
        clock += f".{fraction:06d}".rstrip("0")
    if not days:
        return clock
    text = f"{days} day" + ("" if abs(days) == 1 else "s")
    return text if not micros else f"{text} {clock}"


def _float4_text(value: Any) -> str:
    if isinstance(value, float) and math.isfinite(value):
        import numpy

        return str(numpy.float32(value))
    return _text(value)


def text_cell(value: Any) -> bytes:
    data = _text(value).encode("utf-8")
    return _pack(">i", len(data)) + data


def _float4_text_cell(value: Any) -> bytes:
    data = _float4_text(value).encode("utf-8")
    return _pack(">i", len(data)) + data


def _str_cell(value: Any) -> bytes:
    if type(value) is str:
        data = value.encode("utf-8")
        if b"\x00" in data:
            data = data.replace(b"\x00", b"")
        return _pack(">i", len(data)) + data
    return text_cell(value)


_WIDE = decimal.Context(prec=2000)


def numeric_binary(value: decimal.Decimal) -> bytes:
    """PostgreSQL's binary numeric: base-10000 digits with a weight, a sign and a display scale."""
    if value.is_nan():
        return _pack(">hhHh", 0, 0, 0xC000, 0)
    sign, digits, exponent = value.as_tuple()
    if not isinstance(exponent, int):
        return _pack(">hhHh", 0, 0, 0xC000, 0)
    text = "".join(map(str, digits))
    scale = max(0, -exponent)
    if exponent >= 0:
        whole, fraction = text + "0" * exponent, ""
    elif len(text) > scale:
        whole, fraction = text[:-scale], text[-scale:]
    else:
        whole, fraction = "", "0" * (scale - len(text)) + text
    whole = whole.lstrip("0")
    whole = "0" * (-len(whole) % 4) + whole
    fraction = fraction + "0" * (-len(fraction) % 4)
    groups = [int(whole[i:i + 4]) for i in range(0, len(whole), 4)]
    weight = len(groups) - 1
    groups += [int(fraction[i:i + 4]) for i in range(0, len(fraction), 4)]
    while groups and groups[0] == 0:
        groups.pop(0)
        weight -= 1
    while groups and groups[-1] == 0:
        groups.pop()
    if not groups:
        return _pack(">hhHh", 0, 0, 0, scale)
    return _pack(f">hhHh{len(groups)}h", len(groups), weight, 0x4000 if sign else 0, scale, *groups)


def numeric_from_binary(data: bytes) -> decimal.Decimal:
    count, weight, sign, scale = struct.unpack_from(">hhHh", data)
    if sign == 0xC000:
        return decimal.Decimal("NaN")
    groups = struct.unpack_from(f">{count}h", data, 8)
    digits = "".join(f"{group:04d}" for group in groups) or "0"
    # The first group stands for 10000 ** weight.
    number = decimal.Decimal(int(digits)).scaleb(4 * (weight - count + 1), _WIDE)
    if scale:
        number = number.quantize(decimal.Decimal(1).scaleb(-scale), context=_WIDE)
    return -number if sign == 0x4000 else number


def _numeric_cell(value: Any) -> bytes:
    if not isinstance(value, decimal.Decimal):
        value = decimal.Decimal(value)
    return _cell(numeric_binary(value))


def _timestamp_cell(value: dt.datetime) -> bytes:
    delta = value - (_PG_EPOCH_UTC if value.tzinfo is not None else _PG_EPOCH)
    return _pack(">iq", 8, (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds)


def _date_cell(value: dt.date) -> bytes:
    if isinstance(value, dt.datetime):
        value = value.date()
    return _pack(">ii", 4, (value - _PG_EPOCH_DATE).days)


def _time_cell(value: dt.time) -> bytes:
    return _pack(">iq", 8, ((value.hour * 60 + value.minute) * 60 + value.second) * 1_000_000 + value.microsecond)


def _interval_cell(value: dt.timedelta) -> bytes:
    days, micros = _interval_parts(value)
    return _pack(">iqii", 16, micros, days, 0)


_BINARY: dict[int, Callable[[Any], bytes]] = {
    BOOL: lambda v: b"\x00\x00\x00\x01\x01" if v else b"\x00\x00\x00\x01\x00",
    INT2: lambda v: _pack(">ih", 2, v),
    INT4: lambda v: _pack(">ii", 4, v),
    INT8: lambda v: _pack(">iq", 8, v),
    OID: lambda v: _pack(">iI", 4, v),
    FLOAT4: lambda v: _pack(">if", 4, v),
    FLOAT8: lambda v: _pack(">id", 8, v),
    NUMERIC: _numeric_cell,
    DATE: _date_cell,
    TIME: _time_cell,
    TIMESTAMP: _timestamp_cell,
    TIMESTAMPTZ: _timestamp_cell,
    INTERVAL: _interval_cell,
    UUID: lambda v: _cell(v.bytes if isinstance(v, uuid.UUID) else uuid.UUID(str(v)).bytes),
    BYTEA: lambda v: _cell(bytes(v)),
}
_STRINGS = frozenset({TEXT, VARCHAR, BPCHAR, NAME, JSON, UNKNOWN, CHAR})


def cell_encoder(oid: int, binary: bool) -> Callable[[Any], bytes]:
    """The function that writes one non-null value of type ``oid``, length prefix included."""
    if oid in _STRINGS:
        return _str_cell
    if binary:
        return _BINARY.get(oid, text_cell)
    if oid == FLOAT4:
        return _float4_text_cell
    return text_cell


def has_binary(oid: int) -> bool:
    return oid in _STRINGS or oid in _BINARY


def encode_rows(rows: list, encoders: list[Callable[[Any], bytes]]) -> bytes:
    """DataRow messages for ``rows``."""
    head = _pack(">h", len(encoders))
    out: list[bytes] = []
    for row in rows:
        parts = [head]
        for encode, value in zip(encoders, row):
            parts.append(NULL_CELL if value is None else encode(value))
        body = b"".join(parts)
        out.append(b"D" + _pack(">i", len(body) + 4) + body)
    return b"".join(out)


# ---------------------------------------------------------------------------
# Values in (bound parameters)
# ---------------------------------------------------------------------------

_TRUE = frozenset({"t", "true", "y", "yes", "on", "1"})
_FALSE = frozenset({"f", "false", "n", "no", "off", "0"})


class ParameterError(ValueError):
    """A bound parameter could not be read."""


def _timestamp_from_text(text: str) -> dt.datetime:
    text = text.strip()
    # PostgreSQL writes "+00"; fromisoformat wants "+00:00" before Python 3.11.
    m = re.search(r"([+-]\d{2})$", text)
    if m:
        text += ":00"
    return dt.datetime.fromisoformat(text.replace(" ", "T", 1))


_DATE_WITH_ZONE = re.compile(r"^\d{4}-\d{2}-\d{2} [+-]\d{2}(:?\d{2}){0,2}$")


def decode_parameter(data: bytes | None, oid: int, binary: bool) -> Any:
    """A bound parameter as the Python value DuckDB is given."""
    if data is None:
        return None
    try:
        if binary:
            return _decode_binary(data, oid)
        text = data.decode("utf-8")
        if oid in (INT2, INT4, INT8, OID):
            return int(text)
        if oid in (FLOAT4, FLOAT8):
            return float(text)
        if oid == NUMERIC:
            return decimal.Decimal(text)
        if oid == BOOL:
            low = text.strip().lower()
            if low in _TRUE:
                return True
            if low in _FALSE:
                return False
            raise ParameterError(f"invalid input syntax for type boolean: {text!r}")
        if oid == DATE:
            return dt.date.fromisoformat(text.strip())
        if oid in (TIMESTAMP, TIMESTAMPTZ):
            return _timestamp_from_text(text)
        if oid == UUID:
            return uuid.UUID(text.strip())
        if oid == BYTEA and text.startswith("\\x"):
            return bytes.fromhex(text[2:])
        if not oid and _DATE_WITH_ZONE.match(text):
            # How pgjdbc sends a date: untyped, with the zone it was made in. PostgreSQL reads past the zone.
            return text[:10]
        return text
    except ParameterError:
        raise
    except (ValueError, struct.error, decimal.InvalidOperation, UnicodeDecodeError) as e:
        name = BY_OID[oid].name if oid in BY_OID else f"type {oid}"
        raise ParameterError(f"invalid parameter value for {name}: {e}") from e


def _decode_binary(data: bytes, oid: int) -> Any:
    if oid in _STRINGS or oid == 0:
        return data.decode("utf-8")
    if oid == INT2:
        return struct.unpack(">h", data)[0]
    if oid == INT4:
        return struct.unpack(">i", data)[0]
    if oid == INT8:
        return struct.unpack(">q", data)[0]
    if oid == OID:
        return struct.unpack(">I", data)[0]
    if oid == FLOAT4:
        return struct.unpack(">f", data)[0]
    if oid == FLOAT8:
        return struct.unpack(">d", data)[0]
    if oid == BOOL:
        return data != b"\x00"
    if oid == NUMERIC:
        return numeric_from_binary(data)
    if oid == DATE:
        return _PG_EPOCH_DATE + dt.timedelta(days=struct.unpack(">i", data)[0])
    if oid == TIMESTAMP:
        return _PG_EPOCH + dt.timedelta(microseconds=struct.unpack(">q", data)[0])
    if oid == TIMESTAMPTZ:
        return _PG_EPOCH_UTC + dt.timedelta(microseconds=struct.unpack(">q", data)[0])
    if oid == UUID:
        return uuid.UUID(bytes=data)
    if oid == BYTEA:
        return data
    raise ParameterError(f"binary parameters of type {oid} are not supported")
