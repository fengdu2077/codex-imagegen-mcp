"""Tests launch the installed package with a real stdio MCP client and a fake CLI."""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image

from codex_imagegen_mcp import cli
from codex_imagegen_mcp.artifacts import Failure, save, thread_id
from codex_imagegen_mcp.jobs import Jobs


class Integration(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="测试 mcp ")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.out = self.home / "out dir"
        self.fixture = self.home / "fixture.png"
        Image.new("RGB", (3, 2), "orange").save(self.fixture)
        self.env = {
            "CODEX_HOME": str(self.home),
            "CODEX_IMAGEGEN_OUT_DIR": str(self.out),
            "CODEX_IMAGEGEN_BIN": str(Path(__file__).with_name("fake.js").resolve()),
            "OPENAI_API_KEY": "must-be-removed",
            "CODEX_API_KEY": "must-be-removed",
            "FAKE_LOGIN": "chatgpt",
            "TMP": str(self.home),
            "TEMP": str(self.home),
            "TMPDIR": str(self.home),
        }
        self.enterContext(patch.dict(os.environ, self.env))

    async def test_stdio(self):
        config = await asyncio.to_thread(
            subprocess.check_output, [sys.executable, "-P", "-m", "codex_imagegen_mcp", "--config"]
        )
        entry = json.loads(config)["mcpServers"]["codex-imagegen"]
        params = StdioServerParameters(**entry, env=self.env)
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            tools = await client.list_tools()
            self.assertEqual(
                {item.name for item in tools.tools},
                {"check_codex_status", "start_image_job", "get_image_job", "list_image_jobs"},
            )

            async def call(name, **kwargs):
                response = await client.call_tool(name, kwargs)
                self.assertFalse(response.isError, response.content)
                self.assertNotIn("private diagnostic", str(response))
                return response.structuredContent

            status = await call("check_codex_status")
            self.assertTrue(status["ok"], status)
            self.assertFalse(status["image_generation_tested"])
            for invalid in [
                {"prompt": "x", "output_path": "../x"},
                {"prompt": "x", "timeout": 9999},
                {"prompt": "x", "model": "other"},
            ]:
                self.assertTrue((await client.call_tool("start_image_job", invalid)).isError)
            self.assertTrue((await client.call_tool("get_image_job", {"job_id": "../x"})).isError)
            self.assertTrue(
                (
                    await client.call_tool(
                        "get_image_job", {"job_id": "a" * 32, "wait_seconds": 90}
                    )
                ).isError
            )
            self.assertEqual((await call("get_image_job", job_id="a" * 32))["error"], "unknown_job")
            self.assertEqual((await call("start_image_job", prompt=" "))["error"], "empty_prompt")

            async def submit(prompt):
                job = await call("start_image_job", prompt=prompt)
                self.assertEqual(job["status"], "queued")
                return await call("get_image_job", job_id=job["job_id"], wait_seconds=10)

            success = await submit('中文 "x" & | $()\n--help')
            self.assertEqual(success["status"], "succeeded", success)
            path = Path(success["output_path"])
            self.assertEqual(path, self.out / success["job_id"] / "image.png")
            self.assertEqual(path.read_bytes(), self.fixture.read_bytes())
            self.assertFalse(success["recovered_after_timeout"])
            for prompt, code in [
                ("wrong", "no_image"),
                ("bad", "invalid_image"),
                ("many", "ambiguous_image"),
                ("fail", "codex_failed"),
            ]:
                job = await submit(prompt)
                self.assertEqual(job["status"], "failed", job)
                self.assertEqual(job["error"], code)
            history = await call("list_image_jobs")
            self.assertEqual(len(history["jobs"]), 5)
            self.assertNotIn("中文", str(history))
            self.assertEqual(list(self.out.rglob("*.png")), [path])

    async def test_login_fails_closed(self):
        for mode, expected in [("none", "login_required"), ("api", "chatgpt_required")]:
            with patch.dict(os.environ, FAKE_LOGIN=mode):
                self.assertEqual((await cli.check())["error"], expected)
        with patch.dict(os.environ, CODEX_IMAGEGEN_BIN="relative.cmd"):
            self.assertEqual((await cli.check())["error"], "cli_missing")

    async def test_timeout_kills_descendants(self):
        with self.assertRaisesRegex(Failure, "timeout"):
            await cli.generate(uuid.uuid4().hex, "hang", 2)
        beat = self.home / "beat"
        before = beat.read_bytes()
        self.assertTrue(before)
        await asyncio.sleep(0.4)
        self.assertEqual(before, beat.read_bytes())
        self.assertFalse(list(self.out.rglob("*.png")))

    async def test_output_directory_restricted(self):
        with patch.dict(os.environ, CODEX_IMAGEGEN_OUT_DIR="../anywhere"):
            self.assertEqual((await cli.check())["error"], "unsafe_path")
        self.assertFalse((self.home / "generated_images").exists())

    async def test_successive_jobs_are_isolated(self):
        jobs = Jobs()
        self.addAsyncCleanup(jobs.close)
        first = jobs.start("one")
        second = jobs.start("two")
        result = await jobs.get(second["job_id"], wait_seconds=10)
        earlier = await jobs.get(first["job_id"])
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(earlier["status"], "succeeded")
        self.assertNotEqual(earlier["output_path"], result["output_path"])
        self.assertEqual(len(list(self.out.rglob("*.png"))), 2)

    async def test_timeout_recovers_only_completed_png(self):
        result = await cli.generate(uuid.uuid4().hex, "recover", 2)
        self.assertTrue(result["recovered_after_timeout"])
        self.assertEqual(Path(result["output_path"]).read_bytes(), self.fixture.read_bytes())

    async def test_shutdown_cancels_running_and_queued(self):
        jobs = Jobs()
        self.addAsyncCleanup(jobs.close)
        jobs.start("hang")
        jobs.start("never")
        jobs.start("never")
        self.assertEqual(jobs.start("never"), {"error": "queue_full"})
        beat = self.home / "beat"
        async with asyncio.timeout(6):
            while not beat.exists():
                await asyncio.sleep(0.05)
        self.assertEqual([j.status for j in jobs.jobs.values()], ["running", "queued", "queued"])
        await jobs.close()
        before = beat.read_bytes()
        await asyncio.sleep(0.4)
        self.assertEqual(before, beat.read_bytes())
        self.assertFalse(list(self.out.rglob("*.png")))

    def test_artifact_boundaries(self):
        stamp = time.time_ns()
        tid = str(uuid.uuid4())
        events = json.dumps({"type": "thread.started", "thread_id": tid}).encode() + b"\n"
        for unsafe in [b"{}", events * 2, events.replace(tid.encode(), b"../foreign")]:
            with self.assertRaisesRegex(Failure, "no_thread"):
                thread_id(unsafe)
        self.out.mkdir()
        folder = self.home / "generated_images" / tid
        folder.mkdir(parents=True)
        png = folder / "result.png"
        png.hardlink_to(self.fixture)
        job = uuid.uuid4().hex
        with self.assertRaisesRegex(Failure, "unsafe_path"):
            save(self.home, events, stamp, self.out, job)
        png.unlink()
        png.write_bytes(self.fixture.read_bytes()[:-1])
        with self.assertRaisesRegex(Failure, "invalid_image"):
            save(self.home, events, stamp, self.out, job)
        png.write_bytes(self.fixture.read_bytes())
        with self.assertRaisesRegex(Failure, "stale_image"):
            save(self.home, events, time.time_ns() + 10**9, self.out, job)
        with self.assertRaisesRegex(Failure, "unsafe_path"):
            save(self.home, events, stamp, self.out, "../x")
        path = save(self.home, events, stamp, self.out, job)
        path.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            save(self.home, events, stamp, self.out, job)
        self.assertEqual(path.read_bytes(), b"keep")
