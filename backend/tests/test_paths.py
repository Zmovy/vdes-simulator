"""Phase 8 TDD tests: Read-only bundle resource & writable user data path resolution."""

from __future__ import annotations

import sys
from pathlib import Path

from vdes_sim.core import paths
from vdes_sim.scenarios import loader as scenario_loader


def test_dev_mode_resource_paths(monkeypatch) -> None:
    """In normal dev mode, built-in scenarios and frontend dist resolve under repo root."""
    monkeypatch.delenv("VDES_SCENARIOS_DIR", raising=False)
    monkeypatch.delenv("VDES_FRONTEND_DIST_DIR", raising=False)
    monkeypatch.delenv("VDES_DATA_DIR", raising=False)

    assert paths.is_frozen() is False
    builtin_dir = paths.get_builtin_scenarios_dir()
    assert builtin_dir.is_dir()
    assert (builtin_dir / "port_dense.yaml").is_file()

    frontend_dist = paths.get_frontend_dist_dir()
    assert frontend_dist.name == "dist"
    assert frontend_dist.parent.name == "frontend"


def test_frozen_mode_meipass_resource_paths(tmp_path: Path, monkeypatch) -> None:
    """In simulated PyInstaller frozen mode, read-only resources resolve inside sys._MEIPASS."""
    meipass = tmp_path / "_internal"
    (meipass / "scenarios").mkdir(parents=True)
    (meipass / "scenarios" / "port_dense.yaml").write_text("id: port_dense\n", encoding="utf-8")
    (meipass / "frontend" / "dist").mkdir(parents=True)
    (meipass / "frontend" / "dist" / "index.html").write_text("<html></html>", encoding="utf-8")

    monkeypatch.delenv("VDES_SCENARIOS_DIR", raising=False)
    monkeypatch.delenv("VDES_FRONTEND_DIST_DIR", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)

    assert paths.is_frozen() is True
    assert paths.get_bundle_root() == meipass
    assert paths.get_builtin_scenarios_dir() == meipass / "scenarios"
    assert paths.get_frontend_dist_dir() == meipass / "frontend" / "dist"


def test_user_data_dir_platform_defaults_and_env_override(tmp_path: Path, monkeypatch) -> None:
    """User writable data directory follows OS conventions and honors VDES_DATA_DIR override."""
    monkeypatch.delenv("VDES_DATA_DIR", raising=False)

    # macOS default
    monkeypatch.setattr(sys, "platform", "darwin")
    mac_dir = paths.get_user_data_dir()
    assert mac_dir.parts[-3:] == ("Library", "Application Support", paths.APP_DATA_DIR_NAME)

    # Windows default
    fake_appdata = tmp_path / "AppData" / "Roaming"
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(fake_appdata))
    win_dir = paths.get_user_data_dir()
    assert win_dir == fake_appdata / paths.APP_DATA_DIR_NAME

    # Explicit environment override
    override_dir = tmp_path / "override_data"
    monkeypatch.setenv("VDES_DATA_DIR", str(override_dir))
    assert paths.get_user_data_dir() == override_dir
    assert paths.get_exports_dir() == override_dir / "exports"
    assert paths.get_logs_dir() == override_dir / "logs"
    assert paths.get_custom_scenarios_writable_dir() == override_dir / "scenarios" / "custom"


def test_scenario_loader_isolates_custom_scenarios_in_writable_dir(
    tmp_path: Path, monkeypatch
) -> None:
    """When VDES_DATA_DIR is set (or frozen), custom scenarios persist outside the bundle dir."""
    data_dir = tmp_path / "user_data"
    monkeypatch.setenv("VDES_DATA_DIR", str(data_dir))
    monkeypatch.delenv("VDES_SCENARIOS_DIR", raising=False)

    custom_dir = scenario_loader.get_custom_scenarios_dir()
    assert custom_dir == data_dir / "scenarios" / "custom"

    # Built-in presets are still discovered from the read-only scenarios dir
    presets = scenario_loader.list_preset_scenarios()
    preset_ids = {p.id for p in presets}
    assert {"port_dense", "coastal_transition", "open_ocean_sat", "emergency_storm"}.issubset(
        preset_ids
    )
