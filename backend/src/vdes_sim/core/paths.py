"""Unified resource and writable user data path resolution for dev and PyInstaller frozen modes.

Isolates read-only bundled assets (`scenarios/`, `frontend/dist/`) from writable user data
(`scenarios/custom/`, `exports/`, `logs/`) so packaged apps run cleanly inside read-only
installation directories on macOS (`/Applications/*.app`) and Windows (`Program Files`).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DATA_DIR_NAME = "VDES-AIS-Simulator"


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller frozen executable."""
    return bool(getattr(sys, "frozen", False))


def get_bundle_root() -> Path:
    """Return the read-only resource root (PyInstaller _MEIPASS or repository root)."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    # backend/src/vdes_sim/core/paths.py -> parents[4] is repository root
    return Path(__file__).resolve().parents[4]


def get_builtin_scenarios_dir() -> Path:
    """Resolve the read-only built-in preset scenarios directory."""
    env_override = os.environ.get("VDES_SCENARIOS_DIR")
    if env_override:
        return Path(env_override)

    candidate = get_bundle_root() / "scenarios"
    if candidate.is_dir():
        return candidate

    if not is_frozen():
        cwd_candidate = Path.cwd() / "scenarios"
        if cwd_candidate.is_dir():
            return cwd_candidate
    return candidate


def get_frontend_dist_dir() -> Path:
    """Resolve the compiled frontend static assets directory (`frontend/dist`)."""
    env_override = os.environ.get("VDES_FRONTEND_DIST_DIR")
    if env_override:
        return Path(env_override)

    return get_bundle_root() / "frontend" / "dist"


def get_user_data_dir() -> Path:
    """Resolve the OS-standard writable application data directory (overridable via VDES_DATA_DIR)."""
    env_override = os.environ.get("VDES_DATA_DIR")
    if env_override:
        return Path(env_override)

    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DATA_DIR_NAME
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
        return base / APP_DATA_DIR_NAME

    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
    return base / APP_DATA_DIR_NAME


def get_custom_scenarios_writable_dir() -> Path:
    """Return the writable directory for persisted user custom scenarios."""
    return get_user_data_dir() / "scenarios" / "custom"


def get_exports_dir() -> Path:
    """Return the writable directory for exported CSV/JSON/Markdown artifacts."""
    return get_user_data_dir() / "exports"


def get_logs_dir() -> Path:
    """Return the writable directory for desktop sidecar backend logs."""
    return get_user_data_dir() / "logs"


def ensure_user_data_dirs() -> dict[str, Path]:
    """Create and return all standard writable user data subdirectories."""
    dirs = {
        "root": get_user_data_dir(),
        "custom_scenarios": get_custom_scenarios_writable_dir(),
        "exports": get_exports_dir(),
        "logs": get_logs_dir(),
    }
    for path in dirs.values():
        path.mkdir(parents=True, exist_ok=True)
    return dirs
