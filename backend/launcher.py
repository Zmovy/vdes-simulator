"""Top-level PyInstaller entrypoint for the VDES & AIS Simulation Platform backend sidecar.

CRITICAL: `multiprocessing.freeze_support()` MUST execute before importing application code
so Windows and macOS frozen `ProcessPoolExecutor` workers never recursively spawn servers.
"""

from __future__ import annotations

import faulthandler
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

_HANG_DUMP_FILE = None
if os.environ.get("VDES_DEBUG_HANG_DUMP") == "1" and os.environ.get("VDES_DATA_DIR"):
    try:
        _dump_dir = Path(os.environ["VDES_DATA_DIR"]) / "logs"
        _dump_dir.mkdir(parents=True, exist_ok=True)
        _HANG_DUMP_FILE = (_dump_dir / f"hang_{os.getpid()}.txt").open("w", encoding="utf-8")
        _HANG_DUMP_FILE.write(
            f"PID={os.getpid()} frozen={getattr(sys, 'frozen', False)} "
            f"exe={sys.executable} base_exe={getattr(sys, '_base_executable', None)} "
            f"argv={sys.argv}\n"
        )
        _HANG_DUMP_FILE.flush()
        faulthandler.dump_traceback_later(20, file=_HANG_DUMP_FILE)
    except OSError:
        _HANG_DUMP_FILE = None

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
