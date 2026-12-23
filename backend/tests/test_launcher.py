"""Phase 8 TDD tests: Dynamic port launcher, /api/health, SPA static mounting & stdin EOF exit."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

from fastapi.testclient import TestClient

from vdes_sim.api.app import create_app
from vdes_sim.launcher import READY_SIGNAL_PREFIX, allocate_ephemeral_socket

REPO_ROOT = Path(__file__).resolve().parents[2]
LAUNCHER_SCRIPT = REPO_ROOT / "backend" / "launcher.py"


def _make_fake_spa_dist(root: Path) -> Path:
    dist_dir = root / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    (dist_dir / "index.html").write_text(
        "<!doctype html><html><body><div id='root'>VDES-SPA-INDEX-OK</div></body></html>",
        encoding="utf-8",
    )
    (assets_dir / "app-bundle.js").write_text("window.__VDES_OK__ = true;\n", encoding="utf-8")
    return dist_dir


def test_spa_mounting_health_and_api_404_isolation(tmp_path: Path) -> None:
    """FastAPI serves SPA index/assets and falls back client routes while preserving API 404s."""
    dist_dir = _make_fake_spa_dist(tmp_path)
    app = create_app(static_dir=dist_dir)
    client = TestClient(app)

    # Dual health endpoints
    for health_path in ("/api/health", "/api/v1/health"):
        resp = client.get(health_path)
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert "version" in body

    # Root and SPA client-side routes return index.html
    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "VDES-SPA-INDEX-OK" in root_resp.text
    assert "text/html" in root_resp.headers["content-type"]

    spa_resp = client.get("/sweep")
    assert spa_resp.status_code == 200
    assert "VDES-SPA-INDEX-OK" in spa_resp.text

    nested_spa_resp = client.get("/scenarios/custom/editor")
    assert nested_spa_resp.status_code == 200
    assert "VDES-SPA-INDEX-OK" in nested_spa_resp.text

    # Built asset is served directly
    asset_resp = client.get("/assets/app-bundle.js")
    assert asset_resp.status_code == 200
    assert "window.__VDES_OK__ = true;" in asset_resp.text

    # Missing API & WS endpoints MUST return 404 JSON, never index.html
    for missing_path in ("/api/nonexistent", "/api/v1/nonexistent", "/ws/nonexistent"):
        missing_resp = client.get(missing_path)
        assert missing_resp.status_code == 404, f"Expected 404 for {missing_path}"
        assert "VDES-SPA-INDEX-OK" not in missing_resp.text
        assert missing_resp.headers["content-type"].startswith("application/json")

    # OpenAPI docs must not be shadowed by SPA fallback
    docs_resp = client.get("/docs")
    assert docs_resp.status_code == 200
    assert "VDES-SPA-INDEX-OK" not in docs_resp.text


def test_allocate_ephemeral_socket_returns_valid_port() -> None:
    """Binding port 0 yields an OS-assigned non-zero port."""
    sock, port = allocate_ephemeral_socket("127.0.0.1", 0)
    try:
        assert isinstance(port, int)
        assert 1024 <= port <= 65535
    finally:
        sock.close()


def test_launcher_subprocess_dynamic_port_ready_and_stdin_eof_exit(tmp_path: Path) -> None:
    """Launcher binds port 0, prints VDES_BACKEND_READY JSON, serves SPA/API, and exits on stdin EOF."""
    dist_dir = _make_fake_spa_dist(tmp_path)
    data_dir = tmp_path / "data"

    env = dict(**__import__("os").environ)
    env["VDES_DATA_DIR"] = str(data_dir)
    env["PYTHONPATH"] = str(REPO_ROOT / "backend" / "src")

    proc = subprocess.Popen(
        [
            sys.executable,
            str(LAUNCHER_SCRIPT),
            "--host",
            "127.0.0.1",
            "--port",
            "0",
            "--static-dir",
            str(dist_dir),
            "--watch-stdin",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        env=env,
    )
    try:
        assert proc.stdout is not None
        assert proc.stdin is not None
        ready_port: int | None = None
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            if not line:
                break
            if line.startswith(READY_SIGNAL_PREFIX):
                payload = json.loads(line[len(READY_SIGNAL_PREFIX) :].strip())
                ready_port = int(payload["port"])
                break
        assert ready_port is not None and ready_port > 0, (
            f"Did not receive {READY_SIGNAL_PREFIX}; stderr={proc.stderr.read() if proc.stderr else ''}"
        )

        # Verify /api/health
        with urlopen(f"http://127.0.0.1:{ready_port}/api/health", timeout=5) as resp:
            assert resp.status == 200
            health = json.loads(resp.read().decode("utf-8"))
            assert health["status"] == "ok"

        # Verify SPA / and /sweep
        with urlopen(f"http://127.0.0.1:{ready_port}/sweep", timeout=5) as resp:
            assert resp.status == 200
            body = resp.read().decode("utf-8")
            assert "VDES-SPA-INDEX-OK" in body

        # Verify /api/nonexistent returns 404
        try:
            urlopen(f"http://127.0.0.1:{ready_port}/api/nonexistent", timeout=5)
            raise AssertionError("Expected HTTP 404 for /api/nonexistent")
        except HTTPError as err:
            assert err.code == 404
            err_body = err.read().decode("utf-8")
            assert "VDES-SPA-INDEX-OK" not in err_body

        # Close stdin to simulate parent crash; backend must shut down cleanly within 5s
        proc.stdin.close()
        exit_code = proc.wait(timeout=5.0)
        assert exit_code == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5.0)
