"""Phase 6 TDD Suite 4: FastAPI REST Endpoints, WebSocket Progress Stream & Exports."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from vdes_sim.api.app import create_app


def _wait_for_job(client: TestClient, job_id: str, timeout_s: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        resp = client.get(f"/api/v1/jobs/{job_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in ("completed", "failed", "cancelled"):
            return body
        time.sleep(0.05)
    raise TimeoutError(f"Job {job_id} did not finish within {timeout_s}s")


class TestFastApiRestWsAndExports:
    """Verify all REST endpoints, WebSocket streaming, cancellation & CSV/JSON/Markdown exports."""

    def test_fastapi_rest_ws_and_exports(self) -> None:
        app = create_app()
        client = TestClient(app)

        # 1) GET /api/v1/health
        h = client.get("/api/v1/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"

        # 2) GET /api/v1/scenarios
        sc_list = client.get("/api/v1/scenarios")
        assert sc_list.status_code == 200
        sc_body = sc_list.json()
        assert len(sc_body["scenarios"]) >= 4
        assert "plugins" in sc_body
        assert "scheduler" in sc_body["plugins"]

        # 3) GET /api/v1/scenarios/{id}
        sc_one = client.get("/api/v1/scenarios/port_dense")
        assert sc_one.status_code == 200
        port_cfg = sc_one.json()
        assert port_cfg["id"] == "port_dense"

        sc_404 = client.get("/api/v1/scenarios/nonexistent_id")
        assert sc_404.status_code == 404

        # 4) POST /api/v1/scenarios/validate
        val_ok = client.post("/api/v1/scenarios/validate", json={"config": port_cfg})
        assert val_ok.status_code == 200
        assert val_ok.json()["valid"] is True

        val_bad = client.post(
            "/api/v1/scenarios/validate",
            json={"raw": "id: bad\nname: Bad\ntopology:\n  num_vessels: -1\n"},
        )
        assert val_bad.status_code == 200
        assert val_bad.json()["valid"] is False
        assert len(val_bad.json()["errors"]) >= 1

        # 5) POST /api/v1/analytics/bounds
        bounds = client.post("/api/v1/analytics/bounds", json=port_cfg)
        assert bounds.status_code == 200
        b_json = bounds.json()
        assert b_json["ais"]["ideal_throughput_kbps"] == 12.6
        assert b_json["vde_ter"]["dc_slots_per_min"] == 1750
        assert b_json["vde_sat"]["dc_slots_per_min"] == 1260

        # 6) POST /api/v1/simulations/run + WebSocket + GET /jobs/{id} + exports
        mini_cfg = dict(port_cfg)
        mini_cfg["duration_frames"] = 1
        mini_cfg["topology"] = dict(port_cfg["topology"])
        mini_cfg["topology"]["num_vessels"] = 10

        run_resp = client.post("/api/v1/simulations/run", json=mini_cfg)
        assert run_resp.status_code == 200
        sim_job_id = run_resp.json()["job_id"]
        assert sim_job_id

        # Connect WebSocket and receive messages until terminal event
        ws_messages: list[dict] = []
        with client.websocket_connect(f"/api/v1/ws/jobs/{sim_job_id}") as ws:
            while True:
                msg = ws.receive_json()
                ws_messages.append(msg)
                if msg["type"] in ("completed", "error", "cancelled"):
                    break

        assert any(m["type"] == "completed" for m in ws_messages)

        job_done = _wait_for_job(client, sim_job_id)
        assert job_done["status"] == "completed"
        assert job_done["result"]["scenario_id"] == "port_dense"
        assert "waterfall" in job_done["result"]

        # Exports for single simulation: JSON, CSV, Markdown
        exp_json = client.get(f"/api/v1/jobs/{sim_job_id}/export?format=json")
        assert exp_json.status_code == 200
        assert "application/json" in exp_json.headers["content-type"]
        assert exp_json.json()["job_id"] == sim_job_id

        exp_csv = client.get(f"/api/v1/jobs/{sim_job_id}/export?format=csv")
        assert exp_csv.status_code == 200
        assert "text/csv" in exp_csv.headers["content-type"]
        assert "subsystem" in exp_csv.text

        exp_md = client.get(f"/api/v1/jobs/{sim_job_id}/export?format=markdown")
        assert exp_md.status_code == 200
        assert "text/markdown" in exp_md.headers["content-type"]
        assert "ITU-R M.2092-2" in exp_md.text

        # 7) POST /api/v1/sweeps/run + export CSV/Markdown
        sweep_req = {
            "base_scenario": mini_cfg,
            "parameter_path": "topology.num_vessels",
            "values": [5, 10],
            "seeds": [1, 2],
            "max_workers": 2,
        }
        sw_resp = client.post("/api/v1/sweeps/run", json=sweep_req)
        assert sw_resp.status_code == 200
        sw_body = sw_resp.json()
        assert sw_body["total_runs"] == 4
        sw_job_id = sw_body["job_id"]

        sw_done = _wait_for_job(client, sw_job_id)
        assert sw_done["status"] == "completed"
        assert len(sw_done["result"]["points"]) == 2

        sw_csv = client.get(f"/api/v1/jobs/{sw_job_id}/export?format=csv")
        assert sw_csv.status_code == 200
        assert "parameter_value" in sw_csv.text

        sw_md = client.get(f"/api/v1/jobs/{sw_job_id}/export?format=markdown")
        assert sw_md.status_code == 200
        assert "SLA" in sw_md.text

        # 8) DELETE /api/v1/jobs/{job_id} cancellation + 404/YAML/WS edge cases
        cancel_resp = client.delete(f"/api/v1/jobs/{sim_job_id}")
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["job_id"] == sim_job_id

        # YAML format scenario download & raw JSON validate
        yaml_resp = client.get("/api/v1/scenarios/port_dense?format=yaml")
        assert yaml_resp.status_code == 200
        assert "port_dense" in yaml_resp.text

        direct_val = client.post("/api/v1/scenarios/validate", json=port_cfg)
        assert direct_val.status_code == 200
        assert direct_val.json()["valid"] is True

        # Non-existent job 404s and WS error close
        assert client.get("/api/v1/jobs/does_not_exist").status_code == 404
        assert client.delete("/api/v1/jobs/does_not_exist").status_code == 404
        assert client.get("/api/v1/jobs/does_not_exist/export?format=json").status_code == 404

        with client.websocket_connect("/api/v1/ws/jobs/does_not_exist") as ws_err:
            err_msg = ws_err.receive_json()
            assert err_msg["type"] == "error"
