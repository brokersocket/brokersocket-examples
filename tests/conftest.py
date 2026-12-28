"""Fixtures that run the examples, as they are, against the local mock."""

from __future__ import annotations

import os
import pathlib
import queue
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import IO

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))

from mock_brokersocket import ACCOUNT, KEY, MockBrokersocket
from mock_partners import PARTNER_KEY

ROOT = pathlib.Path(__file__).parent.parent


@pytest.fixture(scope="session")
def server() -> Iterator[MockBrokersocket]:
    mock = MockBrokersocket()
    yield mock
    mock.stop()


@pytest.fixture
def mock(server: MockBrokersocket) -> Iterator[MockBrokersocket]:
    server.reset()
    yield server
    assert server.problems == [], "the mock saw calls or answers that don't match the API"


@dataclass
class Run:
    code: int
    stdout: str
    stderr: str

    @property
    def output(self) -> str:
        return self.stdout + self.stderr


def environment(mock: MockBrokersocket, **extra: str) -> dict[str, str]:
    """The machine's environment without any Brokersocket settings, pointed at the mock."""
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("BROKERSOCKET_") and name != "VIRTUAL_ENV"
    }
    env.update(
        BROKERSOCKET_API_KEY=KEY,
        BROKERSOCKET_ACCOUNT=ACCOUNT,
        BROKERSOCKET_BASE_URL=mock.base_url,
        BROKERSOCKET_PARTNER_BASE_URL=mock.partners_url,
        BROKERSOCKET_PARTNER_KEY=PARTNER_KEY,
        NODE_NO_WARNINGS="1",
    )
    env.update(extra)
    assert env["BROKERSOCKET_BASE_URL"].startswith("http://127.0.0.1:"), (
        "tests never call the real API"
    )
    assert env["BROKERSOCKET_PARTNER_BASE_URL"].startswith("http://127.0.0.1:"), (
        "tests never call the real API"
    )
    return env


def command(example: str, *args: str) -> list[str]:
    """How to run an example: Python ones with their own locked project, Node ones with node."""
    path = ROOT / example
    if path.suffix == ".py" and (path.parent / "pyproject.toml").exists():
        project = path.parent
        return [
            "uv",
            "run",
            "--frozen",
            "--quiet",
            "--project",
            str(project),
            "python",
            str(path),
            *args,
        ]
    if path.suffix == ".py":  # the standard library only
        return [sys.executable, str(path), *args]
    return ["node", str(path), *args]


@pytest.fixture
def run(mock: MockBrokersocket, tmp_path: pathlib.Path) -> Callable[..., Run]:
    """Run an example to the end in a fresh directory (where it keeps its journal)."""

    def run_example(example: str, *args: str, timeout: float = 60, **env: str) -> Run:
        mock.journal_dir = tmp_path
        done = subprocess.run(
            command(example, *args),
            cwd=tmp_path,
            env=environment(mock, **env),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return Run(done.returncode, done.stdout, done.stderr)

    return run_example


class Running:
    """An example left running (a bot), read line by line and stopped with Ctrl+C.

    Its output is read on threads, so a silent example fails a test at the deadline instead of
    hanging it."""

    def __init__(self, process: subprocess.Popen[str]) -> None:
        self.process = process
        self.lines: list[str] = []
        self.stdout: queue.Queue[str | None] = queue.Queue()
        self.stderr: list[str] = []
        assert process.stdout is not None and process.stderr is not None
        threading.Thread(target=self._read, args=(process.stdout,), daemon=True).start()
        self.stderr_reader = threading.Thread(
            target=self.stderr.extend, args=(process.stderr,), daemon=True
        )
        self.stderr_reader.start()

    def _read(self, pipe: IO[str]) -> None:
        for line in pipe:
            self.stdout.put(line)
        self.stdout.put(None)

    def wait_for(self, text: str, seconds: float = 20) -> str:
        deadline = time.monotonic() + seconds
        while (left := deadline - time.monotonic()) > 0:
            try:
                line = self.stdout.get(timeout=left)
            except queue.Empty:
                break
            if line is None:
                break
            self.lines.append(line)
            if text in line:
                return line
        self.process.kill()
        self.process.wait()
        printed = "".join(self.lines) + "".join(self.stderr)
        raise AssertionError(f"never printed {text!r}; printed:\n{printed}")

    def interrupt(self, seconds: float = 15) -> Run:
        self.process.send_signal(signal.SIGINT)
        try:
            self.process.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            self.process.kill()
            raise
        while (line := self.stdout.get(timeout=5)) is not None:
            self.lines.append(line)
        self.stderr_reader.join(5)
        return Run(self.process.returncode, "".join(self.lines), "".join(self.stderr))


@pytest.fixture
def start(mock: MockBrokersocket, tmp_path: pathlib.Path) -> Iterator[Callable[..., Running]]:
    started: list[Running] = []

    def start_example(example: str, *args: str, **env: str) -> Running:
        mock.journal_dir = tmp_path
        process = subprocess.Popen(
            command(example, *args),
            cwd=tmp_path,
            env=environment(mock, PYTHONUNBUFFERED="1", **env),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        running = Running(process)
        started.append(running)
        return running

    yield start_example
    for running in started:
        if running.process.poll() is None:
            running.process.kill()
            running.process.wait()
