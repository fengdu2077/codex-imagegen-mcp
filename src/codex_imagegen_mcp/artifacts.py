"""Copy exactly one verified PNG from this invocation's Codex artifact directory."""

import io
import json
import os
import re
import stat
import tempfile
from pathlib import Path

from PIL import Image

MAX_BYTES = 32 * 1024 * 1024
THREAD = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")


class Failure(Exception):
    """A fixed error code safe to return to the client."""


def thread_id(events: bytes) -> str:
    found = []
    for line in events.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(event, dict) and event.get("type") == "thread.started":
            found.append(event.get("thread_id"))
    if len(found) != 1 or not isinstance(found[0], str) or not THREAD.fullmatch(found[0]):
        raise Failure("no_thread")
    return found[0]


def _is_link(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _directory(path: Path) -> None:
    info = path.lstat()
    if _is_link(info) or not stat.S_ISDIR(info.st_mode):
        raise Failure("unsafe_path")


def output_root() -> Path:
    path = Path(
        os.getenv("CODEX_IMAGEGEN_OUT_DIR") or Path.home() / "Pictures" / "codex-imagegen-mcp"
    )
    if not path.is_absolute() or ".." in path.parts:
        raise Failure("unsafe_path")
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    _directory(path)
    root = path.resolve(strict=True)
    # Confirm we can write before the caller spends any generation quota.
    with tempfile.TemporaryFile(dir=root):
        pass
    return root


def _read_artifact(home: Path, thread: str, started_ns: int) -> bytes:
    base = home / "generated_images"
    folder = base / thread
    try:
        _directory(base)
        _directory(folder)
        files = [f for f in folder.iterdir() if f.suffix.lower() == ".png"]
        if not files:
            raise Failure("no_image")
        if len(files) != 1:
            raise Failure("ambiguous_image")
        source = files[0]
        info = source.lstat()
        if _is_link(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise Failure("unsafe_path")
        if info.st_mtime_ns < started_ns:
            raise Failure("stale_image")
        if not 0 < info.st_size <= MAX_BYTES:
            raise Failure("invalid_image")
        with source.open("rb") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise Failure("unsafe_path")
            data = stream.read(MAX_BYTES + 1)
    except FileNotFoundError:
        raise Failure("no_image") from None

    if len(data) != info.st_size or not data.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82"):
        raise Failure("invalid_image")
    try:
        with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
            if image.width * image.height > 24_000_000 or image.is_animated:
                raise Failure("invalid_image")
            image.verify()
        with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
            image.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise Failure("invalid_image") from None
    return data


def save(home: Path, events: bytes, started_ns: int, root: Path, job_id: str) -> Path:
    if not re.fullmatch("[0-9a-f]{32}", job_id):
        raise Failure("unsafe_path")
    data = _read_artifact(home, thread_id(events), started_ns)
    _directory(root)
    folder = root / job_id
    folder.mkdir(mode=0o700)  # Exclusive creation. No previous job may own this directory.
    _directory(folder)
    if folder.resolve(strict=True).parent != root:
        raise Failure("unsafe_path")
    result = folder / "image.png"
    with result.open("xb") as stream:
        stream.write(data)
    return result
