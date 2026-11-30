"""`make dev` 的进程总管：同时拉起三个角色，收到退出信号时统一收尾。"""

from __future__ import annotations

import signal
import subprocess
import sys
import time

ROLES = ("api", "worker", "scheduler")


def run() -> int:
    processes = [
        subprocess.Popen([sys.executable, "-m", f"app.roles.{role}"])
        for role in ROLES
    ]

    stopping = False

    def _stop(signum: int, _frame: object) -> None:
        nonlocal stopping
        stopping = True
        print(f"dev stopping signal={signum}", flush=True)
        for process in processes:
            if process.poll() is None:
                process.terminate()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    exit_code = 0
    while not stopping:
        if all(process.poll() is not None for process in processes):
            exit_code = next(
                (process.returncode for process in processes if process.returncode),
                0,
            )
            break
        if any(process.poll() is not None for process in processes):
            _stop(0, None)
            exit_code = 1
            break
        time.sleep(0.2)

    deadline = time.monotonic() + 5
    for process in processes:
        remaining = max(0.0, deadline - time.monotonic())
        try:
            process.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    return int(exit_code or 0)


if __name__ == "__main__":
    raise SystemExit(run())
