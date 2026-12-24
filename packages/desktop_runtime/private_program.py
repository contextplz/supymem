"""Run an in-memory transformation in a disposable, offline copy on Mac."""

from __future__ import annotations

import json
import os
import select
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import psutil

from desktop_runtime import loop_checks

_LIMIT = 64 * 1024
RUNNER = """import {readFileSync} from "node:fs";
import calculate from "./program.mjs";
const file = process.argv[2];
if (file) {
  process.stdout.write(calculate(readFileSync(file, "utf8")));
} else {
  const cases = JSON.parse(readFileSync("./examples.json", "utf8"));
  process.stdout.write(JSON.stringify(cases.map(({input}) => calculate(input))));
}
"""


class ProgramError(Exception):
    """Safe for chat. Never include a stack trace, folder name or user's data."""


def available() -> bool:
    return sys.platform == "darwin" and loop_checks.preflight()


def module(code: str) -> str:
    return "export default function calculate(input) {\n" + code + "\n}\n"


def run(
    code: str, inputs: list[str], *, active: Callable[[], None] = lambda: None, seconds: float = 6
) -> list[str]:
    """Host chooses every file and argument. Expected answers stay in the parent."""
    active()
    node = loop_checks.node_binary()
    if not node or not available():
        raise ProgramError("Use the Mac desktop app to run a local script.")
    data = json.dumps([{"input": item} for item in inputs], ensure_ascii=False)
    if not inputs or len(data.encode()) > _LIMIT or len(code.encode()) > _LIMIT:
        raise ProgramError("This run exceeds the input limit. Try a smaller sample.")
    with tempfile.TemporaryDirectory(prefix="supymem-program-") as tmp:
        folder = Path(tmp).resolve()
        (folder / "program.mjs").write_text(module(code), encoding="utf-8")
        (folder / "examples.json").write_text(data, encoding="utf-8")
        (folder / "run.mjs").write_text(RUNNER, encoding="utf-8")
        env = {"HOME": str(folder), "TMPDIR": str(folder), "OPENSSL_CONF": "/dev/null"}
        args = ["--permission", "--allow-fs-read=.", "--no-addons", "--max-old-space-size=64", "run.mjs"]
        child = loop_checks._launch(folder, folder, node, args, env, subprocess.PIPE, readonly=True)
        deadline = time.monotonic() + min(seconds, 6)
        output = bytearray()
        try:
            with child.stdout as stream:
                while True:
                    active()
                    if time.monotonic() >= deadline or len(output) > _LIMIT:
                        raise ProgramError("The script reached its time or output limit.")
                    if select.select([stream], [], [], 0.2)[0]:
                        chunk = os.read(stream.fileno(), 8192)
                        if not chunk:
                            break
                        output.extend(chunk)
            try:
                child.wait(timeout=max(0.1, deadline - time.monotonic()))
            except psutil.TimeoutExpired:
                raise ProgramError("The script reached its time limit.") from None
        finally:
            loop_checks._stop(child, None)
    active()
    try:
        values = json.loads(output) if child.returncode == 0 else None
    except (ValueError, RecursionError):
        values = None
    if (
        not isinstance(values, list)
        or len(values) != len(inputs)
        or not all(isinstance(v, str) and v.strip() and len(v) <= 16000 for v in values)
    ):
        raise ProgramError("The script didn't return one readable result per input.")
    return values
