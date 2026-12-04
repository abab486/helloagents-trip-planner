"""只读分享：令牌生成 / 公开读取 / 撤销 / 视图裁剪。

关键安全断言：
    - 令牌必须属于这条行程，不能被拿到别的 trip_id 上复用；
    - 撤销后旧链接立刻失效；
    - 分享视图里不能出现 trace（内部成本）和 free_text_input（可能含个人信息）。
"""

from __future__ import annotations

import os

os.environ.setdefault("AMAP_API_KEY", "test-amap-key")
os.environ.setdefault("LLM_API_KEY", "test-llm-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")
os.environ.setdefault("LLM_MODEL_ID", "fake-model")

from fastapi.testclient import TestClient  # noqa: E402

from app.api.main import app  # noqa: E402
from app.db.trip_store import MemoryTripStore  # noqa: E402
from app.infra.cache import MemoryCache  # noqa: E402
from app.services.trip_service import TripService, get_trip_service  # noqa: E402
from tests.support import FakePlanner, make_request  # noqa: E402


def make_service() -> TripService:
    return TripService(
        planner=FakePlanner(),
        cache=MemoryCache(),
        store=MemoryTripStore(),
        rate_limit_per_minute=100,
    )


def bind(service: TripService) -> None:
    app.dependency_overrides[get_trip_service] = lambda: service


def create_saved_trip(client: TestClient, free_text: str = "") -> str:
    payload = make_request().model_dump(mode="json")
    payload["free_text_input"] = free_text
    trip_id = client.post("/api/v1/trips", json=payload).json()["trip_id"]
    assert client.post(f"/api/v1/trips/{trip_id}/save").status_code == 200
    return trip_id


def test_share_link_can_be_read_publicly():
    service = make_service()
    bind(service)
    try:
        with TestClient(app) as owner:
            trip_id = create_saved_trip(owner)
            created = owner.post(f"/api/v1/trips/{trip_id}/share")
            assert created.status_code == 200
            token = created.json()["share_token"]
            assert len(token) == 32
            assert created.json()["share_path"] == f"/t/{trip_id}?token={token}"

            # 换一个完全没登录过的新客户端（无 cookie）也能读
            with TestClient(app) as visitor:
                response = visitor.get(f"/api/v1/shared/trips/{trip_id}?token={token}")
            assert response.status_code == 200
            body = response.json()
            assert body["trip_id"] == trip_id
            assert body["data"]["days"]
            assert body["data"]["budget"]["total"] > 0
    finally:
        app.dependency_overrides.clear()


def test_share_view_drops_trace_and_free_text():
    service = make_service()
    bind(service)
    try:
        with TestClient(app) as owner:
            trip_id = create_saved_trip(owner, free_text="带爸妈，别太累，预算一千以内")
            token = owner.post(f"/api/v1/trips/{trip_id}/share").json()["share_token"]
            data = owner.get(f"/api/v1/shared/trips/{trip_id}?token={token}").json()["data"]

        # trace 里有节点耗时与 token 消耗，不该给外人看
        assert data["trace"] == []
        # 用户填的自由文本可能含个人信息
        assert data["request"]["free_text_input"] == ""
        # 但行程本身要完整
        assert len(data["days"]) == 2
        assert data["budget"]["lines"]
    finally:
        app.dependency_overrides.clear()


def test_share_link_is_stable_across_calls():
    service = make_service()
    bind(service)
    try:
        with TestClient(app) as owner:
            trip_id = create_saved_trip(owner)
            first = owner.post(f"/api/v1/trips/{trip_id}/share").json()["share_token"]
            second = owner.post(f"/api/v1/trips/{trip_id}/share").json()["share_token"]
        # 重复点「分享」不能让已经发出去的链接失效
        assert first == second
    finally:
        app.dependency_overrides.clear()


def test_revoke_invalidates_old_link():
    service = make_service()
    bind(service)
    try:
        with TestClient(app) as owner:
            trip_id = create_saved_trip(owner)
            token = owner.post(f"/api/v1/trips/{trip_id}/share").json()["share_token"]
            assert owner.get(f"/api/v1/shared/trips/{trip_id}?token={token}").status_code == 200

            assert owner.delete(f"/api/v1/trips/{trip_id}/share").status_code == 200
            assert owner.get(f"/api/v1/shared/trips/{trip_id}?token={token}").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_token_bound_to_its_own_trip():
    service = make_service()
    bind(service)
    try:
        with TestClient(app) as owner:
            first_id = create_saved_trip(owner)
            second_payload = make_request(start="2026-11-10").model_dump(mode="json")
            second_id = owner.post("/api/v1/trips", json=second_payload).json()["trip_id"]
            owner.post(f"/api/v1/trips/{second_id}/save")

            token = owner.post(f"/api/v1/trips/{first_id}/share").json()["share_token"]
            # 拿 A 的令牌去读 B：必须失败，否则令牌就成了「任意行程通行证」
            assert owner.get(f"/api/v1/shared/trips/{second_id}?token={token}").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_missing_or_wrong_token_is_rejected():
    service = make_service()
    bind(service)
    try:
        with TestClient(app) as owner:
            trip_id = create_saved_trip(owner)
            assert owner.get(f"/api/v1/shared/trips/{trip_id}").status_code == 422
            assert owner.get(f"/api/v1/shared/trips/{trip_id}?token=deadbeef").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_stranger_cannot_create_share_link():
    service = make_service()
    bind(service)
    owner = TestClient(app)
    stranger = TestClient(app)
    try:
        with owner, stranger:
            trip_id = create_saved_trip(owner)
            assert stranger.post(f"/api/v1/trips/{trip_id}/share").status_code == 404
            assert stranger.delete(f"/api/v1/trips/{trip_id}/share").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_resave_keeps_existing_share_token():
    service = make_service()
    bind(service)
    try:
        with TestClient(app) as owner:
            trip_id = create_saved_trip(owner)
            token = owner.post(f"/api/v1/trips/{trip_id}/share").json()["share_token"]
            # 再保存一次（快照还在缓存里），不能把分享令牌冲掉
            assert owner.post(f"/api/v1/trips/{trip_id}/save").status_code == 200
            record = service.store.get(trip_id)
            assert record.share_token == token
    finally:
        app.dependency_overrides.clear()
