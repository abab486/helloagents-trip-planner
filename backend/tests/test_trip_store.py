"""存储层契约测试：同一组断言跑两遍（内存 / MySQL）。

MySQL 不可用时整组跳过，CI 里不需要数据库；
本地有库时会真的建表、写行、删行，用 `test` 前缀的 trip_id 并自己清理。
"""

from __future__ import annotations

import json

import pytest

from app.db.trip_store import MemoryTripStore, MySQLTripStore, TripRecord


def make_record(trip_id: str = "test_trip_1", owner: str = "a" * 32, **overrides) -> TripRecord:
    payload = {
        "trip_id": trip_id,
        "owner_uid": owner,
        "request_json": json.dumps(
            {
                "city": "镇江",
                "start_date": "2026-12-12",
                "end_date": "2026-12-13",
                "travel_days": 2,
                "budget_limit": 800,
            },
            ensure_ascii=False,
        ),
        "facts_json": json.dumps({"city": "镇江", "data_version": "2026-12-02"}, ensure_ascii=False),
        "plan_json": json.dumps({"days": []}),
        "result_json": json.dumps({"budget": {"total": 500, "over_budget": 0}}),
        "data_version": "2026-12-02",
    }
    payload.update(overrides)
    return TripRecord(**payload)


@pytest.fixture(params=["memory", "mysql"])
def store(request):
    if request.param == "memory":
        yield MemoryTripStore()
        return
    try:
        mysql = MySQLTripStore()
        # 注意：pymysql 的 execute 会对 SQL 做 %-格式化，`LIKE 'test%'` 会被当占位符，
        # 所以这里把模式作为参数传进去
        mysql._execute("DELETE FROM trip WHERE trip_id LIKE %s", ("test%",))
    except Exception as exc:  # noqa: BLE001 - 没装库就跳过
        pytest.skip(f"MySQL 不可用：{exc}")
    yield mysql
    mysql._execute("DELETE FROM trip WHERE trip_id LIKE %s", ("test%",))


def test_save_then_get(store):
    store.save(make_record())
    loaded = store.get("test_trip_1")
    assert loaded is not None
    assert loaded.owner_uid == "a" * 32
    assert loaded.data_version == "2026-12-02"
    assert json.loads(loaded.result_json)["budget"]["total"] == 500


def test_get_missing_returns_none(store):
    assert store.get("test_not_exist") is None


def test_save_is_upsert(store):
    store.save(make_record())
    store.save(make_record(result_json=json.dumps({"budget": {"total": 600}})))
    loaded = store.get("test_trip_1")
    assert json.loads(loaded.result_json)["budget"]["total"] == 600
    assert len(store.list_by_owner("a" * 32)) == 1


def test_list_by_owner_is_isolated(store):
    store.save(make_record(trip_id="test_trip_a", owner="a" * 32))
    store.save(make_record(trip_id="test_trip_b", owner="b" * 32))
    assert [item.trip_id for item in store.list_by_owner("a" * 32)] == ["test_trip_a"]
    assert [item.trip_id for item in store.list_by_owner("b" * 32)] == ["test_trip_b"]


def test_list_respects_limit(store):
    for index in range(3):
        store.save(make_record(trip_id=f"test_trip_{index}"))
    assert len(store.list_by_owner("a" * 32, limit=2)) == 2


def test_soft_delete_hides_row(store):
    store.save(make_record())
    assert store.soft_delete("test_trip_1") is True
    assert store.get("test_trip_1") is None
    assert store.list_by_owner("a" * 32) == []
    # 再删一次：行已经删过了，不能报成功
    assert store.soft_delete("test_trip_1") is False


def test_update_result_persists(store):
    store.save(make_record())
    store.update_result("test_trip_1", json.dumps({"days": [1]}), json.dumps({"budget": {"total": 777}}))
    loaded = store.get("test_trip_1")
    assert json.loads(loaded.result_json)["budget"]["total"] == 777
    assert json.loads(loaded.plan_json) == {"days": [1]}


def test_share_token_lookup(store):
    store.save(make_record())
    store.set_share_token("test_trip_1", "tok_abc")
    assert store.get_by_share_token("tok_abc").trip_id == "test_trip_1"
    assert store.get_by_share_token("tok_missing") is None
    assert store.get_by_share_token("") is None
