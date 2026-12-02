"""「我的行程」接口测试：保存 / 列表 / 读取 / 删除 / 越权。

用内存 store + FakePlanner，不联网、不碰 MySQL。
身份由签名 cookie 提供，所以这里同时验证「换个人就读不到」。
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
from app.infra.identity import COOKIE_NAME, sign  # noqa: E402
from app.services.trip_service import TripService, get_trip_service  # noqa: E402
from tests.support import FakePlanner, make_request  # noqa: E402


def make_service() -> TripService:
    return TripService(
        planner=FakePlanner(),
        cache=MemoryCache(),
        store=MemoryTripStore(),
        rate_limit_per_minute=100,
    )


def bind(client_service: TripService) -> None:
    app.dependency_overrides[get_trip_service] = lambda: client_service


def create_trip(client: TestClient) -> str:
    response = client.post(
        "/api/v1/trips", json=make_request().model_dump(mode="json")
    )
    assert response.status_code == 200, response.text
    return response.json()["trip_id"]


def test_save_requires_existing_snapshot():
    service = make_service()
    bind(service)
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/trips/trip_missing/save")
        assert response.status_code == 404
        assert response.json()["detail"]["code"] == "TRIP_NOT_FOUND"
    finally:
        app.dependency_overrides.clear()


def test_save_list_get_delete_flow():
    service = make_service()
    bind(service)
    try:
        with TestClient(app) as client:
            trip_id = create_trip(client)
            original_total = client.get(
                f"/api/v1/trips/{trip_id}"
            ).status_code  # 未保存前不可读
            assert original_total == 404

            saved = client.post(f"/api/v1/trips/{trip_id}/save")
            assert saved.status_code == 200
            assert saved.json()["saved"] is True

            listed = client.get("/api/v1/me/trips")
            assert listed.status_code == 200
            assert listed.json()["count"] == 1
            item = listed.json()["trips"][0]
            assert item["trip_id"] == trip_id
            assert item["travel_days"] == 2
            assert item["total"] > 0
            assert item["data_version"]

            detail = client.get(f"/api/v1/trips/{trip_id}")
            assert detail.status_code == 200
            assert detail.json()["data"]["budget"]["total"] == item["total"]

            deleted = client.delete(f"/api/v1/trips/{trip_id}")
            assert deleted.status_code == 200
            assert client.get(f"/api/v1/trips/{trip_id}").status_code == 404
            assert client.get("/api/v1/me/trips").json()["count"] == 0
    finally:
        app.dependency_overrides.clear()


def test_another_identity_cannot_read_saved_trip():
    service = make_service()
    bind(service)
    owner = TestClient(app)
    stranger = TestClient(app)
    try:
        with owner, stranger:
            trip_id = create_trip(owner)
            assert owner.post(f"/api/v1/trips/{trip_id}/save").status_code == 200

            # 换一个浏览器（没有 cookie）就是另一个身份
            assert stranger.get(f"/api/v1/trips/{trip_id}").status_code == 404
            assert stranger.get("/api/v1/me/trips").json()["count"] == 0
            assert stranger.delete(f"/api/v1/trips/{trip_id}").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_forged_cookie_is_ignored():
    service = make_service()
    bind(service)
    try:
        with TestClient(app) as client:
            trip_id = create_trip(client)
            client.post(f"/api/v1/trips/{trip_id}/save")

            # 伪造一个 uid + 假签名：验签失败，应当被当成新身份
            client.cookies.set(COOKIE_NAME, sign("a" * 32).split(".")[0] + ".0" * 32)
            assert client.get(f"/api/v1/trips/{trip_id}").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_recalculate_updates_saved_copy():
    service = make_service()
    bind(service)
    try:
        with TestClient(app) as client:
            trip_id = create_trip(client)
            client.post(f"/api/v1/trips/{trip_id}/save")
            before = client.get(f"/api/v1/trips/{trip_id}").json()["data"]

            # 删掉第一天的第一个景点后重算
            plan = {
                "days": [
                    {
                        "date": day["date"],
                        "attraction_ids": [item["id"] for item in day["attractions"]],
                        "hotel_id": (day.get("hotel") or {}).get("id"),
                        "meals": [
                            {"type": meal["type"], "restaurant_id": meal["restaurant_id"]}
                            for meal in day["meals"]
                        ],
                        "transport_mode": day["transport_mode"],
                        "theme": day["theme"],
                    }
                    for day in before["days"]
                ]
            }
            removed = before["days"][0]["attractions"][0]
            plan["days"][0]["attraction_ids"] = plan["days"][0]["attraction_ids"][1:]

            recalculated = client.post(
                f"/api/v1/trips/{trip_id}/recalculate", json={"plan": plan}
            )
            assert recalculated.status_code == 200, recalculated.text

            after = client.get(f"/api/v1/trips/{trip_id}").json()["data"]
            assert after["budget"]["total"] == before["budget"]["total"] - removed["ticket_price"]
    finally:
        app.dependency_overrides.clear()
