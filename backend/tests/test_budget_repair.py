"""预算修复（D7）单测：杠杆顺序、只降不升、必去保护、压不下去时的差额。

用真实 CSV 数据（价格是真的），但手工构造计划，这样每个用例只测一个杠杆。
"""

from __future__ import annotations

from app.dag.repair import repair_plan
from app.dag.walking_skeleton import budget_plan, validate_plan
from app.data.loader import load_facts
from app.domain.models import (
    DayPlanDraft,
    MealChoice,
    PlanDraft,
    TripRequest,
)
from tests.support import make_plan, make_request


def one_day_plan(
    attraction_ids: list[str],
    *,
    hotel_id: str | None = None,
    meals: list[tuple[str, str]] | None = None,
) -> PlanDraft:
    meals = meals or [("breakfast", "R004"), ("lunch", "R002"), ("dinner", "R008")]
    return PlanDraft(
        days=[
            DayPlanDraft(
                date="2026-11-01",
                attraction_ids=attraction_ids,
                hotel_id=hotel_id,
                meals=[MealChoice(type=kind, restaurant_id=rid) for kind, rid in meals],
                transport_mode="公共交通",
                theme="历史文化",
            )
        ]
    )


def one_day_request(budget: int, **overrides) -> TripRequest:
    values = dict(
        city="镇江",
        start_date="2026-11-01",
        end_date="2026-11-01",
        travel_days=1,
        transportation="公共交通",
        accommodation="经济型酒店",
        preferences=["历史文化"],
        budget_limit=budget,
    )
    values.update(overrides)
    return TripRequest(**values)


# ---------------------------------------------------------------------------
# 不该动的时候不动
# ---------------------------------------------------------------------------
def test_no_repair_when_within_budget():
    request = make_request(days=2, budget=900)
    facts = load_facts(request.start_date, 2)
    plan = make_plan(request, hotel_id="H002")

    repaired, report = repair_plan(plan, facts, request)

    assert report.applied is False
    assert report.before == report.after
    assert repaired == plan


def test_no_repair_when_flag_is_off():
    request = one_day_request(200, budget_repair=False)
    facts = load_facts(request.start_date, 1)
    plan = one_day_plan(["A001", "A007"])

    repaired, report = repair_plan(plan, facts, request)

    assert report.applied is False
    assert repaired == plan
    assert budget_plan(repaired, facts, request).over_budget > 0


def test_no_repair_when_budget_is_unlimited():
    request = one_day_request(0)  # 0 表示不限
    facts = load_facts(request.start_date, 1)
    plan = one_day_plan(["A001", "A007"])

    _, report = repair_plan(plan, facts, request)
    assert report.applied is False


# ---------------------------------------------------------------------------
# 杠杆 1：酒店降档
# ---------------------------------------------------------------------------
def test_hotel_is_downgraded_first():
    request = make_request(days=2, budget=1000)
    facts = load_facts(request.start_date, 2)
    plan = make_plan(request, hotel_id="H006")  # 豪华型 600，必然超
    assert budget_plan(plan, facts, request).over_budget > 0

    repaired, report = repair_plan(plan, facts, request)

    assert report.applied is True
    assert report.steps[0].lever == "hotel"
    assert report.after <= 1000
    assert budget_plan(repaired, facts, request).over_budget == 0
    # 换到了更便宜的酒店，且同区优先（H006 在京口区，H002 也在京口区）
    assert repaired.days[0].hotel_id != "H006"
    new_hotel = facts.hotel_by_id(repaired.days[0].hotel_id)
    assert new_hotel.price_per_night < 600


# ---------------------------------------------------------------------------
# 杠杆 3：去非必去景点
# ---------------------------------------------------------------------------
def test_drops_non_must_see_attraction_to_fit():
    # A007 南山（30 元，非必去）是唯一可去掉的
    request = one_day_request(210)
    facts = load_facts(request.start_date, 1)
    plan = one_day_plan(["A001", "A007"])
    assert budget_plan(plan, facts, request).over_budget > 0

    repaired, report = repair_plan(plan, facts, request)

    assert report.applied is True
    assert any(step.lever == "attraction" for step in report.steps)
    assert report.after <= 210
    assert "A007" not in repaired.days[0].attraction_ids
    # 必去的 A001 不能被删
    assert "A001" in repaired.days[0].attraction_ids
    # 修完仍然合法
    assert validate_plan(repaired, facts, request).passed is True


def test_must_see_attraction_is_never_dropped():
    # 两个景点都是必去，压不下去只能如实报差额
    request = one_day_request(150)
    facts = load_facts(request.start_date, 1)
    plan = one_day_plan(["A001", "A002"])

    repaired, report = repair_plan(plan, facts, request)

    assert "A001" in repaired.days[0].attraction_ids
    assert "A002" in repaired.days[0].attraction_ids
    assert report.gap > 0
    assert report.gap == max(report.after - 150, 0)


