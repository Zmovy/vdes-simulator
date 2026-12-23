"""Top-level PyInstaller entrypoint for the VDES & AIS Simulation Platform backend sidecar.

CRITICAL: `multiprocessing.freeze_support()` MUST execute before importing application code
so Windows and macOS frozen `ProcessPoolExecutor` workers never recursively spawn servers.
"""

from __future__ import annotations

import multiprocessing
import os
import sys
from pathlib import Path

# Prevent OpenBLAS / MKL / OMP thread oversubscription or deadlocks when ProcessPoolExecutor
# spawns frozen NumPy/SciPy workers from background threads on Windows/macOS.
for _blas_env in (
    "OPENBLAS_NUM_THREADS",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
):
    os.environ.setdefault(_blas_env, "1")

if __name__ == "__main__":
    multiprocessing.freeze_support()

    # In PyInstaller frozen builds on Windows, keep sys._base_executable aligned with
    # sys.executable so multiprocessing.popen_spawn_win32 never misdetects WINENV.
    if getattr(sys, "frozen", False):
        sys._base_executable = sys.executable
        multiprocessing.set_executable(sys.executable)

    # Allow running directly in dev mode (`python backend/launcher.py`) without editable install
    _src_dir = Path(__file__).resolve().parent / "src"
    if _src_dir.is_dir() and str(_src_dir) not in sys.path:
        sys.path.insert(0, str(_src_dir))

    from vdes_sim.launcher import main

    raise SystemExit(main())
