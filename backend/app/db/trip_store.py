"""行程快照的存储层：一个协议、两个实现（内存 / MySQL）。

为什么存 JSON 快照而不是拆表：
    `TripResult` 是「生成那一刻」的完整结果（含当次的价格、坐标、校验结论）。
    一旦把行程拆成 days/items 表，景点改价或改坐标后，旧行程会和当前数据对不上，
    用户看到的总价会「自己变」。存快照保证「所见即所存」，导出与重算也永远一致。

为什么不用 ORM：
    只有一张表、三种查询，pymysql + 手写 SQL 反而更好审。将来要迁移也不难。

MySQL 用不了时（本机没装、CI 没库）自动退到 MemoryTripStore：
    本地开发和测试不需要数据库，但**多进程部署必须用 MySQL**，否则各进程各存一份。
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from ..config import get_settings
from ..infra.logging import get_logger

logger = get_logger(__name__)

SCHEMA_PATH = Path(__file__).with_name("schema_app.sql")

# 结果字段：除这些元数据外，其余都是 JSON 快照
_JSON_FIELDS = ("request_json", "facts_json", "plan_json", "result_json")


def _schema_statements() -> list[str]:
    """把 schema_app.sql 拆成可执行语句。

    先整行去掉 `--` 注释再按分号切：注释和 CREATE 往往在同一段里，
    直接按分号切会让「以注释开头」的整段被误判成注释丢掉（这个 bug 真发生过）。
    """
    text = SCHEMA_PATH.read_text(encoding="utf-8")
    without_comments = "\n".join(
        line for line in text.splitlines() if not line.strip().startswith("--")
    )
    return [item.strip() for item in without_comments.split(";") if item.strip()]


@dataclass
class TripRecord:
    """一条持久化行程。JSON 字段保持字符串，避免存储层依赖领域模型。"""

    trip_id: str
    owner_uid: str
    request_json: str
    facts_json: str
    plan_json: str
    result_json: str
    data_version: str = ""
    share_token: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    deleted_at: datetime | None = None

    def as_row(self) -> dict[str, Any]:
        return {
            "trip_id": self.trip_id,
            "owner_uid": self.owner_uid,
            "share_token": self.share_token,
            "request_json": self.request_json,
            "facts_json": self.facts_json,
            "plan_json": self.plan_json,
            "result_json": self.result_json,
            "data_version": self.data_version,
        }

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "TripRecord":
        data = dict(row)
        for key in _JSON_FIELDS:
            # MySQL JSON 列用 pymysql 读出来是 str；某些驱动会给 dict，两种都兜住
            if not isinstance(data.get(key), str):
                data[key] = json.dumps(data.get(key) or {}, ensure_ascii=False)
        return cls(**data)


class TripStore(Protocol):
    """存储契约。上层（TripService）只依赖这七个方法。"""

    backend: str

    def save(self, record: TripRecord) -> None: ...

    def get(self, trip_id: str) -> TripRecord | None: ...

    def list_by_owner(self, owner_uid: str, limit: int = 50) -> list[TripRecord]: ...

    def update_result(self, trip_id: str, plan_json: str, result_json: str) -> None: ...

    def soft_delete(self, trip_id: str) -> bool: ...

    def set_share_token(self, trip_id: str, token: str | None) -> None: ...

    def get_by_share_token(self, token: str) -> TripRecord | None: ...


class MemoryTripStore:
    """进程内实现：测试和无库开发用。重启即丢，多 worker 各存一份。"""

    backend = "memory"

    def __init__(self) -> None:
        self._rows: dict[str, TripRecord] = {}
        self._lock = threading.Lock()

    def save(self, record: TripRecord) -> None:
        with self._lock:
            now = datetime.now()
            existing = self._rows.get(record.trip_id)
            record.created_at = existing.created_at if existing else now
            record.updated_at = now
            self._rows[record.trip_id] = record

    def get(self, trip_id: str) -> TripRecord | None:
        with self._lock:
            record = self._rows.get(trip_id)
            if record is None or record.deleted_at is not None:
                return None
            return record

    def list_by_owner(self, owner_uid: str, limit: int = 50) -> list[TripRecord]:
        with self._lock:
            rows = [
                item
                for item in self._rows.values()
                if item.owner_uid == owner_uid and item.deleted_at is None
            ]
        rows.sort(key=lambda item: item.created_at or datetime.min, reverse=True)
        return rows[:limit]

    def update_result(self, trip_id: str, plan_json: str, result_json: str) -> None:
        with self._lock:
            record = self._rows.get(trip_id)
            if record is None:
                return
            record.plan_json = plan_json
            record.result_json = result_json
            record.updated_at = datetime.now()

    def soft_delete(self, trip_id: str) -> bool:
        with self._lock:
            record = self._rows.get(trip_id)
            if record is None or record.deleted_at is not None:
                return False
            record.deleted_at = datetime.now()
            return True

    def set_share_token(self, trip_id: str, token: str | None) -> None:
        with self._lock:
            record = self._rows.get(trip_id)
            if record is not None:
                record.share_token = token

    def get_by_share_token(self, token: str) -> TripRecord | None:
        if not token:
            return None
        with self._lock:
            for item in self._rows.values():
                if item.share_token == token and item.deleted_at is None:
                    return item
        return None


class MySQLTripStore:
    """MySQL 实现：生产与多进程部署用。表结构从 schema_app.sql 读取，首次访问时自建。"""

    backend = "mysql"
    _schema_ready = False
    _schema_lock = threading.Lock()

    def __init__(self) -> None:
        settings = get_settings()
        self._settings = settings
        self._ensure_schema()

    # ------------------------------------------------------------------
    # 连接
    # ------------------------------------------------------------------
    def _connect(self):
        import pymysql

        return pymysql.connect(
            host=self._settings.db_host,
            port=self._settings.db_port,
            user=self._settings.db_user,
            password=self._settings.db_password,
            database=self._settings.db_name,
            charset="utf8mb4",
            autocommit=True,
            cursorclass=pymysql.cursors.DictCursor,
            connect_timeout=3,
        )

    # 表结构只执行一次：schema_app.sql 里的语句都是 IF NOT EXISTS，可重复执行
    def _ensure_schema(self) -> None:
        with MySQLTripStore._schema_lock:
            if MySQLTripStore._schema_ready:
                return
            statements = _schema_statements()
            conn = self._connect()
            try:
                with conn.cursor() as cursor:
                    for statement in statements:
                        cursor.execute(statement)
                MySQLTripStore._schema_ready = True
                logger.info("trip 表已就绪（%d 条 DDL）", len(statements))
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # 契约实现
    # ------------------------------------------------------------------
    def save(self, record: TripRecord) -> None:
        row = record.as_row()
        columns = ", ".join(row.keys())
        placeholders = ", ".join(["%s"] * len(row))
        # 同一次生成重复保存时按快照覆盖，不新增行
        updates = ", ".join(
            f"{key} = VALUES({key})"
            for key in row
            if key not in ("trip_id",)
        )
        sql = (
            f"INSERT INTO trip ({columns}) VALUES ({placeholders}) "
            f"ON DUPLICATE KEY UPDATE {updates}"
        )
        conn = self._connect()
        try:
            with conn.cursor() as cursor:
                cursor.execute(sql, tuple(row.values()))
        finally:
            conn.close()

    def get(self, trip_id: str) -> TripRecord | None:
        return self._fetch_one(
            "SELECT * FROM trip WHERE trip_id = %s AND deleted_at IS NULL", (trip_id,)
        )

    def get_by_share_token(self, token: str) -> TripRecord | None:
        if not token:
            return None
        return self._fetch_one(
            "SELECT * FROM trip WHERE share_token = %s AND deleted_at IS NULL", (token,)
        )

    def list_by_owner(self, owner_uid: str, limit: int = 50) -> list[TripRecord]:
        return self._fetch_all(
            "SELECT * FROM trip WHERE owner_uid = %s AND deleted_at IS NULL "
            "ORDER BY created_at DESC LIMIT %s",
            (owner_uid, limit),
        )

    def update_result(self, trip_id: str, plan_json: str, result_json: str) -> None:
        self._execute(
            "UPDATE trip SET plan_json = %s, result_json = %s "
            "WHERE trip_id = %s AND deleted_at IS NULL",
            (plan_json, result_json, trip_id),
        )

    def soft_delete(self, trip_id: str) -> bool:
        return self._execute(
            "UPDATE trip SET deleted_at = NOW() WHERE trip_id = %s AND deleted_at IS NULL",
            (trip_id,),
        )

    def set_share_token(self, trip_id: str, token: str | None) -> None:
        # token=None 表示「撤销分享」：把列置空，旧链接立刻失效
        self._execute(
            "UPDATE trip SET share_token = %s WHERE trip_id = %s AND deleted_at IS NULL",
            (token, trip_id),
        )

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------
    def _fetch_one(self, sql: str, params: tuple) -> TripRecord | None:
        rows = self._fetch_all(sql, params)
        return rows[0] if rows else None

    def _fetch_all(self, sql: str, params: tuple) -> list[TripRecord]:
        conn = self._connect()
        try:
            with conn.cursor() as cursor:
                cursor.execute(sql, params)
                return [TripRecord.from_row(row) for row in cursor.fetchall()]
        finally:
            conn.close()

    # 返回是否真的改到了行（软删要能区分「不存在」和「已删过」）
    def _execute(self, sql: str, params: tuple) -> bool:
        conn = self._connect()
        try:
            with conn.cursor() as cursor:
                return cursor.execute(sql, params) > 0
        finally:
            conn.close()


def create_trip_store() -> TripStore:
    """按配置挑后端：能连上 MySQL 就用 MySQL，否则退内存并告警。"""
    settings = get_settings()
    if not settings.db_enabled:
        logger.warning("DB_ENABLED=false，行程只存在内存里（重启即丢，仅适合本地）")
        return MemoryTripStore()
    try:
        return MySQLTripStore()
    except Exception as exc:  # noqa: BLE001 - 无库时应可降级开发
        logger.warning("MySQL 不可用，行程只存在内存里: %s", exc)
        return MemoryTripStore()
