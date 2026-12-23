"""Packaged backend launcher supporting dynamic port binding, readiness signaling, and stdin watch.

Used as the runtime core behind `backend/launcher.py` (PyInstaller entrypoint) so Electron
can spawn the sidecar on an OS-assigned free port, receive `VDES_BACKEND_READY:{"port": ...}`
on stdout, and guarantee orphan-free termination on parent crash.
"""

from __future__ import annotations

import argparse
import copy
import json
import logging
import multiprocessing
import os
import signal
import socket
import sys
import threading
from pathlib import Path
from typing import Any

import uvicorn
from uvicorn.config import LOGGING_CONFIG as UVICORN_LOGGING_CONFIG

from vdes_sim.api.app import create_app
from vdes_sim.core.paths import (
    ensure_user_data_dirs,
    get_frontend_dist_dir,
    get_logs_dir,
    is_frozen,
)

READY_SIGNAL_PREFIX = "VDES_BACKEND_READY:"


def allocate_ephemeral_socket(host: str = "127.0.0.1", port: int = 0) -> tuple[socket.socket, int]:
    """Bind a listening TCP socket on (host, port); when port=0 the OS picks a free port."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    sock.listen(128)
    sock.set_inheritable(False)
    bound_port = int(sock.getsockname()[1])
    return sock, bound_port


def _build_stderr_log_config(log_file: Path | None = None) -> dict[str, Any]:
    """Keep stdout exclusively clean for structured readiness signals by routing logs to stderr."""
    cfg = copy.deepcopy(UVICORN_LOGGING_CONFIG)
    if "handlers" in cfg and "access" in cfg["handlers"]:
        cfg["handlers"]["access"]["stream"] = "ext://sys.stderr"
    if "handlers" in cfg and "default" in cfg["handlers"]:
        cfg["handlers"]["default"]["stream"] = "ext://sys.stderr"
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        cfg["handlers"]["file"] = {
            "class": "logging.FileHandler",
            "filename": str(log_file),
            "encoding": "utf-8",
            "formatter": "default",
        }
        for logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
            if logger_name in cfg.get("loggers", {}):
                handlers = list(cfg["loggers"][logger_name].get("handlers", []))
                if "file" not in handlers:
                    handlers.append("file")
                cfg["loggers"][logger_name]["handlers"] = handlers
    return cfg


class _ReadySignalingServer(uvicorn.Server):
    """Uvicorn server subclass that emits VDES_BACKEND_READY immediately after socket startup."""

    def __init__(self, config: uvicorn.Config, bound_port: int) -> None:
        super().__init__(config)
        self._bound_port = bound_port

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        payload = json.dumps({"port": self._bound_port}, separators=(",", ":"))
        sys.stdout.write(f"{READY_SIGNAL_PREFIX}{payload}\n")
        sys.stdout.flush()


def _watch_stdin_windows(server: uvicorn.Server, stop_event: threading.Event) -> None:
    """Non-blocking Windows stdin pipe watcher using PeekNamedPipe.

    CRITICAL: Holding a pending synchronous ReadFile() on an anonymous stdin pipe on Windows
    acquires the kernel file-object lock and deadlocks child processes spawned via
    ProcessPoolExecutor inside Py_Initialize() -> GetFileType(stdin). PeekNamedPipe checks
    for broken pipe (EOF/parent crash) without ever holding a pending ReadFile IRP.
    """
    import ctypes
    from ctypes import wintypes
    import msvcrt

    stdin_stream = sys.stdin
    if stdin_stream is None:
        return
    try:
        fd = stdin_stream.fileno()
    except (OSError, ValueError, AttributeError):
        return

    try:
        os.set_inheritable(fd, False)
    except OSError:
        pass

    try:
        handle = msvcrt.get_osfhandle(fd)
    except OSError:
        return

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    get_file_type = kernel32.GetFileType
    get_file_type.argtypes = [wintypes.HANDLE]
    get_file_type.restype = wintypes.DWORD
    file_type_pipe = 3
    if get_file_type(wintypes.HANDLE(handle)) != file_type_pipe:
        return

    peek_named_pipe = kernel32.PeekNamedPipe
    peek_named_pipe.argtypes = [
        wintypes.HANDLE,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    peek_named_pipe.restype = wintypes.BOOL

    bytes_avail = wintypes.DWORD(0)
    try:
        while not stop_event.is_set():
            ok = peek_named_pipe(
                wintypes.HANDLE(handle),
                None,
                0,
                None,
                ctypes.byref(bytes_avail),
                None,
            )
            if not ok:
                # ERROR_BROKEN_PIPE (109) / ERROR_INVALID_HANDLE -> parent closed stdin or died
                break
            if bytes_avail.value > 0:
                try:
                    os.read(fd, bytes_avail.value)
                except OSError:
                    break
            stop_event.wait(0.2)
    except OSError:
        pass
    finally:
        if not stop_event.is_set():
            server.should_exit = True


def _start_stdin_watcher(server: uvicorn.Server, stop_event: threading.Event) -> threading.Thread:
    """Watch sys.stdin for EOF/closure and trigger graceful server exit to prevent orphans."""
    stdin_stream = sys.stdin
    if stdin_stream is not None:
        try:
            os.set_inheritable(stdin_stream.fileno(), False)
        except (OSError, ValueError, AttributeError):
            pass

    def _watch() -> None:
        if sys.platform == "win32":
            _watch_stdin_windows(server, stop_event)
            return

        if stdin_stream is None:
            return
        try:
            reader = getattr(stdin_stream, "buffer", stdin_stream)
            while not stop_event.is_set():
                chunk = reader.read(1)
                if not chunk:
                    break
        except (OSError, ValueError):
            pass
        finally:
            if not stop_event.is_set():
                server.should_exit = True

    thread = threading.Thread(target=_watch, name="vdes-stdin-watcher", daemon=True)
    thread.start()
    return thread


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vdes_backend",
        description="VDES & AIS Simulation Platform packaged FastAPI sidecar launcher.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Bind port (default: 0 for OS-assigned ephemeral free port)",
    )
    parser.add_argument(
        "--static-dir",
        type=Path,
        default=None,
        help="Optional path to compiled frontend/dist directory",
    )
    parser.add_argument(
        "--no-frontend",
        action="store_true",
        help="Disable static SPA frontend hosting",
    )
    parser.add_argument(
        "--watch-stdin",
        action="store_true",
        help="Gracefully exit when stdin reaches EOF (parent process died/closed pipe)",
    )
    parser.add_argument(
        "--log-level",
        default="info",
        choices=("critical", "error", "warning", "info", "debug"),
        help="Uvicorn log level (default: info)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point for running the packaged FastAPI backend sidecar."""
    multiprocessing.freeze_support()
    args = build_arg_parser().parse_args(argv)

    log_file: Path | None = None
    if is_frozen() or os.environ.get("VDES_DATA_DIR"):
        ensure_user_data_dirs()
        log_file = get_logs_dir() / "backend.log"

    if args.no_frontend:
        static_dir: Path | None = None
        serve_spa: bool | None = False
    elif args.static_dir is not None:
        static_dir = args.static_dir
        serve_spa = True
    else:
        default_dist = get_frontend_dist_dir()
        static_dir = default_dist if (default_dist / "index.html").is_file() else None
        serve_spa = static_dir is not None

    app = create_app(static_dir=static_dir, serve_spa=serve_spa)
    sock, bound_port = allocate_ephemeral_socket(args.host, args.port)

    config = uvicorn.Config(
        app=app,
        host=args.host,
        port=bound_port,
        log_level=args.log_level,
        log_config=_build_stderr_log_config(log_file=log_file),
        lifespan="on",
    )
    server = _ReadySignalingServer(config=config, bound_port=bound_port)

    stop_event = threading.Event()
    if args.watch_stdin:
        _start_stdin_watcher(server, stop_event)

    def _handle_signal(_signum: int, _frame: Any) -> None:
        server.should_exit = True

    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _handle_signal)
            except (OSError, ValueError):
                pass

    try:
        server.run(sockets=[sock])
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        try:
            sock.close()
        except OSError:
            pass
        logging.shutdown()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
