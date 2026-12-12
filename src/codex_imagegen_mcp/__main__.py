"""CLI entry point. With no flags stdout is reserved for MCP messages."""

import argparse
import asyncio
import json
import sys

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from .cli import check
from .jobs import Jobs

NAME = "codex-imagegen"


def tool(name: str, description: str, required=(), **properties) -> types.Tool:
    return types.Tool(
        name=name,
        description=description,
        inputSchema={
            "type": "object",
            "properties": properties,
            "required": list(required),
            "additionalProperties": False,
        },
        annotations=types.ToolAnnotations(
            readOnlyHint=name in {"get_image_job", "list_image_jobs"},
            destructiveHint=False,
            openWorldHint=name == "start_image_job",
        ),
    )


TOOLS = [
    tool("check_codex_status", "检查本机 Codex CLI、ChatGPT 登录和输出目录，不生图。"),
    tool(
        "start_image_job",
        "用户明确要求生图时提交一次，使用当前账号额度。返回 job_id 后用 get_image_job 查询，请勿重复提交。",
        ("prompt",),
        prompt={"type": "string", "minLength": 1, "maxLength": 8000, "description": "图片描述"},
        timeout={
            "type": "integer",
            "minimum": 30,
            "maximum": 900,
            "default": 360,
            "description": "单次 Codex 生图超时秒数，不含排队和预检",
        },
    ),
    tool(
        "get_image_job",
        "按 job_id 查询。queued/running 时继续轮询，succeeded 时返回 output_path，failed 时说明错误并停止。",
        ("job_id",),
        job_id={"type": "string", "pattern": "^[0-9a-f]{32}$"},
        wait_seconds={"type": "integer", "minimum": 0, "maximum": 10, "default": 0},
    ),
    tool("list_image_jobs", "列出当前服务进程最近 32 个任务，不包含原始提示词。"),
]


async def serve() -> None:
    jobs = Jobs()
    server = Server(NAME, instructions="先提交一次生图任务，再按编号短轮询。请勿自动重试失败任务。")

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return TOOLS

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> dict:
        match name:
            case "check_codex_status":
                return await check()
            case "start_image_job":
                return jobs.start(**arguments)
            case "get_image_job":
                return await jobs.get(**arguments)
            case "list_image_jobs":
                return {"jobs": [job.public() for job in reversed(jobs.jobs.values())]}
            case _:
                return {"error": "unknown_tool"}

    try:
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())
    finally:
        await jobs.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Local Codex image MCP server (stdio)")
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--check", action="store_true", help="Check the CLI without generating")
    options.add_argument("--config", action="store_true", help="Print an MCP client configuration")
    args = parser.parse_args()
    if args.config:
        mode = "-I" if sys.prefix != sys.base_prefix else "-P"
        launch = {"command": sys.executable, "args": [mode, "-m", "codex_imagegen_mcp"]}
        print(json.dumps({"mcpServers": {NAME: launch}}, indent=2))
    elif args.check:
        status = asyncio.run(check())
        print(json.dumps(status))
        if not status["ok"]:
            sys.exit(1)
    else:
        asyncio.run(serve())


if __name__ == "__main__":
    main()
