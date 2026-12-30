"""In-process job manager: background backtests, cancellations, progress."""
from __future__ import annotations

import threading
import traceback
import uuid
from dataclasses import dataclass, field
from typing import Any

from ..results.manager import ResultsManager


@dataclass
class Job:
    id: str
    kind: str
    status: str = "queued"          # queued | running | done | error | cancelled
    progress: float = 0.0
    message: str | None = None
    error: str | None = None
    result_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    _cancel: threading.Event = field(default_factory=threading.Event)

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "status": self.status,
                "progress": round(self.progress, 2), "message": self.message,
                "error": self.error, "resultId": self.result_id}


class JobManager:
    def __init__(self, results: ResultsManager | None = None):
        self.jobs: dict[str, Job] = {}
        self.results = results or ResultsManager()
        self._lock = threading.Lock()

    def new_job(self, kind: str) -> Job:
        jid = uuid.uuid4().hex[:12]
        job = Job(id=jid, kind=kind)
        with self._lock:
            self.jobs[jid] = job
        return job

    def get(self, jid: str) -> Job | None:
        return self.jobs.get(jid)

    def cancel(self, jid: str) -> bool:
        job = self.jobs.get(jid)
        if job is None:
            return False
        job._cancel.set()
        if job.status == "queued":
            job.status = "cancelled"
        return True

    def list(self) -> list[dict]:
        return [j.to_dict() for j in self.jobs.values()]

    # ── backtests ────────────────────────────────────────────────────────
    def start_backtest(self, request: Any) -> Job:
        from ..backtesting.engine import BacktestEngine

        job = self.new_job("backtest")

        def run() -> None:
            job.status = "running"
            try:
                result = BacktestEngine(
                    request,
                    progress=lambda pct: setattr(job, "progress", pct),
                    cancel=lambda: job._cancel.is_set(),
                ).run()
                if result.cancelled:
                    job.status = "cancelled"
                bid = self.results.save_backtest(result)
                job.result_id = bid
                job.progress = 100.0
                job.status = "cancelled" if result.cancelled else "done"
            except Exception as exc:  # noqa: BLE001
                job.status = "error"
                job.error = f"{type(exc).__name__}: {exc}"
                job.message = traceback.format_exc()[-2000:]

        threading.Thread(target=run, name=f"backtest-{job.id}", daemon=True).start()
        return job


manager = JobManager()
