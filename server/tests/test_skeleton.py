"""票 01 骨架自检：关键目录存在，Python 文件数达到下限。"""

from __future__ import annotations

from pathlib import Path

SERVER_ROOT = Path(__file__).resolve().parents[1]

REQUIRED_DIRS = (
    "app",
    "app/api",
    "app/core",
    "app/domains",
    "app/domains/sourcing/domain",
    "app/domains/sourcing/application",
    "app/domains/sourcing/infrastructure",
    "app/roles",
    "app/shared",
    "migrations",
    "tests",
)


def test_required_directories_exist() -> None:
    missing = [rel for rel in REQUIRED_DIRS if not (SERVER_ROOT / rel).is_dir()]
    assert not missing, f"缺少目录：{missing}"


def test_python_file_count_at_least_eleven() -> None:
    files = [p for p in SERVER_ROOT.rglob("*.py") if ".venv" not in p.parts]
    assert len(files) >= 11, f"Python 文件数只有 {len(files)}，少于 11"
