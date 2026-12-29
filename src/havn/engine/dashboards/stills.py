"""Pictures somebody uploads: a PNG or a JPEG, at most a megabyte, with nothing in it but the picture.

A camera writes where and when a picture was taken into the file, and a file
can carry more than it shows. :func:`cleaned` keeps the parts that are drawn and
drops the others. An SVG is refused: it can hold scripts.
"""

from __future__ import annotations

import base64
import binascii
import struct
import zlib

MOST_BYTES = 1024 * 1024
#: Longer than this on a side is no picture for a page, however small its file is.
MOST_SIDE = 8000

_PNG = b"\x89PNG\r\n\x1a\n"
_PNG_KEEP = {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND", b"gAMA", b"sRGB", b"cHRM"}
_TYPES = {"image/png": "png", "image/jpeg": "jpg"}


class PictureError(ValueError):
    """The file is not a picture that can be kept. The message is a key in the wizard's copy."""


def _png(data: bytes) -> bytes:
    out, at, seen = [_PNG], len(_PNG), []
    while at + 12 <= len(data):
        (size,), kind = struct.unpack(">I", data[at:at + 4]), data[at + 4:at + 8]
        end = at + 12 + size
        if end > len(data):
            break
        body, (crc,) = data[at + 8:end - 4], struct.unpack(">I", data[end - 4:end])
        if zlib.crc32(kind + body) != crc:
            break
        if kind == b"IHDR":
            wide, high = struct.unpack(">II", body[:8])
            if not (0 < wide <= MOST_SIDE and 0 < high <= MOST_SIDE):
                raise PictureError("picture.wrong")
        if kind in _PNG_KEEP:
            out.append(data[at:end])
        seen.append(kind)
        at = end
        if kind == b"IEND":
            break
    if not seen or seen[0] != b"IHDR" or b"IDAT" not in seen or seen[-1] != b"IEND":
        raise PictureError("picture.wrong")
    return b"".join(out)


def _jpeg(data: bytes) -> bytes:
    out, at, sized = [b"\xff\xd8"], 2, False
    while at + 4 <= len(data):
        if data[at] != 0xFF:
            break
        kind = data[at + 1]
        if kind == 0xFF:
            at += 1
            continue
        (size,) = struct.unpack(">H", data[at + 2:at + 4])
        end = at + 2 + size
        if size < 2 or end > len(data):
            break
        if 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):
            high, wide = struct.unpack(">HH", data[at + 5:at + 9])
            sized = 0 < wide <= MOST_SIDE and 0 < high <= MOST_SIDE
        if kind == 0xDA:
            last = data.rfind(b"\xff\xd9")
            if not sized or last < end:
                break
            return b"".join([*out, data[at:last + 2]])
        # What a program or a camera says of the picture, but for the kind of colours (Adobe) and the size (JFIF).
        if not (0xE1 <= kind <= 0xEF and kind != 0xEE) and kind != 0xFE:
            out.append(data[at:end])
        at = end
    raise PictureError("picture.wrong")


def cleaned(uri: str) -> str:
    """A ``data:`` address with a PNG or a JPEG, as one with only the picture in it. PictureError for any other."""
    head, comma, body = str(uri or "").partition(",")
    kind = head.removeprefix("data:").removesuffix(";base64").lower()
    if not comma or not head.startswith("data:") or not head.endswith(";base64") or kind not in _TYPES:
        raise PictureError("picture.kind")
    if len(body) > MOST_BYTES * 4 // 3 + 4:
        raise PictureError("picture.large")
    try:
        data = base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError):
        raise PictureError("picture.wrong") from None
    if data.startswith(_PNG):
        kind, data = "image/png", _png(data)
    elif data.startswith(b"\xff\xd8\xff"):
        kind, data = "image/jpeg", _jpeg(data)
    else:
        raise PictureError("picture.kind")
    return f"data:{kind};base64,{base64.b64encode(data).decode('ascii')}"