def test_each_day_keeps_at_least_one_attraction():
    request = one_day_request(100)  # 压不下去
    facts = load_facts(request.start_date, 1)
    plan = one_day_plan(["A001", "A007"])

    repaired, _ = repair_plan(plan, facts, request)

    assert len(repaired.days[0].attraction_ids) >= 1


# ---------------------------------------------------------------------------
# 通用不变量
# ---------------------------------------------------------------------------
def test_repair_never_increases_total():
    request = make_request(days=2, budget=700)
    facts = load_facts(request.start_date, 2)
    plan = make_plan(request, hotel_id="H006")

    repaired, report = repair_plan(plan, facts, request)

    assert report.after <= report.before
    assert budget_plan(repaired, facts, request).total == report.after


def test_saved_sum_matches_before_minus_after():
    request = make_request(days=2, budget=700)
    facts = load_facts(request.start_date, 2)
    plan = make_plan(request, hotel_id="H006")

    _, report = repair_plan(plan, facts, request)

    assert report.before - report.after == sum(step.saved for step in report.steps)


def test_repair_is_deterministic():
    request = make_request(days=2, budget=700)
    facts = load_facts(request.start_date, 2)
    plan = make_plan(request, hotel_id="H006")

    first_plan, first_report = repair_plan(plan, facts, request)
    second_plan, second_report = repair_plan(plan, facts, request)

    assert first_plan.model_dump() == second_plan.model_dump()
    assert first_report.model_dump() == second_report.model_dump()


def test_repaired_plan_stays_valid_and_budget_balanced():
    request = make_request(days=2, budget=700)
    facts = load_facts(request.start_date, 2)
    plan = make_plan(request, hotel_id="H006")

    repaired, _ = repair_plan(plan, facts, request)
    report = budget_plan(repaired, facts, request)

    assert validate_plan(repaired, facts, request).passed is True
    assert report.total == sum(line.amount for line in report.lines)


# ---------------------------------------------------------------------------
# 地理合理性：不许为了省钱把别的区的店排进来
# ---------------------------------------------------------------------------
def test_restaurant_swap_never_crosses_area():
    """当天在润州区，午餐故意放了句容的店。

    别的区有更便宜的午餐（大华面馆 20 元），但不能换——
    换过去就变成「在市区玩、去句容吃午饭」。
    """
    request = one_day_request(200)
    facts = load_facts(request.start_date, 1)
    plan = one_day_plan(
        ["A001", "A002"],
        meals=[("breakfast", "R004"), ("lunch", "R009"), ("dinner", "R005")],
    )

    repaired, _ = repair_plan(plan, facts, request)

    lunch = next(meal for meal in repaired.days[0].meals if meal.type == "lunch")
    assert lunch.restaurant_id == "R009", "不许跨区换餐厅"


def test_hotel_swap_never_crosses_area():
    """住句容的酒店时，只有句容有更便宜的才换；别的区再便宜也不换。"""
    request = make_request(days=2, budget=600)  # 必然超预算，逼出所有杠杆
    facts = load_facts(request.start_date, 2)
    plan = make_plan(request, hotel_id="H010")  # 句容，400 元/晚

    repaired, _ = repair_plan(plan, facts, request)

    hotel_id = repaired.days[0].hotel_id
    if hotel_id != "H010":
        assert facts.hotel_by_id(hotel_id).area == "句容市", "不许跨区换酒店"


def test_free_attractions_are_never_dropped():
    """删掉 0 元景点省不到钱，只会让行程变薄——不算修复。"""
    request = one_day_request(100)  # 无论怎么修都到不了
    facts = load_facts(request.start_date, 1)
    plan = one_day_plan(["A001", "A007", "A011"])  # A011 梦溪园免费

    repaired, report = repair_plan(plan, facts, request)

    assert "A011" in repaired.days[0].attraction_ids
    assert all(step.saved > 0 for step in report.steps)


def test_same_day_meals_avoid_the_same_restaurant():
    """省钱不等于让午饭晚饭都进同一家店。

    构造的是京口区的一天：午餐永安鱼庄 98 元，晚餐宴春酒楼 80 元。
    两个餐型最便宜的同区替补都是宴春酒楼——如果只按价格选，午餐会换成它，
    结果午饭晚饭同一家店。
    """
    request = one_day_request(220)
    facts = load_facts(request.start_date, 1)
    plan = one_day_plan(
        ["A005", "A006"],  # 京口区
        meals=[("breakfast", "R002"), ("lunch", "R006"), ("dinner", "R001")],
    )

    repaired, _ = repair_plan(plan, facts, request)

    lunch = next(meal for meal in repaired.days[0].meals if meal.type == "lunch")
    dinner = next(meal for meal in repaired.days[0].meals if meal.type == "dinner")
    assert lunch.restaurant_id != dinner.restaurant_id, "午饭晚饭不能是同一家"


