"""按角色启动的统一入口。"""

from __future__ import annotations

import argparse
from importlib import import_module

ROLES = ("api", "worker", "scheduler")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="shopops")
    parser.add_argument("role", choices=ROLES)
    args = parser.parse_args(argv)
    module = import_module(f"app.roles.{args.role}")
    return int(module.run())


if __name__ == "__main__":
    raise SystemExit(main())
