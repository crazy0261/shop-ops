"""B3 内容生产仓储：dict_row 游标；样本与图组跨店共用，生产单按店。"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping

import psycopg
from psycopg.rows import dict_row


def _cursor(conn: psycopg.Connection) -> psycopg.Cursor:
    return conn.cursor(row_factory=dict_row)


# --------------------------------------------------------------------------
# 采集样本 / 批次
# --------------------------------------------------------------------------
def list_samples(conn: psycopg.Connection, channel: str | None = None) -> list[Mapping]:
    with _cursor(conn) as cur:
        if channel is None:
            cur.execute("SELECT * FROM cnt_samples ORDER BY collected_at, id")
        else:
            cur.execute(
                "SELECT * FROM cnt_samples WHERE channel = %s ORDER BY collected_at, id",
                (channel,),
            )
        return cur.fetchall()


def get_sample(conn: psycopg.Connection, sample_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM cnt_samples WHERE id = %s", (sample_id,))
        return cur.fetchone()


def upsert_sample(
    conn: psycopg.Connection,
    *,
    channel: str,
    external_id: str,
    author: str | None,
    title: str | None,
    fingerprint: str | None,
    duration_sec,
    metrics: Mapping,
    metrics_missing: list[str],
    copyright: str,
    copyright_note: str | None,
    narrative: Mapping,
) -> tuple[uuid.UUID, bool]:
    """按（渠道, 来源标识）幂等写入；返回（id, 是否新建）。"""
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO cnt_samples
                (channel, external_id, author, title, fingerprint, duration_sec,
                 metrics, metrics_missing, copyright, copyright_note, narrative)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s::jsonb)
            ON CONFLICT (channel, external_id) DO UPDATE SET
                author = EXCLUDED.author,
                title = EXCLUDED.title,
                fingerprint = EXCLUDED.fingerprint,
                duration_sec = EXCLUDED.duration_sec,
                metrics = EXCLUDED.metrics,
                metrics_missing = EXCLUDED.metrics_missing,
                copyright = EXCLUDED.copyright,
                copyright_note = EXCLUDED.copyright_note,
                narrative = EXCLUDED.narrative
            RETURNING id, (xmax = 0) AS inserted
            """,
            (
                channel,
                external_id,
                author,
                title,
                fingerprint,
                duration_sec,
                json.dumps(dict(metrics), ensure_ascii=False),
                json.dumps(metrics_missing, ensure_ascii=False),
                copyright,
                copyright_note,
                json.dumps(dict(narrative), ensure_ascii=False),
            ),
        )
        row = cur.fetchone()
        return row["id"], bool(row["inserted"])


def update_sample_copyright(
    conn: psycopg.Connection,
    sample_id: uuid.UUID,
    *,
    copyright: str,
    copyright_note: str | None,
) -> None:
    conn.execute(
        """
        UPDATE cnt_samples
        SET copyright = %s, copyright_note = %s
        WHERE id = %s
        """,
        (copyright, copyright_note, sample_id),
    )


def insert_batch(
    conn: psycopg.Connection,
    *,
    channel: str,
    targets: list[str],
    per_target: int,
    counts: Mapping[str, int],
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO cnt_batches (channel, targets, per_target, counts)
            VALUES (%s, %s::jsonb, %s, %s::jsonb)
            RETURNING id
            """,
            (
                channel,
                json.dumps(targets, ensure_ascii=False),
                per_target,
                json.dumps(dict(counts), ensure_ascii=False),
            ),
        )
        return cur.fetchone()["id"]


def update_batch_counts(conn: psycopg.Connection, batch_id: uuid.UUID, counts: Mapping[str, int]) -> None:
    conn.execute(
        "UPDATE cnt_batches SET counts = %s::jsonb WHERE id = %s",
        (json.dumps(dict(counts), ensure_ascii=False), batch_id),
    )


# --------------------------------------------------------------------------
# 图组 / 资产 / 图批
# --------------------------------------------------------------------------
def get_product(conn: psycopg.Connection, product_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM prd_products WHERE id = %s", (product_id,))
        return cur.fetchone()


def get_store(conn: psycopg.Connection, store_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM cfg_stores WHERE id = %s", (store_id,))
        return cur.fetchone()


def get_file(conn: psycopg.Connection, file_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM core_files WHERE id = %s", (file_id,))
        return cur.fetchone()


def insert_set(
    conn: psycopg.Connection,
    *,
    product_id: uuid.UUID,
    store_id: uuid.UUID | None,
    status: str,
    style_thread_id: str | None,
    qa_passed_count: int,
    copyright: str,
    copyright_note: str | None,
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO cnt_sets
                (product_id, store_id, status, style_thread_id, qa_passed_count,
                 copyright, copyright_note)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                product_id,
                store_id,
                status,
                style_thread_id,
                qa_passed_count,
                copyright,
                copyright_note,
            ),
        )
        return cur.fetchone()["id"]


def get_set(conn: psycopg.Connection, set_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM cnt_sets WHERE id = %s", (set_id,))
        return cur.fetchone()


def list_sets(conn: psycopg.Connection) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM cnt_sets ORDER BY created_at DESC")
        return cur.fetchall()


def update_set_status(
    conn: psycopg.Connection,
    set_id: uuid.UUID,
    *,
    status: str,
    qa_passed_count: int | None = None,
) -> None:
    if qa_passed_count is None:
        conn.execute("UPDATE cnt_sets SET status = %s WHERE id = %s", (status, set_id))
    else:
        conn.execute(
            "UPDATE cnt_sets SET status = %s, qa_passed_count = %s WHERE id = %s",
            (status, qa_passed_count, set_id),
        )


def insert_asset(
    conn: psycopg.Connection,
    *,
    set_id: uuid.UUID,
    file_id: uuid.UUID,
    role: str,
    qa: Mapping,
    parent_asset_id: uuid.UUID | None,
    region_ratio,
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO cnt_set_assets
                (set_id, file_id, role, qa, parent_asset_id, region_ratio)
            VALUES (%s, %s, %s, %s::jsonb, %s, %s)
            RETURNING id
            """,
            (
                set_id,
                file_id,
                role,
                json.dumps(dict(qa), ensure_ascii=False),
                parent_asset_id,
                region_ratio,
            ),
        )
        return cur.fetchone()["id"]


