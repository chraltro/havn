"""A notebook that changed on disk is not written over unseen."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

import havn.server.app as server_app


def test_a_save_from_an_old_version_is_refused(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\n")
    path = tmp_path / "notebooks/n.dpnb"
    path.parent.mkdir()
    path.write_text(json.dumps({"title": "n", "cells": [{"id": "a", "type": "sql", "source": "SELECT 1"}]}))
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = tmp_path, False
    api = TestClient(server_app.app)
    opened = api.get("/api/notebooks/open/notebooks/n.dpnb").json()

    saved = api.post("/api/notebooks/save/notebooks/n.dpnb", json={"notebook": opened, "expected_hash": opened["file_hash"]})
    assert saved.status_code == 200 and "file_hash" not in json.loads(path.read_text())

    path.write_text(json.dumps({"title": "n", "cells": []}))
    body = {"notebook": opened, "expected_hash": saved.json()["file_hash"]}
    assert api.post("/api/notebooks/save/notebooks/n.dpnb", json=body).status_code == 409
    assert json.loads(path.read_text())["cells"] == []
