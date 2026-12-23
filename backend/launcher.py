"""Top-level PyInstaller entrypoint for the VDES & AIS Simulation Platform backend sidecar.

CRITICAL: `multiprocessing.freeze_support()` MUST execute before importing application code
so Windows and macOS frozen `ProcessPoolExecutor` workers never recursively spawn servers.
"""

from __future__ import annotations

import multiprocessing
import sys
from pathlib import Path

if __name__ == "__main__":
    multiprocessing.freeze_support()

    # Allow running directly in dev mode (`python backend/launcher.py`) without editable install
    _src_dir = Path(__file__).resolve().parent / "src"
    if _src_dir.is_dir() and str(_src_dir) not in sys.path:
        sys.path.insert(0, str(_src_dir))

    from vdes_sim.launcher import main

    raise SystemExit(main())
