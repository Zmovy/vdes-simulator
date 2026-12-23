"""Phase 8 TDD tests: Custom scenario persistence & CRUD REST API with security guards."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from vdes_sim.api.app import create_app
from vdes_sim.scenarios import loader as scenario_loader


def _make_custom_payload(scenario_id: str = "my_harbor_case", name: str = "我的港区测试") -> dict:
    return {
        "id": scenario_id,
        "name": name,
        "description": "用户自定义测试场景",
        "mode": "coupled",
        "duration_frames": 1,
        "seed": 101,
        "topology": {
            "num_vessels": 25,
            "center_lat_deg": 30.0,
            "center_lon_deg": 122.0,
            "area_radius_nm": 12.0,
            "shore_stations": [
                {
                    "node_id": 10000,
                    "mmsi": 4120099,
                    "name": "CustomVTS",
                    "lat_deg": 30.0,
                    "lon_deg": 122.0,
                    "antenna_height_m": 50.0,
                    "coverage_radius_nm": 20.0,
                    "tx_power_w": 12.5,
                }
            ],
            "leo_satellites": [],
        },
        "ais": {"enabled": True, "enable_msg27": False},
        "asm": {"enabled": True, "enable_satellite_uplink": False},
        "vde_ter": {"enabled": True, "bandwidth_khz": 100},
        "vde_sat": {"enabled": False},
    }


def test_custom_scenario_crud_lifecycle_and_builtin_protection(
    tmp_path: Path, monkeypatch
) -> None:
    """Full POST -> GET (list/json/yaml) -> PUT -> DELETE lifecycle isolated in tmp_path,
    ensuring built-in presets remain read-only and path traversal is blocked."""
    # Point custom scenarios directory to tmp_path so git repo is untouched
    custom_dir = tmp_path / "custom"
    custom_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(scenario_loader, "get_custom_scenarios_dir", lambda root=None: custom_dir)

    client = TestClient(create_app())

    # 1. List scenarios -> all 4 built-in presets carry source="builtin"
    resp = client.get("/api/v1/scenarios")
    assert resp.status_code == 200
    body = resp.json()
    builtin_ids = {s["id"] for s in body["scenarios"] if s["source"] == "builtin"}
    assert {"port_dense", "coastal_transition", "open_ocean_sat", "emergency_storm"}.issubset(
        builtin_ids
    )

    # 2. Reject invalid / path-traversal IDs
    for bad_id in ("../escape", "foo/bar", "bad id!", ".hidden"):
        bad_resp = client.post(
            "/api/v1/scenarios/custom",
            json=_make_custom_payload(scenario_id=bad_id),
        )
        assert bad_resp.status_code == 422, f"Expected 422 for {bad_id}, got {bad_resp.status_code}"

    # 3. Reject creating custom scenario with a built-in preset ID
    conflict_builtin = client.post(
        "/api/v1/scenarios/custom",
        json=_make_custom_payload(scenario_id="port_dense"),
    )
    assert conflict_builtin.status_code in (403, 409)

    # 4. Create valid custom scenario
    create_resp = client.post(
        "/api/v1/scenarios/custom",
        json=_make_custom_payload(scenario_id="my_harbor_case", name="自定义港区 A"),
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["id"] == "my_harbor_case"
    assert created["source"] == "custom"
    assert (custom_dir / "my_harbor_case.yaml").is_file()

    # Duplicate create without overwrite fails with 409
    dup_resp = client.post(
        "/api/v1/scenarios/custom",
        json=_make_custom_payload(scenario_id="my_harbor_case", name="重复"),
    )
    assert dup_resp.status_code == 409

    # 5. List scenarios now includes custom entry with source="custom" & updated_at
    list_resp = client.get("/api/v1/scenarios")
    assert list_resp.status_code == 200
    custom_entries = [s for s in list_resp.json()["scenarios"] if s["id"] == "my_harbor_case"]
    assert len(custom_entries) == 1
    assert custom_entries[0]["source"] == "custom"
    assert custom_entries[0]["updated_at"] is not None

    # 6. Fetch detail in JSON & YAML
    get_json = client.get("/api/v1/scenarios/my_harbor_case")
    assert get_json.status_code == 200
    assert get_json.json()["name"] == "自定义港区 A"

    get_yaml = client.get("/api/v1/scenarios/my_harbor_case?format=yaml")
    assert get_yaml.status_code == 200
    assert "my_harbor_case" in get_yaml.text

    # 7. Update custom scenario via PUT
    updated_payload = _make_custom_payload(scenario_id="my_harbor_case", name="自定义港区 A-修订")
    updated_payload["topology"]["num_vessels"] = 48
    put_resp = client.put("/api/v1/scenarios/custom/my_harbor_case", json=updated_payload)
    assert put_resp.status_code == 200
    assert put_resp.json()["name"] == "自定义港区 A-修订"
    assert put_resp.json()["num_vessels"] == 48

    # Reject updating built-in preset
    put_builtin = client.put(
        "/api/v1/scenarios/custom/port_dense",
        json=_make_custom_payload(scenario_id="port_dense"),
    )
    assert put_builtin.status_code == 403

    # Reject deleting built-in preset
    del_builtin = client.delete("/api/v1/scenarios/custom/port_dense")
    assert del_builtin.status_code == 403

    # 8. Delete custom scenario
    del_resp = client.delete("/api/v1/scenarios/custom/my_harbor_case")
    assert del_resp.status_code == 200
    assert not (custom_dir / "my_harbor_case.yaml").exists()

    # Subsequent GET returns 404
    missing = client.get("/api/v1/scenarios/my_harbor_case")
    assert missing.status_code == 404
