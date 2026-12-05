"""导出测试：ICS 的字节折行与事件不重叠、CSV 的 BOM/CRLF、接口的鉴权。

ICS 是唯一「给外部软件吃」的产物，所以这里的断言偏形式：
行长度按字节算、换行只能是 CRLF、中文不能被切成半个字符。
"""

from __future__ import annotations

import csv
import io
import os
import re
from datetime import datetime, timezone

os.environ.setdefault("AMAP_API_KEY", "test-amap-key")
os.environ.setdefault("LLM_API_KEY", "test-llm-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")
os.environ.setdefault("LLM_MODEL_ID", "fake-model")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.api.main import app  # noqa: E402
from app.dag.walking_skeleton import run_walking_skeleton  # noqa: E402
from app.db.trip_store import MemoryTripStore  # noqa: E402
from app.infra.cache import MemoryCache  # noqa: E402
from app.services.export_csv import BOM, build_csv  # noqa: E402
from app.services.export_ics import build_ics, escape_text, fold_line, schedule_day  # noqa: E402
from app.services.trip_service import TripService, get_trip_service  # noqa: E402
from tests.support import FakePlanner, make_request  # noqa: E402

STAMP = datetime(2026, 12, 5, 3, 0, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def two_day():
    return run_walking_skeleton(make_request(days=2, budget=900))


@pytest.fixture(scope="module")
def one_day():
    return run_walking_skeleton(
        make_request(days=1, budget=400, start="2026-11-01", end="2026-11-01")
    )


# ---------------------------------------------------------------------------
# 折行：按字节、不切多字节
# ---------------------------------------------------------------------------
def test_short_line_is_not_folded():
    assert fold_line("SUMMARY:金山寺") == "SUMMARY:金山寺"


def test_folding_respects_75_octets():
    line = "DESCRIPTION:" + "这是一段很长的中文描述，" * 8
    folded = fold_line(line)
    for physical in folded.split("\r\n"):
        assert len(physical.encode("utf-8")) <= 75
    # 续行以单个空格开头
    for physical in folded.split("\r\n")[1:]:
        assert physical.startswith(" ")


def test_folding_never_splits_a_multibyte_character():
    line = "SUMMARY:" + "镇江金山寺" * 30
    folded = fold_line(line)
    # 能解码且没有替换字符，说明没切在字节中间
    assert "\ufffd" not in folded
    assert "".join(part[1:] if i else part for i, part in enumerate(folded.split("\r\n"))) == line


def test_escape_text_handles_rfc_special_chars():
    assert escape_text("a,b;c\\d") == "a\\,b\\;c\\\\d"
    assert escape_text("第一行\n第二行") == "第一行\\n第二行"


# ---------------------------------------------------------------------------
# 日历结构
# ---------------------------------------------------------------------------
def test_ics_has_calendar_skeleton_and_crlf(two_day):
    text = build_ics(two_day, dtstamp=STAMP, trip_id="trip_test")
    assert text.startswith("BEGIN:VCALENDAR\r\n")
    assert text.endswith("END:VCALENDAR\r\n")
    assert "TZID:Asia/Shanghai" in text
    assert "BEGIN:VTIMEZONE" in text
    assert text.count("BEGIN:VEVENT") == text.count("END:VEVENT")
    # 不能有裸 LF：日历解析器对行尾很挑
    assert text.count("\n") == text.count("\r\n")


def test_ics_times_are_local_with_tzid(two_day):
    text = build_ics(two_day, dtstamp=STAMP, trip_id="trip_test")
    starts = re.findall(r"DTSTART;TZID=Asia/Shanghai:(\d{8}T\d{6})", text)
    assert starts, "至少要有一个带时区的事件"
    for value in starts:
        datetime.strptime(value, "%Y%m%dT%H%M%S")


def test_ics_event_count_matches_plan(two_day):
    text = build_ics(two_day, dtstamp=STAMP, trip_id="trip_test")
    meals = sum(len(day.meals) for day in two_day.days)
    attractions = sum(len(day.attractions) for day in two_day.days)
    hotels = 1  # 2 天 = 1 晚
    assert text.count("BEGIN:VEVENT") == meals + attractions + hotels


def test_one_day_trip_has_no_hotel_event(one_day):
    text = build_ics(one_day, dtstamp=STAMP, trip_id="trip_test")
    assert "入住" not in text
    meals = sum(len(day.meals) for day in one_day.days)
    attractions = sum(len(day.attractions) for day in one_day.days)
    assert text.count("BEGIN:VEVENT") == meals + attractions


def test_ics_uids_are_unique(two_day):
    text = build_ics(two_day, dtstamp=STAMP, trip_id="trip_test")
    uids = re.findall(r"UID:(.+)", text)
    assert len(uids) == len(set(uids))


def test_events_do_not_overlap_within_a_day(two_day):
    for day in two_day.days:
        events = schedule_day(day)
        events.sort(key=lambda item: item.start)
        for previous, current in zip(events, events[1:]):
            assert current.start >= previous.end, (
                f"{day.date} {previous.summary} 与 {current.summary} 重叠"
            )


def test_ics_mentions_suggested_time_disclaimer(two_day):
    text = build_ics(two_day, dtstamp=STAMP, trip_id="trip_test")
    assert "时间为建议时段" in text


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------
def test_csv_has_bom_and_crlf(two_day):
    exported = build_csv(two_day, trip_id="trip_test")
    assert exported.content.startswith(BOM.encode("utf-8"))
    text = exported.content.decode("utf-8-sig")
    assert text.count("\n") == text.count("\r\n")


def test_csv_totals_match_budget(two_day):
    exported = build_csv(two_day)
    rows = list(csv.reader(io.StringIO(exported.content.decode("utf-8-sig"))))
    flat = [row for row in rows if row]
    total_rows = [row for row in flat if row[0] == "总计"]
    assert total_rows and int(total_rows[0][2]) == two_day.budget.total
    # 每条明细都在：类别列必须是四类之一
    categories = {"景点门票", "住宿", "餐饮", "市内交通"}
    detail_rows = [row for row in flat if len(row) >= 5 and row[0] in categories and row[1] not in ("小计",)]
    assert len(detail_rows) == len(two_day.budget.lines)


def test_csv_shows_over_budget_line_when_over():
    result = run_walking_skeleton(make_request(days=1, budget=150, start="2026-11-01", end="2026-11-01"))
    exported = build_csv(result)
    text = exported.content.decode("utf-8-sig")
    assert "超出预算" in text


# ---------------------------------------------------------------------------
# 接口
# ---------------------------------------------------------------------------
def _service() -> TripService:
    return TripService(
        planner=FakePlanner(),
        cache=MemoryCache(),
        store=MemoryTripStore(),
        rate_limit_per_minute=100,
    )


def _saved_trip(client: TestClient) -> str:
    trip_id = client.post(
        "/api/v1/trips", json=make_request().model_dump(mode="json")
    ).json()["trip_id"]
    assert client.post(f"/api/v1/trips/{trip_id}/save").status_code == 200
    return trip_id


@pytest.fixture()
def service():
    service = _service()
    app.dependency_overrides[get_trip_service] = lambda: service
    yield service
    app.dependency_overrides.clear()


def test_export_ics_endpoint(service):
    with TestClient(app) as client:
        trip_id = _saved_trip(client)
        response = client.get(f"/api/v1/trips/{trip_id}/export.ics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/calendar")
    disposition = response.headers["content-disposition"]
    assert "filename*=UTF-8''" in disposition
    assert response.text.startswith("BEGIN:VCALENDAR")


def test_export_csv_endpoint(service):
    with TestClient(app) as client:
        trip_id = _saved_trip(client)
        response = client.get(f"/api/v1/trips/{trip_id}/export.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert response.content.startswith(BOM.encode("utf-8"))


def test_export_works_with_share_token(service):
    with TestClient(app) as owner:
        trip_id = _saved_trip(owner)
        token = owner.post(f"/api/v1/trips/{trip_id}/share").json()["share_token"]
    # 访客没有 cookie，只带令牌也能导出
    with TestClient(app) as visitor:
        response = visitor.get(
            f"/api/v1/trips/{trip_id}/export.ics", params={"token": token}
        )
    assert response.status_code == 200


def test_export_rejects_stranger_and_wrong_token(service):
    with TestClient(app) as owner:
        trip_id = _saved_trip(owner)
    with TestClient(app) as stranger:
        assert stranger.get(f"/api/v1/trips/{trip_id}/export.ics").status_code == 404
        assert (
            stranger.get(
                f"/api/v1/trips/{trip_id}/export.csv", params={"token": "deadbeef"}
            ).status_code
            == 404
        )