def test_same_day_does_not_repeat_after_multiple_swaps():
    """连续换两餐时，第二餐不能换到第一餐刚换成的店。

    第一版修复器在改动前只算一次「已用过的店」，于是早饭和午饭都成了大华面馆。
    """
    request = one_day_request(150)
    facts = load_facts(request.start_date, 1)
    # 早饭、午饭都在润州区 25 元，同区最便宜的是大华面馆 20 元
    plan = one_day_plan(
        ["A001", "A002"],
        meals=[("breakfast", "R004"), ("lunch", "R003"), ("dinner", "R005")],
    )

    repaired, _ = repair_plan(plan, facts, request)

    used = [meal.restaurant_id for meal in repaired.days[0].meals]
    assert len(set(used)) == len(used), f"同一天重复选了同一家店: {used}"


# ---------------------------------------------------------------------------
# 接口层：报告与 Trace 都要能看到修复
# ---------------------------------------------------------------------------
import os  # noqa: E402

os.environ.setdefault("AMAP_API_KEY", "test-amap-key")
os.environ.setdefault("LLM_API_KEY", "test-llm-key")
os.environ.setdefault("LLM_BASE_URL", "https://example.invalid/v1")
os.environ.setdefault("LLM_MODEL_ID", "fake-model")

from fastapi.testclient import TestClient  # noqa: E402

from app.api.main import app  # noqa: E402
from app.db.trip_store import MemoryTripStore  # noqa: E402
from app.infra.cache import MemoryCache  # noqa: E402
from app.services.trip_service import TripService, get_trip_service  # noqa: E402
from tests.support import FakePlanner  # noqa: E402


def _client_with(planner) -> TestClient:
    service = TripService(
        planner=planner,
        cache=MemoryCache(),
        store=MemoryTripStore(),
        rate_limit_per_minute=100,
    )
    app.dependency_overrides[get_trip_service] = lambda: service
    return TestClient(app)


class _PriceyPlanner(FakePlanner):
    """故意给一份「午晚餐都点贵菜」的方案，好让修复有降档空间。"""

    def plan(self, request, facts):
        result = super().plan(request, facts)
        plan = result.plan.model_copy(deep=True)
        for day in plan.days:
            day.meals = [
                MealChoice(type="breakfast", restaurant_id="R002"),
                MealChoice(type="lunch", restaurant_id="R007"),  # 193 元
                MealChoice(type="dinner", restaurant_id="R005"),  # 90 元
            ]
        result.plan = plan
        return result


def test_api_fits_budget_and_reports_repair():
    client = _client_with(_PriceyPlanner())
    try:
        with client:
            response = client.post(
                "/api/v1/trips", json=make_request(days=2, budget=860).model_dump(mode="json")
            )
    finally:
        app.dependency_overrides.clear()

    body = response.json()
    data = body["data"]
    assert response.status_code == 200
    assert data["repair"]["applied"] is True
    assert data["repair"]["before"] > data["repair"]["after"]
    assert data["budget"]["total"] <= 860
    assert data["budget"]["over_budget"] == 0
    assert data["budget"]["total"] == sum(line["amount"] for line in data["budget"]["lines"])
    # Trace 里要能看到这一层，否则「省了多少」无从解释
    assert "budget_repair" in [event["node_id"] for event in data["trace"]]
    assert "压到" in body["message"]


def test_api_reports_gap_honestly_when_nothing_left_to_cut():
    """假规划器的方案已经是最省的组合：模拟真实情况——压不下去就报差额。"""
    client = _client_with(FakePlanner())
    try:
        with client:
            response = client.post(
                "/api/v1/trips", json=make_request(days=2, budget=800).model_dump(mode="json")
            )
    finally:
        app.dependency_overrides.clear()

    data = response.json()["data"]
    assert data["repair"]["applied"] is False
    assert data["budget"]["over_budget"] > 0
    assert data["repair"]["gap"] == data["budget"]["over_budget"]


def test_api_flag_off_keeps_original_over_budget():
    client = _client_with(_PriceyPlanner())
    try:
        with client:
            response = client.post(
                "/api/v1/trips",
                json=make_request(days=2, budget=860, budget_repair=False).model_dump(mode="json"),
            )
    finally:
        app.dependency_overrides.clear()

    data = response.json()["data"]
    assert data["repair"]["applied"] is False
    assert data["budget"]["over_budget"] > 0
