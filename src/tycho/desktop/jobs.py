"""Local job ownership. All mutations run on the bridge event loop."""

from __future__ import annotations

import asyncio
import logging
import re
import sqlite3
import time
from collections import deque
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

from tycho.shared.models import NodeSource

logger = logging.getLogger(__name__)
Row = dict[str, Any]
HISTORY = 32
MAX_WAITING = 4
GRACE_SECONDS = 60


def diagnostic_delay(command: str) -> int | None:
    if re.fullmatch(r"(?:run )?system status in (?:the )?background[.!?]*", command, re.I):
        return 0
    match = re.fullmatch(
        r"schedule system status in (\d{1,6}) (second|minute|hour)s?[.!?]*", command, re.I
    )
    if match:
        delay = int(match[1]) * {"second": 1, "minute": 60, "hour": 3600}[match[2].lower()]
        if 1 <= delay <= 86400:
            return delay
    if re.match(r"^schedule\b", command, re.I):
        raise ValueError(
            "Only system status can be scheduled. "
            "Try 'schedule system status in 5 minutes' (up to 24 hours)."
        )
    return None


@dataclass
class Job:
    kind: str
    goal: str = ""
    origin: NodeSource = NodeSource.DESKTOP_HUD
    status: str = "queued"
    due: float | None = None
    id: str = field(default_factory=lambda: uuid4().hex[:12])
    created: float = field(default_factory=time.time)
    started: float | None = None
    ended: float | None = None
    progress: str = ""
    alarm: asyncio.TimerHandle | None = None
    attempt: int = 0

    def snapshot(self) -> Row:
        return {
            "id": self.id,
            "agent": self.kind,
            "status": self.status,
            "created": self.created,
            "started": self.started,
            "ended": self.ended,
            "due": self.due,
            "goal": self.goal,
            "progress": self.progress,
            "worker": {
                "parent_id": self.id,
                "id": f"{self.id}.{self.attempt}",
                "attempt": self.attempt,
            }
            if self.attempt
            else None,
        }


