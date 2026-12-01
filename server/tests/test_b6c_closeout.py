"""B6C 票 06：全量收口对账（表数、接口数、变更单勾选）。"""

from __future__ import annotations

from pathlib import Path

import psycopg

from app.api.app import create_app
from app.config import load_settings

ROOT = Path(__file__).resolve().parents[2]


def test_table_count_matches_registered_core_tables() -> None:
    with psycopg.connect(load_settings().app_db_dsn) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
            ).fetchall()
        }
    assert len(tables) >= 56
    for prefix in ("core_", "cfg_", "cnt_", "pub_", "fin_", "ins_"):
        assert any(name.startswith(prefix) for name in tables), prefix


def test_api_path_count_is_reconciled() -> None:
    app = create_app()
    paths = app.openapi().get("paths", {})
    assert len(paths) >= 100


def test_delivered_changes_have_no_unchecked_tasks() -> None:
    for change in (
        "b3-content",
        "b4-publish",
        "b5-finance",
        "b5-insight",
        "b6-config",
        "b6-cross",
    ):
        tasks = ROOT / "openspec" / "changes" / change / "tasks.md"
        text = tasks.read_text(encoding="utf-8")
        assert "- [ ]" not in text, f"{change} 仍有未勾选任务"


def test_archive_contains_b1_sourcing() -> None:
    archive = ROOT / "openspec" / "changes" / "archive"
    names = {path.name for path in archive.iterdir() if path.is_dir()}
    assert any("b1-sourcing" in name for name in names)