def list_assets(conn: psycopg.Connection, set_id: uuid.UUID) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            "SELECT * FROM cnt_set_assets WHERE set_id = %s ORDER BY created_at, id",
            (set_id,),
        )
        return cur.fetchall()


def get_asset(conn: psycopg.Connection, asset_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM cnt_set_assets WHERE id = %s", (asset_id,))
        return cur.fetchone()


def insert_generation(
    conn: psycopg.Connection,
    *,
    product_id: uuid.UUID,
    model: str | None,
    seed: int | None,
    params: Mapping,
    status: str = "succeeded",
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO cnt_batches_gen (product_id, model, seed, params, status)
            VALUES (%s, %s, %s, %s::jsonb, %s)
            RETURNING id
            """,
            (
                product_id,
                model,
                seed,
                json.dumps(dict(params), ensure_ascii=False),
                status,
            ),
        )
        return cur.fetchone()["id"]


def find_generation_by_base(
    conn: psycopg.Connection, product_id: uuid.UUID, base_fingerprint: str
) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT * FROM cnt_batches_gen
            WHERE product_id = %s AND params->>'base_fingerprint' = %s
            """,
            (product_id, base_fingerprint),
        )
        return cur.fetchone()


# --------------------------------------------------------------------------
# 视频生产单 / 八段事件
# --------------------------------------------------------------------------
def insert_production(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID,
    product_id: uuid.UUID,
    set_id: uuid.UUID | None,
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO cnt_productions (store_id, product_id, set_id, stage)
            VALUES (%s, %s, %s, 'direction')
            RETURNING id
            """,
            (store_id, product_id, set_id),
        )
        return cur.fetchone()["id"]


def get_production(conn: psycopg.Connection, production_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute("SELECT * FROM cnt_productions WHERE id = %s", (production_id,))
        return cur.fetchone()


def list_productions(
    conn: psycopg.Connection, store_id: uuid.UUID, stage: str | None = None
) -> list[Mapping]:
    with _cursor(conn) as cur:
        if stage is None:
            cur.execute(
                "SELECT * FROM cnt_productions WHERE store_id = %s ORDER BY created_at DESC",
                (store_id,),
            )
        else:
            cur.execute(
                """
                SELECT * FROM cnt_productions
                WHERE store_id = %s AND stage = %s
                ORDER BY created_at DESC
                """,
                (store_id, stage),
            )
        return cur.fetchall()


def update_production(
    conn: psycopg.Connection,
    production_id: uuid.UUID,
    *,
    stage: str,
    rework_count: int,
    blocked_reason: str | None = None,
) -> None:
    conn.execute(
        """
        UPDATE cnt_productions
        SET stage = %s, rework_count = %s, blocked_reason = %s
        WHERE id = %s
        """,
        (stage, rework_count, blocked_reason, production_id),
    )


def insert_production_event(
    conn: psycopg.Connection,
    *,
    production_id: uuid.UUID,
    stage: str,
    event: str,
    detail: Mapping,
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO cnt_production_events (production_id, stage, event, detail, created_at)
            VALUES (%s, %s, %s, %s::jsonb, clock_timestamp())
            RETURNING id
            """,
            (production_id, stage, event, json.dumps(dict(detail), ensure_ascii=False)),
        )
        return cur.fetchone()["id"]


def list_production_events(conn: psycopg.Connection, production_id: uuid.UUID) -> list[Mapping]:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT * FROM cnt_production_events
            WHERE production_id = %s
            ORDER BY created_at, id
            """,
            (production_id,),
        )
        return cur.fetchall()


def latest_production_event(
    conn: psycopg.Connection, production_id: uuid.UUID, event: str
) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT * FROM cnt_production_events
            WHERE production_id = %s AND event = %s
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            (production_id, event),
        )
        return cur.fetchone()


# --------------------------------------------------------------------------
# 交接落点：⑤ 的发布计划草稿
# --------------------------------------------------------------------------
def find_plan(conn: psycopg.Connection, *, source_kind: str, source_id: uuid.UUID) -> Mapping | None:
    with _cursor(conn) as cur:
        cur.execute(
            """
            SELECT * FROM pub_plans
            WHERE source_kind = %s AND source_id = %s
            ORDER BY id
            LIMIT 1
            """,
            (source_kind, source_id),
        )
        return cur.fetchone()


def insert_plan(
    conn: psycopg.Connection,
    *,
    store_id: uuid.UUID,
    account_id: uuid.UUID,
    plan_no: str,
    content_type: str,
    source_kind: str,
    source_id: uuid.UUID,
    channel: str,
    country: str | None,
    language: str | None,
) -> uuid.UUID:
    with _cursor(conn) as cur:
        cur.execute(
            """
            INSERT INTO pub_plans
                (store_id, account_id, plan_no, content_type, source_kind,
                 source_id, local_status, version, channel, country, language)
            VALUES (%s, %s, %s, %s, %s, %s, 'draft', 1, %s, %s, %s)
            RETURNING id
            """,
            (
                store_id,
                account_id,
                plan_no,
                content_type,
                source_kind,
                source_id,
                channel,
                country,
                language,
            ),
        )
        return cur.fetchone()["id"]
