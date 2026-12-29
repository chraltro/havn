"""The company's own logo, for dashboards, reports and PDF. One file, ``simple/logo.png`` or ``simple/logo.jpg``."""

from __future__ import annotations

import base64
import os
import uuid
from pathlib import Path

from havn.engine.dashboards import stills

_FILES = {"image/png": "logo.png", "image/jpeg": "logo.jpg"}


def _at(project_dir: Path) -> tuple[str, Path] | None:
    for kind, name in _FILES.items():
        path = Path(project_dir) / "simple" / name
        if path.is_file():
            return kind, path
    return None


def load(project_dir: Path | None) -> str | None:
    """The logo as a ``data:`` address, or None. What lies there is read as an uploaded file is, whoever put it there."""
    found = _at(project_dir) if project_dir is not None else None
    if found is None or found[1].stat().st_size > stills.MOST_BYTES:
        return None
    kind, path = found
    try:
        return stills.cleaned(f"data:{kind};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}")
    except stills.PictureError:
        return None


def save(project_dir: Path, uri: str | None) -> str | None:
    """Keep a PNG or a JPEG with only the picture in it, or take the logo away. :class:`.stills.PictureError` for any other file."""
    clean = stills.cleaned(uri) if uri else None
    folder = Path(project_dir) / "simple"
    kept = None
    if clean:
        head, _, body = clean.partition(",")
        kept = folder / _FILES[head.removeprefix("data:").removesuffix(";base64")]
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f".{kept.name}.{uuid.uuid4().hex[:6]}.tmp"
        tmp.write_bytes(base64.b64decode(body))
        os.replace(tmp, kept)
    for name in _FILES.values():
        if folder / name != kept:
            (folder / name).unlink(missing_ok=True)
    return clean
