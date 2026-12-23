"""Phase 0 backend smoke tests (package metadata and FastAPI health endpoint)."""

from fastapi.testclient import TestClient

from vdes_sim import NORMATIVE_STANDARDS, __version__
from vdes_sim.api.app import app


def test_health_endpoint_smoke() -> None:
    """Verify the FastAPI health endpoint returns normative standard metadata."""
    client = TestClient(app)
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["version"] == __version__
    assert payload["standards"] == list(NORMATIVE_STANDARDS)
