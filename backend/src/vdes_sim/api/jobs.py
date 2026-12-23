"""Thread-safe background job manager with cooperative cancellation and event broadcasting."""

from __future__ import annotations

import logging
import queue
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from vdes_sim.coupling.simulator import SimulationResult, VdesSimulator
from vdes_sim.scenarios.schema import ScenarioConfig, SweepRequest
from vdes_sim.sweep.runner import SweepResult, SweepRunner

_logger = logging.getLogger("uvicorn.error")


class JobStatus(str, Enum):
    """Lifecycle states of an asynchronous simulation or sweep job."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class JobKind(str, Enum):
    """Supported job execution kinds."""

    SIMULATION = "simulation"
    SWEEP = "sweep"


@dataclass
class JobRecord:
    """In-memory state, telemetry history, and final result of a submitted job."""

    job_id: str
    kind: JobKind
    status: JobStatus = JobStatus.QUEUED
    progress: float = 0.0
    total_runs: int = 1
    completed_runs: int = 0
    created_at: float = field(default_factory=time.time)
    completed_at: float | None = None
    error: str | None = None
    result: SimulationResult | SweepResult | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)
    events: list[dict[str, Any]] = field(default_factory=list)
    subscribers: list[queue.Queue[dict[str, Any]]] = field(default_factory=list)

    def to_response_dict(self) -> dict[str, Any]:
        """Serialize job status and result payload for REST GET /api/v1/jobs/{job_id}."""
        return {
            "job_id": self.job_id,
            "kind": self.kind.value,
            "status": self.status.value,
            "progress": round(self.progress, 4),
            "total_runs": self.total_runs,
            "completed_runs": self.completed_runs,
            "created_at": self.created_at,
            "completed_at": self.completed_at,
            "error": self.error,
            "result": self.result.model_dump(mode="json") if self.result is not None else None,
        }


class JobManager:
    """Manages asynchronous single-simulation and multi-process sweep jobs."""

    def __init__(self, max_concurrent_jobs: int = 4) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_concurrent_jobs)
        self._lock = threading.Lock()
        self._jobs: dict[str, JobRecord] = {}

    def _emit_event(self, job: JobRecord, event: dict[str, Any]) -> None:
        with self._lock:
            job.events.append(event)
            for q in list(job.subscribers):
                q.put(event)

    def submit_simulation(self, config: ScenarioConfig) -> JobRecord:
        """Queue a single VdesSimulator execution in the background."""
        job_id = uuid.uuid4().hex[:12]
        job = JobRecord(job_id=job_id, kind=JobKind.SIMULATION, total_runs=1)
        with self._lock:
            self._jobs[job_id] = job
        self._executor.submit(self._run_simulation, job, config)
        return job

    def submit_sweep(self, request: SweepRequest) -> JobRecord:
        """Queue a multi-process Monte Carlo sweep job in the background."""
        job_id = uuid.uuid4().hex[:12]
        total_runs = len(request.values) * len(request.seeds)
        job = JobRecord(job_id=job_id, kind=JobKind.SWEEP, total_runs=total_runs)
        with self._lock:
            self._jobs[job_id] = job
        self._executor.submit(self._run_sweep, job, request)
        return job

    def _run_simulation(self, job: JobRecord, config: ScenarioConfig) -> None:
        if job.cancel_event.is_set():
            self._finalize_cancelled(job)
            return
        job.status = JobStatus.RUNNING
        self._emit_event(
            job, {"type": "progress", "job_id": job.job_id, "progress": 0.0, "status": "running"}
        )

        def _on_progress(frac: float) -> None:
            job.progress = frac
            self._emit_event(
                job,
                {
                    "type": "progress",
                    "job_id": job.job_id,
                    "progress": round(frac, 4),
                    "completed_runs": 1 if frac >= 1.0 else 0,
                    "total_runs": 1,
                },
            )

        try:
            sim_result = VdesSimulator(config).run(
                progress_callback=_on_progress, cancel_event=job.cancel_event
            )
            if job.cancel_event.is_set():
                self._finalize_cancelled(job)
                return
            job.result = sim_result
            job.progress = 1.0
            job.completed_runs = 1
            job.status = JobStatus.COMPLETED
            job.completed_at = time.time()
            self._emit_event(
                job,
                {
                    "type": "completed",
                    "job_id": job.job_id,
                    "progress": 1.0,
                    "overall": sim_result.overall.model_dump(mode="json"),
                },
            )
        except Exception as exc:  # pragma: no cover - defensive runtime error path
            _logger.exception("Job %s (%s) failed", job.job_id, job.kind.value)
            job.status = JobStatus.FAILED
            job.error = str(exc)
            job.completed_at = time.time()
            self._emit_event(
                job,
                {"type": "error", "job_id": job.job_id, "error": str(exc)},
            )

    def _run_sweep(self, job: JobRecord, request: SweepRequest) -> None:
        if job.cancel_event.is_set():
            self._finalize_cancelled(job)
            return
        job.status = JobStatus.RUNNING
        self._emit_event(
            job,
            {
                "type": "progress",
                "job_id": job.job_id,
                "progress": 0.0,
                "completed_runs": 0,
                "total_runs": job.total_runs,
            },
        )

        def _on_sweep_event(ev: dict[str, Any]) -> None:
            if ev.get("type") == "progress":
                job.progress = float(ev.get("progress", job.progress))
                job.completed_runs = int(ev.get("completed_runs", job.completed_runs))
            self._emit_event(job, {"job_id": job.job_id, **ev})

        try:
            sweep_res = SweepRunner().run(
                request,
                progress_callback=_on_sweep_event,
                cancel_event=job.cancel_event,
            )
            if job.cancel_event.is_set():
                self._finalize_cancelled(job)
                return
            job.result = sweep_res
            job.progress = 1.0
            job.completed_runs = job.total_runs
            job.status = JobStatus.COMPLETED
            job.completed_at = time.time()
            self._emit_event(
                job,
                {
                    "type": "completed",
                    "job_id": job.job_id,
                    "progress": 1.0,
                    "sla_knee": sweep_res.sla_knee.model_dump(mode="json"),
                },
            )
        except Exception as exc:  # pragma: no cover - defensive runtime error path
            _logger.exception("Job %s (%s) failed", job.job_id, job.kind.value)
            job.status = JobStatus.FAILED
            job.error = str(exc)
            job.completed_at = time.time()
            self._emit_event(
                job,
                {"type": "error", "job_id": job.job_id, "error": str(exc)},
            )

    def _finalize_cancelled(self, job: JobRecord) -> None:
        job.status = JobStatus.CANCELLED
        job.completed_at = time.time()
        self._emit_event(job, {"type": "cancelled", "job_id": job.job_id})

    def get_job(self, job_id: str) -> JobRecord | None:
        with self._lock:
            return self._jobs.get(job_id)

    def cancel_job(self, job_id: str) -> JobRecord | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            job.cancel_event.set()
            if job.status in (JobStatus.QUEUED, JobStatus.RUNNING):
                job.status = JobStatus.CANCELLED
                job.completed_at = time.time()
                ev = {"type": "cancelled", "job_id": job.job_id}
                job.events.append(ev)
                for q in list(job.subscribers):
                    q.put(ev)
            return job

    def subscribe(self, job_id: str) -> tuple[list[dict[str, Any]], queue.Queue[dict[str, Any]]] | None:
        """Attach a subscriber queue and return (backlog_events, live_queue)."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            q: queue.Queue[dict[str, Any]] = queue.Queue()
            backlog = list(job.events)
            job.subscribers.append(q)
            return backlog, q

    def unsubscribe(self, job_id: str, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None and q in job.subscribers:
                job.subscribers.remove(q)

    def shutdown(self) -> None:
        """Cancel all active jobs and shut down the background worker pool cleanly."""
        with self._lock:
            for job in self._jobs.values():
                if job.status in (JobStatus.QUEUED, JobStatus.RUNNING):
                    job.cancel_event.set()
        self._executor.shutdown(wait=False, cancel_futures=True)
