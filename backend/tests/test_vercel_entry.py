"""Tests for the Vercel single-project entrypoint (``api/index.py``) and config."""

import importlib.util
import json
from pathlib import Path

from fastapi.testclient import TestClient

from main import MAX_BODY_BYTES, app as backend_app
from saved_flowcharts import flowcharts_collection
from test_saved_flowcharts import FakeCollection

ROOT = Path(__file__).resolve().parents[2]


def _load_vercel_app():
    spec = importlib.util.spec_from_file_location("vercel_api_index", ROOT / "api" / "index.py")
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module.app


def test_vercel_json_is_valid_and_rewrites_api():
    config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    assert config["outputDirectory"] == "frontend/dist"
    assert config["rewrites"][0] == {"source": "/api/(.*)", "destination": "/api/index.py"}


def test_vercel_entrypoint_serves_all_routes_under_api_prefix():
    vercel_app = _load_vercel_app()
    fake = FakeCollection()
    backend_app.dependency_overrides[flowcharts_collection] = lambda: fake
    try:
        with TestClient(vercel_app) as client:
            assert client.get("/api/health").json() == {"status": "ok"}

            chart_res = client.post("/api/flowchart", json={"code": "if x:\n    y()\n"})
            assert chart_res.status_code == 200
            assert "flowchart TD" in chart_res.json()["mermaid"]

            bad_res = client.post("/api/flowchart", json={"code": "if x >:\n    pass\n"})
            assert bad_res.status_code == 400
            assert bad_res.json()["line"] == 1

            huge_res = client.post("/api/flowchart", json={"code": "x" * (MAX_BODY_BYTES + 1024)})
            assert huge_res.status_code == 413

            created = client.post("/api/flowcharts", json={"title": "Demo", "code": "x = 1"})
            assert created.status_code == 201
            fid = created.json()["id"]

            listed = client.get("/api/flowcharts")
            assert listed.status_code == 200
            assert [item["id"] for item in listed.json()] == [fid]

            opened = client.get(f"/api/flowcharts/{fid}")
            assert opened.status_code == 200
            assert opened.json()["title"] == "Demo"

            assert client.delete(f"/api/flowcharts/{fid}").status_code == 204
            assert client.get(f"/api/flowcharts/{fid}").status_code == 404
    finally:
        backend_app.dependency_overrides.clear()
