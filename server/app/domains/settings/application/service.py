"""B6 配置用例：店铺、账号、插件、凭据与删除判定。"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import psycopg

from app.core import audit, crypto
from app.domains.settings.domain import rules
from app.domains.settings.infrastructure import repo


class SettingsNotFound(LookupError):
    pass


class SettingsBadRequest(ValueError):
    pass


class SettingsConflict(RuntimeError):
    pass


def _uuid(value, field: str, *, required: bool = True) -> uuid.UUID | None:
    if value is None or value == "":
        if required:
            raise SettingsBadRequest(f"缺少 {field}")
        return None
    try:
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    except ValueError as exc:
        raise SettingsBadRequest(f"{field} 不合法") from exc


def _save_secret(
    conn: psycopg.Connection,
    *,
    holder_type: str,
    holder_id: uuid.UUID,
    field_key: str,
    value: str,
) -> None:
    envelope, masked = crypto.encrypt(value)
    repo.upsert_credential(
        conn,
        holder_type=holder_type,
        holder_id=holder_id,
        field_key=field_key,
        cipher_text=envelope,
        masked=masked,
    )
    audit.record(
        conn,
        actor_kind="local",
        action="credential.saved",
        object_type="credential",
        object_id=holder_id,
        fields={"field": field_key, "holder": holder_type},
    )


def _masked_credentials(
    conn: psycopg.Connection, holder_type: str, holder_id: uuid.UUID
) -> dict[str, str]:
    rows = repo.list_credentials(conn, holder_type, holder_id)
    if rows:
        # R-14 / AC-15：读取凭据留审计，只记对象与字段，不记值。
        audit.record(
            conn,
            actor_kind="local",
            action="credential.read",
            object_type="credential",
            object_id=holder_id,
            fields={"holder": holder_type, "count": len(rows)},
        )
    return {row["field_key"]: row["masked"] for row in rows}


def _store_payload(conn: psycopg.Connection, row: Mapping) -> dict:
    blockers = repo.store_blockers(conn, row["id"])
    reasons = rules.delete_blockers(
        has_listing=blockers["listing"],
        has_plans=blockers["plans"],
        has_finance=blockers["finance"],
        has_metrics=blockers["metrics"],
    )
    denied = rules.deletion_denied(is_test=row["is_test"], blockers=reasons)
    return {
        "id": str(row["id"]),
        "name": row["name"],
        "alias": row["alias"],
        "country": row["country"],
        "status": row["status"],
        "is_test": row["is_test"],
        "authorization_url": row["authorization_url"],
        "authorization_domain": rules.mask_url(row["authorization_url"]),
        "credentials": _masked_credentials(conn, "store", row["id"]),
        "account_count": repo.count_accounts(conn, row["id"]),
        "delete_blockers": reasons,
        "can_delete": denied is None,
        "delete_denied_reason": denied,
        "created_at": row["created_at"].isoformat(),
    }


def stores(conn: psycopg.Connection) -> dict:
    rows = repo.list_stores(conn)
    return {"items": [_store_payload(conn, row) for row in rows], "total": len(rows)}


def _require_store(conn: psycopg.Connection, store_id) -> Mapping:
    row = repo.get_store(conn, _uuid(store_id, "store_id"))
    if row is None:
        raise SettingsNotFound("店铺不存在")
    return row


def create_store(conn: psycopg.Connection, *, body: Mapping) -> dict:
    try:
        rules.validate_store(
            name=str(body.get("name") or ""),
            alias=str(body.get("alias") or ""),
            country=str(body.get("country") or ""),
            authorization_url=body.get("authorization_url"),
        )
    except rules.SettingsError as exc:
        raise SettingsBadRequest(str(exc)) from exc
    app_key = str(body.get("app_key") or "").strip()
    app_secret = str(body.get("app_secret") or "").strip()
    if not app_key or not app_secret:
        raise SettingsBadRequest("新建店铺必须填应用密钥与应用密码")
    if not body.get("authorization_url"):
        raise SettingsBadRequest("新建店铺必须填授权地址")
    try:
        store_id = repo.insert_store(
            conn,
            name=str(body["name"]).strip(),
            alias=str(body["alias"]).strip(),
            country=str(body["country"]).strip(),
            authorization_url=str(body["authorization_url"]).strip(),
            is_test=bool(body.get("is_test")),
        )
    except psycopg.errors.UniqueViolation as exc:
        raise SettingsConflict("别名已被占用：全库唯一（含停用店）") from exc
    _save_secret(conn, holder_type="store", holder_id=store_id, field_key="app_key", value=app_key)
    _save_secret(
        conn, holder_type="store", holder_id=store_id, field_key="app_secret", value=app_secret
    )
    audit.record(
        conn,
        actor_kind="local",
        action="store.created",
        object_type="store",
        object_id=store_id,
        fields={"alias": body["alias"], "country": body["country"]},
    )
    return _store_payload(conn, repo.get_store(conn, store_id))


def update_store(conn: psycopg.Connection, *, store_id, body: Mapping) -> dict:
    row = _require_store(conn, store_id)
    name = str(body.get("name") or row["name"])
    alias = str(body.get("alias") or row["alias"])
    country = str(body.get("country") or row["country"])
    auth_url = body.get("authorization_url", row["authorization_url"])
    try:
        rules.validate_store(name=name, alias=alias, country=country, authorization_url=auth_url)
    except rules.SettingsError as exc:
        raise SettingsBadRequest(str(exc)) from exc
    try:
        repo.update_store(
            conn,
            row["id"],
            name=name.strip(),
            alias=alias.strip(),
            country=country.strip(),
            authorization_url=None if auth_url is None else str(auth_url).strip(),
        )
    except psycopg.errors.UniqueViolation as exc:
        raise SettingsConflict("别名已被占用：全库唯一（含停用店）") from exc
    for key in ("app_key", "app_secret"):
        value = body.get(key)
        if value is None or str(value).strip() == "":
            continue  # R-03：留空表示不修改
        _save_secret(
            conn, holder_type="store", holder_id=row["id"], field_key=key, value=str(value).strip()
        )
    audit.record(
        conn,
        actor_kind="local",
        action="store.updated",
        object_type="store",
        object_id=row["id"],
        fields={"alias": alias, "country": country},
    )
    return _store_payload(conn, repo.get_store(conn, row["id"]))


def set_store_status(conn: psycopg.Connection, *, store_id, status: str) -> dict:
    row = _require_store(conn, store_id)
    if status not in rules.STORE_STATUSES:
        raise SettingsBadRequest("状态只能是启用 / 停用")
    repo.set_store_status(conn, row["id"], status)
    audit.record(
        conn,
        actor_kind="local",
        action="store.status",
        object_type="store",
        object_id=row["id"],
        fields={"status": status},
    )
    return _store_payload(conn, repo.get_store(conn, row["id"]))


def delete_store(conn: psycopg.Connection, *, store_id) -> dict:
    row = _require_store(conn, store_id)
    blockers_map = repo.store_blockers(conn, row["id"])
    reasons = rules.delete_blockers(
        has_listing=blockers_map["listing"],
        has_plans=blockers_map["plans"],
        has_finance=blockers_map["finance"],
        has_metrics=blockers_map["metrics"],
    )
    denied = rules.deletion_denied(is_test=row["is_test"], blockers=reasons)
    if denied is not None:
        raise SettingsConflict(denied)
    try:
        repo.delete_store(conn, row["id"])
    except psycopg.errors.ForeignKeyViolation as exc:
        raise SettingsConflict("这家店仍有关联数据，只能停用") from exc
    audit.record(
        conn,
        actor_kind="local",
        action="store.deleted",
        object_type="store",
        object_id=row["id"],
        fields={"alias": row["alias"]},
    )
    return {"deleted": True, "id": str(row["id"])}


# --------------------------------------------------------------------------
# 发布账号
# --------------------------------------------------------------------------
def _account_payload(conn: psycopg.Connection, row: Mapping) -> dict:
    return {
        "id": str(row["id"]),
        "store_id": str(row["store_id"]),
        "platform_handle": row["platform_handle"],
        "display_name": row["display_name"],
        "auth_status": row["auth_status"],
        "auth_label": rules.AUTH_LABELS.get(row["auth_status"], row["auth_status"]),
        "quota_text": row["quota_text"],
        "credentials": _masked_credentials(conn, "creator", row["id"]),
    }


def accounts(conn: psycopg.Connection, *, store_id) -> dict:
    store = _require_store(conn, store_id)
    rows = repo.list_accounts(conn, store["id"])
    return {
        "store": {"id": str(store["id"]), "alias": store["alias"]},
        "items": [_account_payload(conn, row) for row in rows],
        "total": len(rows),
    }


def create_account(conn: psycopg.Connection, *, store_id, body: Mapping) -> dict:
    store = _require_store(conn, store_id)
    handle = str(body.get("platform_handle") or "").strip()
    try:
        rules.validate_handle(handle)
        rules.validate_account_status(str(body.get("auth_status") or "not_authorized"))
    except rules.SettingsError as exc:
        raise SettingsBadRequest(str(exc)) from exc
    try:
        account_id = repo.insert_account(
            conn,
            store_id=store["id"],
            platform_handle=handle,
            display_name=body.get("display_name"),
            auth_status=str(body.get("auth_status") or "not_authorized"),
        )
    except psycopg.errors.UniqueViolation as exc:
        raise SettingsConflict("同店同平台号只能有一个") from exc
    token = body.get("access_token")
    if token is not None and str(token).strip():
        _save_secret(
            conn,
            holder_type="creator",
            holder_id=account_id,
            field_key="access_token",
            value=str(token).strip(),
        )
    audit.record(
        conn,
        actor_kind="local",
        action="account.created",
        object_type="account",
        object_id=account_id,
        fields={"handle": handle},
    )
    return _account_payload(conn, repo.get_account(conn, account_id))


def update_account(conn: psycopg.Connection, *, account_id, body: Mapping) -> dict:
    row = repo.get_account(conn, _uuid(account_id, "account_id"))
    if row is None:
        raise SettingsNotFound("发布账号不存在")
    status = str(body.get("auth_status") or row["auth_status"])
    try:
        rules.validate_account_status(status)
    except rules.SettingsError as exc:
        raise SettingsBadRequest(str(exc)) from exc
    repo.update_account(
        conn,
        row["id"],
        display_name=body.get("display_name", row["display_name"]),
        auth_status=status,
    )
    token = body.get("access_token")
    if token is not None and str(token).strip():
        _save_secret(
            conn,
            holder_type="creator",
            holder_id=row["id"],
            field_key="access_token",
            value=str(token).strip(),
        )
    audit.record(
        conn,
        actor_kind="local",
        action="account.updated",
        object_type="account",
        object_id=row["id"],
        fields={"status": status},
    )
    return _account_payload(conn, repo.get_account(conn, row["id"]))


# --------------------------------------------------------------------------
# 插件
# --------------------------------------------------------------------------
def _plugin_payload(conn: psycopg.Connection, row: Mapping) -> dict:
    kind = row["kind"]
    config = dict(row["config"] or {})
    masked = _masked_credentials(conn, "plugin", row["id"])
    configured = bool(masked) or any(value not in (None, "") for value in config.values())
    return {
        "id": str(row["id"]),
        "kind": kind,
        "name": rules.PLUGIN_LABELS.get(kind, kind),
        "fields": list(rules.PLUGIN_FIELDS[kind]),
        "config": config,
        "secrets": masked,
        "configured": configured,
        "status_label": "已配置" if configured else "未配置",
        "last_test_at": None if row["last_test_at"] is None else row["last_test_at"].isoformat(),
        "last_test_result": row["last_test_result"],
    }


def plugins(conn: psycopg.Connection) -> dict:
    repo.ensure_plugins(conn)
    rows = repo.list_plugins(conn)
    return {"items": [_plugin_payload(conn, row) for row in rows], "total": len(rows)}


def save_plugin(conn: psycopg.Connection, *, kind: str, body: Mapping) -> dict:
    repo.ensure_plugins(conn)
    row = repo.get_plugin(conn, kind)
    if row is None:
        raise SettingsBadRequest("插件只能是 1688 / 达人精灵 / DesignKit")
    fields = dict(body.get("fields") or {})
    try:
        rules.validate_plugin_fields(kind, fields)
    except rules.SettingsError as exc:
        raise SettingsBadRequest(str(exc)) from exc
    config = dict(row["config"] or {})
    for key, value in fields.items():
        if key in rules.SECRET_FIELDS[kind]:
            if value is None or str(value).strip() == "":
                continue
            _save_secret(
                conn,
                holder_type="plugin",
                holder_id=row["id"],
                field_key=key,
                value=str(value).strip(),
            )
        else:
            config[key] = value
    repo.update_plugin(conn, kind=kind, config=config)
    audit.record(
        conn,
        actor_kind="local",
        action="plugin.saved",
        object_type="plugin",
        object_id=row["id"],
        fields={"kind": kind, "fields": ",".join(sorted(fields))},
    )
    return _plugin_payload(conn, repo.get_plugin(conn, kind))


def test_plugin(conn: psycopg.Connection, *, kind: str) -> dict:
    repo.ensure_plugins(conn)
    row = repo.get_plugin(conn, kind)
    if row is None:
        raise SettingsBadRequest("插件只能是 1688 / 达人精灵 / DesignKit")
    payload = _plugin_payload(conn, row)
    if not payload["configured"]:
        message = "平台错误原文：未配置——请先填写字段再测试"
        ok = False
    else:
        message = "平台错误原文：本机未接入真实通道，测试连接不发起外部调用"
        ok = False
    repo.update_plugin(conn, kind=kind, config=row["config"] or {}, last_test_result=message)
    audit.record(
        conn,
        actor_kind="local",
        action="plugin.tested",
        object_type="plugin",
        object_id=row["id"],
        fields={"kind": kind, "ok": ok},
    )
    return {"ok": ok, "message": message, "kind": kind}


# --------------------------------------------------------------------------
# 授权入口 / 轮换 / 导出 / 迁移
# --------------------------------------------------------------------------
def authorize_url(conn: psycopg.Connection, *, store_id) -> dict:
    store = _require_store(conn, store_id)
    if not store["authorization_url"]:
        raise SettingsBadRequest("这家店还没有授权地址")
    parsed = urlparse(store["authorization_url"])
    query = dict(parse_qsl(parsed.query))
    state = uuid.uuid4().hex
    query["state"] = state
    url = urlunparse(parsed._replace(query=urlencode(query)))
    audit.record(
        conn,
        actor_kind="local",
        action="store.authorize_url",
        object_type="store",
        object_id=store["id"],
        fields={"state": state},
    )
    return {
        "url": url,
        "state": state,
        "note": "只生成入口；回调端点与换令牌尚未定义（D8 Q-02）",
    }


def rotate_credential(conn: psycopg.Connection, *, credential_id, value: str) -> dict:
    row = repo.get_credential(conn, _uuid(credential_id, "credential_id"))
    if row is None:
        raise SettingsNotFound("凭据不存在")
    if value is None or not str(value).strip():
        raise SettingsBadRequest("新值不能为空；留空表示不修改")
    _save_secret(
        conn,
        holder_type=row["holder_type"],
        holder_id=row["holder_id"],
        field_key=row["field_key"],
        value=str(value).strip(),
    )
    updated = repo.get_credential(conn, row["id"])
    assert updated is not None
    return {
        "id": str(updated["id"]),
        "holder_type": updated["holder_type"],
        "holder_id": str(updated["holder_id"]),
        "field_key": updated["field_key"],
        "masked": updated["masked"],
        "key_version": updated["key_version"],
    }


def export_settings(conn: psycopg.Connection, *, kind: str) -> dict:
    """R-05 / AC-05：导出只含掩码，不含明文。"""
    if kind == "stores":
        rows = repo.list_stores(conn)
        items = []
        for row in rows:
            masked = _masked_credentials(conn, "store", row["id"])
            items.append(
                {
                    "alias": row["alias"],
                    "name": row["name"],
                    "country": row["country"],
                    "status": row["status"],
                    "authorization_domain": rules.mask_url(row["authorization_url"]),
                    "app_key": masked.get("app_key", ""),
                    "app_secret": masked.get("app_secret", ""),
                }
            )
        return {"kind": kind, "rows": items}
    if kind == "plugins":
        repo.ensure_plugins(conn)
        items = []
        for row in repo.list_plugins(conn):
            masked = _masked_credentials(conn, "plugin", row["id"])
            items.append(
                {
                    "kind": row["kind"],
                    "name": rules.PLUGIN_LABELS.get(row["kind"], row["kind"]),
                    "config": row["config"] or {},
                    "secrets": masked,
                }
            )
        return {"kind": kind, "rows": items}
    raise SettingsBadRequest("导出只能是 stores / plugins")


def migrate_legacy(conn: psycopg.Connection, *, legacy: Mapping) -> dict:
    """旧配置导入：1688 进插件并加密；无店凭据归「迁移默认店」并标待复核。"""
    imported: list[str] = []
    app_key = str(legacy.get("ali1688_app_key") or "").strip()
    app_secret = str(legacy.get("ali1688_app_secret") or "").strip()
    if app_key or app_secret:
        save_plugin(
            conn,
            kind="ali1688",
            body={"fields": {"app_key": app_key, "app_secret": app_secret}},
        )
        imported.append("ali1688")
    default_store = None
    tts_key = str(legacy.get("tts_app_key") or "").strip()
    if tts_key:
        rows = [
            row
            for row in repo.list_stores(conn)
            if row["alias"] == "迁移默认店"
        ]
        if rows:
            default_store = rows[0]["id"]
        else:
            default_store = repo.insert_store(
                conn,
                name="迁移默认店",
                alias="迁移默认店",
                country=str(legacy.get("country") or "US"),
                authorization_url=None,
                is_test=False,
            )
        _save_secret(
            conn, holder_type="store", holder_id=default_store, field_key="app_key", value=tts_key
        )
        secret = str(legacy.get("tts_app_secret") or "").strip()
        if secret:
            _save_secret(
                conn,
                holder_type="store",
                holder_id=default_store,
                field_key="app_secret",
                value=secret,
            )
        imported.append("store:迁移默认店")
    return {
        "imported": imported,
        "default_store_id": None if default_store is None else str(default_store),
        "needs_review": default_store is not None,
        "note": "无归属凭据已归迁移默认店，复核后再启用",
    }
