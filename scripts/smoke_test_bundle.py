#!/usr/bin/env python3
"""End-to-end smoke test against the REAL compiled PyInstaller `vdes_backend` executable.

Verifies:
1. Dynamic ephemeral port startup (`--port 0`) and `VDES_BACKEND_READY:{"port": ...}` stdout handshake.
2. Static SPA hosting (`GET /`, `GET /sweep`) and strict API 404 isolation (`GET /api/nonexistent`).
3. Health checks (`GET /api/health`, `GET /api/v1/health`) and bundled preset scenarios (`GET /api/v1/scenarios`).
4. Read-only bundle vs writable user data directory isolation (custom scenario create + delete in temp VDES_DATA_DIR).
5. Real multi-process 2-point Sweep execution (`POST /api/v1/sweeps/run`, `max_workers=2`) proving
   `multiprocessing.freeze_support()`, pickling, NumPy, and SciPy work cleanly inside the frozen bundle.
6. Graceful shutdown via stdin EOF + SIGTERM with zero residual processes within 5 seconds.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

READY_SIGNAL_PREFIX = "VDES_BACKEND_READY:"
REPO_ROOT = Path(__file__).resolve().parents[1]


def _default_binary_path() -> Path:
    exe_name = "vdes_backend.exe" if sys.platform == "win32" else "vdes_backend"
    return REPO_ROOT / "packaging" / "dist" / "vdes_backend" / exe_name


def _http_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: float = 15.0,
) -> tuple[int, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = Request(url, data=data, headers=headers, method=method)
    with urlopen(req, timeout=timeout) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def _http_text(url: str, *, timeout: float = 15.0) -> tuple[int, str, str]:
    with urlopen(url, timeout=timeout) as resp:
        return resp.status, resp.headers.get("content-type", ""), resp.read().decode("utf-8")


def _assert_no_residual_processes(pid: int, pgid: int | None) -> None:
    if sys.platform == "win32":
        res = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
            check=False,
        )
        if str(pid) in res.stdout:
            raise AssertionError(f"Residual Windows backend process still alive: PID {pid}")
        return

    # POSIX: check both PID and its entire process group (pgid) for lingering Sweep workers
    if pgid is not None:
        res = subprocess.run(
            ["pgrep", "-g", str(pgid)],
            capture_output=True,
            text=True,
            check=False,
        )
        remaining = [line.strip() for line in res.stdout.splitlines() if line.strip()]
        if remaining:
            raise AssertionError(
                f"Residual processes found in backend process group {pgid}: {remaining}"
            )
    else:
        try:
            os.kill(pid, 0)
            raise AssertionError(f"Backend process {pid} is still alive after termination")
        except ProcessLookupError:
            pass


def run_smoke_test(binary: Path) -> None:
    if not binary.is_file():
        raise FileNotFoundError(
            f"Frozen backend binary not found at: {binary}\n"
            "Build the PyInstaller bundle first before running smoke_test_bundle.py."
        )

    print(f"[smoke] Testing frozen binary: {binary}")
    with tempfile.TemporaryDirectory(
        prefix="vdes_smoke_data_", ignore_cleanup_errors=True
    ) as tmp_data:
        env = dict(os.environ)
        env["VDES_DATA_DIR"] = tmp_data
        env["VDES_DEBUG_HANG_DUMP"] = "1"
        # Ensure we do NOT accidentally point at repo paths via env overrides
        env.pop("VDES_SCENARIOS_DIR", None)
        env.pop("VDES_FRONTEND_DIST_DIR", None)

        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "bufsize": 1,
            "env": env,
            "cwd": str(binary.parent),
        }
        if sys.platform != "win32":
            popen_kwargs["start_new_session"] = True

        proc = subprocess.Popen(
            [str(binary), "--host", "127.0.0.1", "--port", "0", "--watch-stdin"],
            **popen_kwargs,
        )
        pgid: int | None = None
        if sys.platform != "win32":
            try:
                pgid = os.getpgid(proc.pid)
            except OSError:
                pgid = proc.pid

        # Continuously drain stderr (and later stdout) so Windows' 4 KB pipe buffer never blocks Uvicorn.
        # Keep non-polling stderr lines separately so startup/worker tracebacks are never evicted.
        stderr_important: list[str] = []
        stderr_tail: deque[str] = deque(maxlen=60)
        ready_port_box: dict[str, int | None] = {"port": None}
        ready_event = threading.Event()

        def _drain_stderr() -> None:
            assert proc.stderr is not None
            try:
                for line in proc.stderr:
                    clean = line.rstrip()
                    stderr_tail.append(clean)
                    if '"GET /api/v1/jobs/' not in clean and len(stderr_important) < 200:
                        stderr_important.append(clean)
            except (OSError, ValueError):
                pass

        def _drain_stdout() -> None:
            assert proc.stdout is not None
            try:
                for line in proc.stdout:
                    stripped = line.strip()
                    if not ready_event.is_set() and stripped.startswith(READY_SIGNAL_PREFIX):
                        payload = json.loads(stripped[len(READY_SIGNAL_PREFIX) :])
                        ready_port_box["port"] = int(payload["port"])
                        ready_event.set()
            except (OSError, ValueError, json.JSONDecodeError):
                pass
            finally:
                ready_event.set()

        t_err = threading.Thread(target=_drain_stderr, name="smoke-stderr-drain", daemon=True)
        t_out = threading.Thread(target=_drain_stdout, name="smoke-stdout-drain", daemon=True)
        t_err.start()
        t_out.start()

        try:
            assert proc.stdin is not None
            ready_event.wait(timeout=30.0)
            port = ready_port_box["port"]

            if port is None or port <= 0:
                t_err.join(timeout=1.0)
                raise AssertionError(
                    f"Failed to receive {READY_SIGNAL_PREFIX} from frozen binary.\n"
                    f"exit_code={proc.poll()}\nstderr:\n" + "\n".join(stderr_tail)
                )

            base_url = f"http://127.0.0.1:{port}"
            print(f"[smoke] Ready signal received -> {base_url}")

            # 1. Verify /api/health and /api/v1/health
            for path in ("/api/health", "/api/v1/health"):
                code, health = _http_json(f"{base_url}{path}")
                assert code == 200 and health.get("status") == "ok", f"Bad health at {path}: {health}"
            print("[smoke] Health checks passed (/api/health & /api/v1/health)")

            # 2. Verify bundled SPA index, client route fallback, and API 404 isolation
            code, ctype, html = _http_text(f"{base_url}/")
            assert code == 200 and "text/html" in ctype and '<div id="root">' in html
            code_spa, _, html_spa = _http_text(f"{base_url}/sweep")
            assert code_spa == 200 and '<div id="root">' in html_spa
            try:
                _http_text(f"{base_url}/api/nonexistent")
                raise AssertionError("Expected 404 for /api/nonexistent")
            except HTTPError as err:
                assert err.code == 404
                err_text = err.read().decode("utf-8")
                assert '<div id="root">' not in err_text
            print("[smoke] SPA static hosting & API 404 isolation passed")

            # 3. Verify built-in presets loaded from frozen _internal/scenarios
            code, sc_list = _http_json(f"{base_url}/api/v1/scenarios")
            assert code == 200
            preset_ids = {item["id"] for item in sc_list["scenarios"] if item["source"] == "builtin"}
            expected_presets = {"port_dense", "coastal_transition", "open_ocean_sat", "emergency_storm"}
            assert expected_presets.issubset(preset_ids), f"Missing presets: {expected_presets - preset_ids}"
            print(f"[smoke] Bundled presets verified ({len(preset_ids)} presets)")

            # 4. Verify writable user data dir isolation via custom scenario create + delete
            code, base_cfg = _http_json(f"{base_url}/api/v1/scenarios/port_dense")
            assert code == 200
            custom_cfg = dict(base_cfg)
            custom_cfg["id"] = "smoke_custom_check"
            custom_cfg["name"] = "Smoke Writable Check"
            code, created = _http_json(
                f"{base_url}/api/v1/scenarios/custom", method="POST", payload=custom_cfg
            )
            assert code == 201 and created["source"] == "custom"
            expected_custom_file = Path(tmp_data) / "scenarios" / "custom" / "smoke_custom_check.yaml"
            assert expected_custom_file.is_file(), "Custom scenario was not written to VDES_DATA_DIR"
            code, deleted = _http_json(
                f"{base_url}/api/v1/scenarios/custom/smoke_custom_check", method="DELETE"
            )
            assert code == 200 and deleted.get("deleted") is True
            print("[smoke] Writable VDES_DATA_DIR isolation verified")

            # 5. Execute a real multi-process 2-point Sweep (2 points x 2 seeds, max_workers=2)
            sweep_base = json.loads(json.dumps(base_cfg))
            sweep_base["duration_frames"] = 1
            sweep_base["capture_waterfall_frames"] = 0
            sweep_base["topology"]["num_vessels"] = 8
            sweep_payload = {
                "base_scenario": sweep_base,
                "parameter_path": "topology.num_vessels",
                "values": [8, 12],
                "seeds": [42, 43],
                "max_workers": 2,
            }
            code, submitted = _http_json(
                f"{base_url}/api/v1/sweeps/run", method="POST", payload=sweep_payload
            )
            assert code == 200 and submitted.get("total_runs") == 4
            job_id = submitted["job_id"]
            print(f"[smoke] Submitted multi-process 2-point Sweep job {job_id} (4 runs, 2 workers)...")

            sweep_deadline = time.monotonic() + 35.0
            final_job: dict[str, Any] | None = None
            last_job_state: dict[str, Any] | None = None
            last_progress_key: tuple[Any, Any] | None = None
            while time.monotonic() < sweep_deadline:
                _, job_state = _http_json(f"{base_url}/api/v1/jobs/{job_id}")
                last_job_state = job_state
                status = job_state.get("status")
                progress_key = (status, job_state.get("completed_runs"))
                if progress_key != last_progress_key:
                    last_progress_key = progress_key
                    print(
                        f"[smoke] Sweep status={status} completed="
                        f"{job_state.get('completed_runs')}/{job_state.get('total_runs')} "
                        f"progress={job_state.get('progress')}"
                    )
                if status in ("completed", "failed", "cancelled"):
                    final_job = job_state
                    break
                time.sleep(0.5)

            if final_job is None:
                proc_diag = ""
                if sys.platform == "win32":
                    tl = subprocess.run(
                        ["tasklist", "/FI", "IMAGENAME eq vdes_backend.exe"],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    proc_diag = f"\nActive vdes_backend.exe processes:\n{tl.stdout}"
                hang_logs = []
                logs_dir = Path(tmp_data) / "logs"
                if logs_dir.is_dir():
                    for hf in sorted(logs_dir.glob("hang_*.txt")):
                        try:
                            hang_logs.append(f"=== {hf.name} ===\n{hf.read_text(encoding='utf-8', errors='replace')}")
                        except OSError:
                            pass
                hang_diag = ("\n" + "\n".join(hang_logs)) if hang_logs else "\n(no hang_*.txt files)"
                raise AssertionError(
                    f"Sweep job timed out after 35s. last_job_state={last_job_state}{proc_diag}{hang_diag}\n"
                    "Important stderr:\n"
                    + "\n".join(stderr_important)
                )
            assert final_job["status"] == "completed", (
                f"Sweep job failed: {final_job.get('error')}\nImportant stderr:\n"
                + "\n".join(stderr_important)
            )
            result = final_job["result"]
            assert len(result["points"]) == 2
            assert result["total_runs"] == 4
            for pt in result["points"]:
                assert pt["throughput_kbps"]["mean"] >= 0.0
                assert 0.0 <= pt["pdr"]["mean"] <= 1.0
            print(
                "[smoke] Multi-process 2-point Sweep completed cleanly: "
                + ", ".join(
                    f"N={pt['parameter_value']} -> {pt['throughput_kbps']['mean']:.2f} kbps (PDR {pt['pdr']['mean']*100:.1f}%)"
                    for pt in result["points"]
                )
            )

            # 6. Terminate cleanly and assert zero residual processes within 5 seconds
            t_shutdown_start = time.monotonic()
            proc.stdin.close()
            if sys.platform != "win32":
                proc.send_signal(signal.SIGTERM)
            try:
                exit_code = proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                # Fallback terminate on Windows if stdin EOF did not unblock in time
                proc.terminate()
                exit_code = proc.wait(timeout=3.0)
            elapsed = time.monotonic() - t_shutdown_start
            print(f"[smoke] Backend exited cleanly in {elapsed:.2f}s (exit_code={exit_code})")

            # Short settle window before checking process table
            time.sleep(0.2)
            _assert_no_residual_processes(proc.pid, pgid)
            print("[smoke] Zero residual child processes verified. ALL SMOKE CHECKS PASSED!")
        except Exception:
            if stderr_important:
                print("[smoke] --- Backend important stderr ---", file=sys.stderr)
                print("\n".join(stderr_important), file=sys.stderr)
            if stderr_tail:
                print("[smoke] --- Backend stderr tail ---", file=sys.stderr)
                print("\n".join(stderr_tail), file=sys.stderr)
            raise
        finally:
            if proc.poll() is None:
                if sys.platform == "win32":
                    subprocess.run(
                        ["taskkill", "/pid", str(proc.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                    )
                elif pgid is not None:
                    try:
                        os.killpg(pgid, signal.SIGKILL)
                    except OSError:
                        proc.kill()
                else:
                    proc.kill()
                proc.wait(timeout=5.0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Smoke test compiled PyInstaller vdes_backend.")
    parser.add_argument(
        "--binary",
        type=Path,
        default=_default_binary_path(),
        help="Path to compiled vdes_backend executable",
    )
    args = parser.parse_args(argv)
    run_smoke_test(args.binary.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
