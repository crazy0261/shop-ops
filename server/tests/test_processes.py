"""票 07：三个进程同时起来，api 监听 8000，worker/scheduler 不监听 HTTP。"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

SERVER_ROOT = Path(__file__).resolve().parents[1]
API_URL = "http://127.0.0.1:8000"
ROLES = ("api", "worker", "scheduler")


def _start(role: str, log_path: Path) -> tuple[subprocess.Popen, object]:
    handle = log_path.open("w")
    proc = subprocess.Popen(
        [sys.executable, "-m", f"app.roles.{role}"],
        cwd=SERVER_ROOT,
        stdout=handle,
        stderr=subprocess.STDOUT,
        env=os.environ.copy(),
    )
    return proc, handle


def _wait_for(proc: subprocess.Popen, log_path: Path, marker: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        text = log_path.read_text(errors="replace")
        if marker in text:
            return
        if proc.poll() is not None:
            raise AssertionError(f"进程提前退出 rc={proc.returncode}\n{text}")
        time.sleep(0.1)
    raise AssertionError(f"10 秒内未看到 {marker!r}\n{log_path.read_text(errors='replace')}")


def _stop(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


@pytest.fixture()
def running(tmp_path: Path) -> Iterator[dict[str, tuple[subprocess.Popen, Path]]]:
    started: dict[str, tuple[subprocess.Popen, Path]] = {}
    handles = []
    for role in ROLES:
        log_path = tmp_path / f"{role}.log"
        proc, handle = _start(role, log_path)
        started[role] = (proc, log_path)
        handles.append(handle)
    try:
        yield started
    finally:
        for proc, _ in started.values():
            _stop(proc)
        for handle in handles:
            handle.close()


def test_three_processes_start_and_api_answers_401(
    running: dict[str, tuple[subprocess.Popen, Path]],
) -> None:
    for role in ROLES:
        proc, log_path = running[role]
        _wait_for(proc, log_path, f"role={role} started db=")

    response = None
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            response = httpx.get(f"{API_URL}/api/v1/core/session", timeout=1.0, trust_env=False)
            break
        except httpx.HTTPError:
            time.sleep(0.2)
    assert response is not None, "api 未在 8000 端口响应"
    assert response.status_code == 401
    assert response.json()["code"] == "auth.required"

    for role in ROLES:
        proc, _ = running[role]
        assert proc.poll() is None, f"{role} 已退出"

    # 三个进程连的是同一个库。
    for role in ROLES:
        _, log_path = running[role]
        assert "db=shopops" in log_path.read_text(errors="replace")


def test_worker_and_scheduler_do_not_listen_on_http(tmp_path: Path) -> None:
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", 8000)) == 0:
            pytest.skip("8000 端口已被其他进程占用")

    log_paths = {}
    procs = {}
    handles = {}
    try:
        for role in ("worker", "scheduler"):
            log_path = tmp_path / f"{role}.log"
            proc, handle = _start(role, log_path)
            procs[role], log_paths[role], handles[role] = proc, log_path, handle
        for role, proc in procs.items():
            _wait_for(proc, log_paths[role], f"role={role} started db=")
        with socket.socket() as probe:
            assert probe.connect_ex(("127.0.0.1", 8000)) != 0, "worker/scheduler 不应监听 8000"
        for role, proc in procs.items():
            assert proc.poll() is None
            assert "uvicorn" not in log_paths[role].read_text(errors="replace").lower()
    finally:
        for proc in procs.values():
            _stop(proc)
        for handle in handles.values():
            handle.close()
