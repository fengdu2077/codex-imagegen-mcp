"""Bounded CLI I/O. The server owns one process tree per invocation."""

import asyncio
import os
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Result:
    code: int
    stdout: bytes
    stderr: bytes
    timed_out: bool


def _windows_job(pid: int):
    import win32api
    import win32con
    import win32job

    job = win32job.CreateJobObject(None, "")
    info_class = win32job.JobObjectExtendedLimitInformation
    info = win32job.QueryInformationJobObject(job, info_class)
    info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, info_class, info)
    process = win32api.OpenProcess(
        win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, pid
    )
    try:
        win32job.AssignProcessToJobObject(job, process)
    finally:
        process.Close()
    return job


async def _read(stream, data: bytearray, limit: int) -> None:
    while block := await stream.read(65536):
        if len(data) + len(block) > limit:
            raise OSError("CLI output limit")
        data.extend(block)


async def run(command: list[str], cwd: Path, *, timeout: float, data: bytes = b"") -> Result:
    env = os.environ.copy()
    for key in (
        "OPENAI_API_KEY",
        "CODEX_API_KEY",
        "OPENAI_BASE_URL",
        "CODEX_ACCESS_TOKEN",
        "CODEX_THREAD_ID",
        "CODEX_CI",
        "PYTHONPATH",
        "NODE_OPTIONS",
    ):
        env.pop(key, None)

    options = {}
    if os.name == "nt":
        # Gate the real spawn to avoid racing a fast launcher and orphaning its children.
        command = [sys.executable, "-I", "-S", str(Path(__file__).with_name("_gate.py")), *command]
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
        data = b"!" + data
    else:
        options["start_new_session"] = True

    pipe = asyncio.subprocess.PIPE
    process = await asyncio.create_subprocess_exec(
        *command, stdin=pipe, stdout=pipe, stderr=pipe, cwd=cwd, env=env, **options
    )
    stdout, stderr = bytearray(), bytearray()
    readers = [
        asyncio.create_task(_read(process.stdout, stdout, 8 * 1024 * 1024)),
        asyncio.create_task(_read(process.stderr, stderr, 1024 * 1024)),
    ]
    job = None
    expired = False
    try:
        if os.name == "nt":
            job = _windows_job(process.pid)
        async with asyncio.timeout(timeout):
            process.stdin.write(data)
            try:
                await process.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                process.stdin.close()
            await asyncio.gather(*readers, process.wait())
    except TimeoutError:
        expired = True
    finally:
        if job is not None:
            job.Close()
        elif os.name == "nt":
            if process.returncode is None:
                process.kill()
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        for task in readers:
            task.cancel()
        await asyncio.gather(*readers, return_exceptions=True)
        async with asyncio.timeout(5):
            await process.wait()
    return Result(process.returncode, bytes(stdout), bytes(stderr), expired)
