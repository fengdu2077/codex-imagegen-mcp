"""In-memory, single-worker queue scoped to one client connection."""

import asyncio
import uuid
from dataclasses import dataclass, field

from .artifacts import Failure
from .cli import generate


@dataclass
class Job:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    done: asyncio.Event = field(default_factory=asyncio.Event)
    status: str = "queued"
    result: dict = field(default_factory=dict)

    def public(self) -> dict:
        return {"job_id": self.id, "status": self.status, **self.result}


class Jobs:
    def __init__(self):
        self.jobs: dict[str, Job] = {}
        self.tasks: set[asyncio.Task] = set()
        self.lock = asyncio.Lock()

    def start(self, prompt: str, timeout: int = 360) -> dict:
        if not prompt.strip():
            return {"error": "empty_prompt"}
        if len(self.tasks) >= 3:
            return {"error": "queue_full"}
        if len(self.jobs) >= 32:
            oldest = next(key for key, job in self.jobs.items() if job.done.is_set())
            del self.jobs[oldest]
        job = Job()
        self.jobs[job.id] = job
        task = asyncio.create_task(self._work(job, prompt, timeout))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return job.public()

    async def _work(self, job: Job, prompt: str, timeout: int) -> None:
        async with self.lock:
            job.status = "running"
            try:
                job.result = await generate(job.id, prompt, timeout)
                job.status = "succeeded"
            except Failure as exc:
                job.result = {"error": str(exc)}
                job.status = "failed"
            except Exception:  # noqa: BLE001 - report a terminal status even for OS-specific errors
                # Never pass process output, paths from exceptions, or prompts to another call.
                job.result = {"error": "local_error"}
                job.status = "failed"
            finally:
                job.done.set()

    async def get(self, job_id: str, wait_seconds: int = 0) -> dict:
        job = self.jobs.get(job_id)
        if job is None:
            return {"error": "unknown_job"}
        if wait_seconds and not job.done.is_set():
            try:
                await asyncio.wait_for(job.done.wait(), timeout=wait_seconds)
            except TimeoutError:
                pass
        return job.public()

    async def close(self) -> None:
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