class Coordinator:
    """One foreground owner. Only fixed read-only checks may resume after restart."""

    def __init__(
        self,
        path: Path | None,
        read: Callable[[], str],
        changed: Callable[[], Awaitable[None]],
        private: Callable[[], bool],
    ) -> None:
        self.path = path
        self._read = read
        self._changed = changed
        self._private = private
        self._db: sqlite3.Connection | None = None
        self.owner: Job | None = None
        self.waiting: deque[Job] = deque()
        self.history: deque[Job] = deque(maxlen=HISTORY)
        self.checks: dict[str, Job] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._slots = asyncio.Semaphore(2)
        self._pool = ThreadPoolExecutor(2, thread_name_prefix="tycho-check")

    def open(self) -> None:
        if self.path is None:
            return
        try:
            self._recover(self.path)
        except (OSError, sqlite3.Error):
            logger.exception("Job history unavailable. Scheduling is disabled.")
            if self._db:
                self._db.close()
                self._db = None

    def _recover(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        db = self._db = sqlite3.connect(path, timeout=0.025)
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs(
               id TEXT PRIMARY KEY, kind TEXT, status TEXT, created REAL,
               started REAL, ended REAL, due REAL)""")
            db.execute(
                """UPDATE jobs SET ended=?,status=CASE
                WHEN kind!='status' AND started IS NOT NULL THEN 'review_required'
                ELSE 'stopped' END WHERE ended IS NULL AND NOT
                (kind='status' AND status='scheduled' AND due IS NOT NULL)""",
                (time.time(),),
            )
        self.history.clear()
        for key, kind, status, created, started, ended, due in db.execute(
            "SELECT * FROM jobs WHERE ended IS NOT NULL ORDER BY ended DESC LIMIT ?", (HISTORY,)
        ):
            self.history.append(
                Job(
                    kind,
                    id=key,
                    status=status,
                    created=created,
                    started=started,
                    ended=ended,
                    due=due,
                )
            )
        for key, created, due in db.execute("SELECT id,created,due FROM jobs WHERE ended IS NULL"):
            self._arm(
                Job("status", "System status", id=key, created=created, status="scheduled", due=due)
            )

    def _save(self, job: Job) -> None:
        if self._db is None:
            return
        with self._db as db:
            db.execute(
                "INSERT OR REPLACE INTO jobs VALUES (?,?,?,?,?,?,?)",
                (job.id, job.kind, job.status, job.created, job.started, job.ended, job.due),
            )
            if job.ended is not None:
                db.execute(
                    """DELETE FROM jobs WHERE id IN (SELECT id FROM jobs
                    WHERE ended IS NOT NULL ORDER BY ended DESC LIMIT -1 OFFSET ?)""",
                    (HISTORY,),
                )

    def snapshots(self) -> list[Row]:
        items = [self.owner] if self.owner else []
        return [j.snapshot() for j in [*items, *self.waiting, *self.checks.values(), *self.history]]

    def submit(self, job: Job) -> bool:
        if len(self.waiting) >= MAX_WAITING:
            raise ValueError("Task queue is full.")
        if self.owner:
            self._save(job)
            self.waiting.append(job)
            return False
        self.owner = job
        return True

    def start(self, job: Job) -> None:
        if self.owner is not job or job.status != "queued":
            raise ValueError("Lost desktop ownership.")
        job.status, job.started, job.attempt = "running", time.time(), 1
        self._save(job)

    def _end(self, job: Job, status: str) -> None:
        if job.alarm:
            job.alarm.cancel()
            job.alarm = None
        job.ended, job.status = time.time(), status
        if job.kind != "status":
            job.goal = job.progress = ""
        self.history.appendleft(job)
        try:
            self._save(job)
        except sqlite3.Error:
            logger.exception("Could not record job completion")

    def finish(self, job: Job, status: str) -> Job | None:
        if self.owner is not job:
            raise ValueError("Stale desktop completion.")
        self._end(job, status)
        self.owner = self.waiting.popleft() if self.waiting else None
        return self.owner

    def cancel(self, key: str) -> bool:
        if self.owner and self.owner.id == key:
            self.owner.status = "stopping"
            return True
        for job in self.waiting:
            if job.id == key:
                self.waiting.remove(job)
                self._end(job, "stopped")
                return True
        if key in self.checks:
            self._tasks.pop(key).cancel()
            self._end(self.checks.pop(key), "stopped")
            return True
        return False

    def stop(self) -> None:
        if self.owner:
            self.cancel(self.owner.id)
        for job in [*self.waiting, *self.checks.values()]:
            if job.status != "scheduled":
                self.cancel(job.id)

    def schedule(self, delay: int) -> Job:
        if delay and self.path is not None and self._db is None:
            raise ValueError("Scheduling unavailable. Check local job storage.")
        if self._private():
            raise ValueError("Background checks are disabled in privacy mode.")
        if len(self.checks) >= MAX_WAITING or not 0 <= delay <= 86400:
            raise ValueError("Background queue full or invalid delay.")
        due = time.time() + delay if delay else None
        job = Job("status", "System status", due=due, status="scheduled" if due else "queued")
        self._save(job)
        self._arm(job)
        return job

    def _arm(self, job: Job) -> None:
        self.checks[job.id] = job
        self._tasks[job.id] = asyncio.create_task(self._run(job))

    async def _run(self, job: Job) -> None:
        try:
            while job.due and (remaining := job.due - time.time()) > 0:
                await asyncio.sleep(min(remaining, 5))
            async with self._slots:
                if job.due and time.time() < job.due:
                    self._arm(job)
                    return
                if self._private() or (job.due and time.time() - job.due > GRACE_SECONDS):
                    status = "skipped"
                else:
                    job.status, job.started = "running", time.time()
                    self._save(job)
                    for job.attempt in (1, 2):
                        await self._changed()
                        try:
                            job.progress = await asyncio.wait_for(
                                asyncio.get_running_loop().run_in_executor(self._pool, self._read),
                                5,
                            )
                            break
                        except TimeoutError:
                            if job.attempt == 2:
                                raise
                    status = "completed"
        except Exception:
            logger.exception("Local check failed")
            status = "error"
        self.checks.pop(job.id)
        self._tasks.pop(job.id)
        self._end(job, status)
        await self._changed()

    async def close(self) -> None:
        self.stop()
        if self.owner:
            self.finish(self.owner, "review_required" if self.owner.started else "stopped")
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
        self.checks.clear()
        self._pool.shutdown(wait=False, cancel_futures=True)
        if self._db:
            self._db.close()
            self._db = None
