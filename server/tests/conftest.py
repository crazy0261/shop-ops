"""测试共用：迁移到最新版本，并提供 B1 接口客户端与数据清理。"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

SERVER_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def migrated_database() -> None:
    if str(SERVER_ROOT) not in sys.path:
        sys.path.insert(0, str(SERVER_ROOT))
    config = Config(str(SERVER_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(SERVER_ROOT / "migrations"))
    command.upgrade(config, "head")


def clean_b1() -> None:
    from app.config import load_settings

    with psycopg.connect(load_settings().app_db_dsn) as conn:
        conn.execute(
            """
            TRUNCATE lst_queue_items, lst_prechecks, lst_listing_versions, lst_listings,
                     prc_decisions, prc_runs, prc_market_inputs, prc_cost_cards,
                     prd_variants, prd_assets, prd_field_evidence, prd_products,
                     src_candidates, src_import_batches, src_suppliers
            CASCADE
            """
        )


@pytest.fixture()
def api_client() -> Iterator[TestClient]:
    from app.api.app import create_app

    clean_b1()
    with TestClient(create_app(), raise_server_exceptions=False) as client:
        yield client
    clean_b1()
