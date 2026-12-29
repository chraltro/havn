"""The company's logo: cleaned on the way in, and on what the company shows to its people."""

from __future__ import annotations

import base64
import struct
import zlib

from test_dashboard_tiles import c, ok, shop  # noqa: F401 - the fixtures

from havn.engine import logo


def png(extra: bytes = b"") -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    head = struct.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + extra + chunk(b"IDAT", zlib.compress(b"\0" + b"\xc0\x10\x10" * 2)) + chunk(b"IEND", b"")


def uri(data: bytes, kind: str = "image/png") -> str:
    return f"data:{kind};base64,{base64.b64encode(data).decode()}"


def test_an_administrator_gives_the_company_a_logo_and_takes_it_away(c, shop):  # noqa: F811
    text = b"tEXt" + b"Author\0kari"
    noisy = png(struct.pack(">I", len(text) - 4) + text + struct.pack(">I", zlib.crc32(text)))
    kept = ok(c.put("/api/simple/logo", json={"picture": uri(noisy)}))["logo"]
    file = shop["project"] / "simple" / "logo.png"
    assert file.read_bytes() == png() and b"kari" not in base64.b64decode(kept.partition(",")[2])
    reader = {"Authorization": f"Bearer {shop['tokens']['ed']}"}
    assert ok(c.get("/api/simple/logo", headers=reader))["logo"] == kept
    assert c.put("/api/simple/logo", json={"picture": None}, headers=reader).status_code == 403
    drawing = c.put("/api/simple/logo?locale=nb", json={"picture": uri(b"<svg onload='x()'/>", "image/svg+xml")})
    assert drawing.status_code == 400 and drawing.json()["detail"] == "Bruk et bilde i PNG eller JPEG."
    assert file.is_file()
    assert ok(c.put("/api/simple/logo", json={"picture": None}))["logo"] is None and not file.exists()


def test_a_file_somebody_put_there_is_looked_at_too(tmp_path):
    (tmp_path / "simple").mkdir()
    (tmp_path / "simple" / "logo.png").write_bytes(b"<script>alert(1)</script>")
    assert logo.load(tmp_path) is None and logo.load(None) is None


def test_the_logo_is_in_the_mail(monkeypatch):
    from havn.engine.report_render import logo_of, render_html

    data = {"title": "Salg", "widgets": [], "generated_at": "2026-12-28T06:00:00", "locale": "nb", "logo": uri(png())}
    assert logo_of(data)
    assert 'src="cid:logo"' in render_html(data, {"logo": "logo"}) and "cid:logo" not in render_html({**data, "logo": None}, {})
