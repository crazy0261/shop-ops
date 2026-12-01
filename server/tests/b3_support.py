"""B3 测试共用：清库、造店铺/商品/文件与六项 QA 载荷。"""

from __future__ import annotations

import uuid

import psycopg

CONTENT_TABLES = (
    "cnt_production_events",
    "cnt_productions",
    "cnt_batches_gen",
    "cnt_set_assets",
    "cnt_sets",
    "cnt_batches",
    "cnt_samples",
    "pub_plans",
    "core_files",
)


def clean(conn: psycopg.Connection) -> None:
    conn.execute("TRUNCATE " + ", ".join(CONTENT_TABLES) + " CASCADE")
    conn.execute("DELETE FROM cfg_stores WHERE alias LIKE 'B3%'")
    conn.commit()


def make_store(conn: psycopg.Connection) -> uuid.UUID:
    alias = "B3" + uuid.uuid4().hex[:6].upper()
    return conn.execute(
        """
        INSERT INTO cfg_stores (name, alias, country, status)
        VALUES ('内容店', %s, 'US', 'enabled')
        RETURNING id
        """,
        (alias,),
    ).fetchone()[0]


def make_product(conn: psycopg.Connection) -> uuid.UUID:
    return conn.execute(
        "INSERT INTO prd_products (title) VALUES ('内容商品') RETURNING id"
    ).fetchone()[0]


def make_file(conn: psycopg.Connection, *, fingerprint: str | None = None) -> uuid.UUID:
    return conn.execute(
        """
        INSERT INTO core_files (fingerprint, size_bytes, mime, path, owner_domain)
        VALUES (%s, 2048, 'image/png', %s, 'content')
        RETURNING id
        """,
        (fingerprint or uuid.uuid4().hex, "/tmp/" + uuid.uuid4().hex + ".png"),
    ).fetchone()[0]


QA_OK = {
    "subject": True,
    "size_ratio": True,
    "text": True,
    "material": True,
    "compliance": True,
    "product_match": True,
}


def asset_payload(file_id, **overrides) -> dict:
    payload = {
        "file_id": str(file_id),
        "qa": dict(QA_OK),
        "reviewer": "复核人",
        "role": "gallery",
    }
    payload.update(overrides)
    return payload


def thread_for(conn: psycopg.Connection, product_id) -> dict:
    """按当前商品档案算出的 active 风格线程。"""
    from app.domains.content.application import service
    from app.domains.content.infrastructure import repo

    product = repo.get_product(conn, product_id)
    assert product is not None
    return {
        "product_signature": service._product_signature(product),
        "light": "自然光",
        "background": "浅木桌",
        "shot": "45 度",
        "palette": "米白",
        "negative": "文字、水印",
    }
