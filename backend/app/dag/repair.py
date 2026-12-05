"""预算内自动重排：确定性的降档修复器，不调 LLM。

为什么不用第二次 LLM 调用来「重排」：
    - 现在一次生成已经 13 秒 / 6.3k token，再来一轮会把延迟和成本都翻倍；
    - 降档是纯规则问题（换更便宜的同类项），模型不会比代码做得更稳；
    - 代码做的每一步都能写进 Trace，用户问「为什么便宜了 200」能答得出来。

三级杠杆，按破坏性从小到大：
    1. 换更便宜的酒店（同区优先）—— 只换一次，省最多；
    2. 逐餐换成同区更便宜的、且能提供该餐型的餐厅；
    3. 逐个去掉非必去景点（每天至少留 1 个），从门票最贵的开始；
    4. 全都做完还超，就如实返回差额，不硬凑。

设计上的两个硬约束：
    - **只降不升**：任何一步都不能让总额变高（换的候选必须更便宜）；
    - **不交付坏行程**：修完要重新校验，一旦不合法就退回原计划，宁可超预算。
"""

from __future__ import annotations

from ..domain.models import (
    Facts,
    PlanDraft,
    RepairReport,
    RepairStep,
    TripRequest,
)
from .context import NodeResult, TripContext
from .walking_skeleton import budget_plan, validate_plan

# 餐厅一次只换一顿：换全部会把「特色餐」全换成最便宜的面馆，
# 那样虽然省钱，但用户会觉得行程被降级了
MEAL_LABEL = {"breakfast": "早餐", "lunch": "午餐", "dinner": "晚餐"}


def _budget_limit(request: TripRequest) -> int | None:
    """0 和 None 都表示「不限预算」，见 BudgetReport 的注释。"""
    limit = request.budget_limit
    return limit if limit is not None and limit > 0 else None


def _nights(request: TripRequest) -> int:
    return max(request.travel_days - 1, 0)


def _total(plan: PlanDraft, facts: Facts, request: TripRequest) -> int:
    return budget_plan(plan, facts, request).total


# ---------------------------------------------------------------------------
# 杠杆 1：酒店降档（每晚只换一次）
# ---------------------------------------------------------------------------
def _downgrade_hotel(
    plan: PlanDraft, facts: Facts, request: TripRequest
) -> tuple[PlanDraft, list[RepairStep]]:
    nights = _nights(request)
    if nights <= 0:
        return plan, []

    current_ids = [day.hotel_id for day in plan.days if day.hotel_id]
    if not current_ids:
        return plan, []
    current = facts.hotel_by_id(current_ids[0])
    ceiling = current.price_per_night if current else 10**9

    candidates = [hotel for hotel in facts.hotels if hotel.price_per_night < ceiling]
    # 只在同区里换：换到别的区会毁掉「住得离景点近」这个隐含价值。
    # 这不是省钱最大化，而是「降档但不降体验」——跨区换酒店在句容/市区之间尤其荒谬。
    same_area = [hotel for hotel in candidates if current and hotel.area == current.area]
    if not same_area:
        return plan, []
    best = min(same_area, key=lambda hotel: (hotel.price_per_night, hotel.id))

    new_days = [day.model_copy(update={"hotel_id": best.id}) for day in plan.days]
    saved = max(ceiling - best.price_per_night, 0) * nights
    detail = (
        f"{current.name} → {best.name}（{best.price_per_night} 元/晚 × {nights} 晚）"
        if current
        else f"换成 {best.name}（{best.price_per_night} 元/晚）"
    )
    return (
        plan.model_copy(update={"days": new_days}),
        [RepairStep(lever="hotel", detail=detail, saved=saved)],
    )


# ---------------------------------------------------------------------------
# 杠杆 2：逐餐换便宜餐厅（每次只换一顿）
# ---------------------------------------------------------------------------
def _cheaper_meal_candidates(
    plan: PlanDraft, facts: Facts
) -> list[tuple[int, int, int, str, int]]:
    """列出所有「换成更便宜同餐型餐厅」的机会：金额降序。

    只在**这家店自己所在的区**里找替补。不做「换到景点所在区」的兜底：
    修复的职责是省钱，不是帮你搬家；顺手改地点会让用户觉得「怎么餐厅都变了」。
    """
    opportunities: list[tuple[int, int, int, str, int]] = []
    for day_index, day in enumerate(plan.days):
        # 同一天里尽量避免两餐进同一家店：省钱不应该换来「午饭晚饭都吃面」的体验
        used_ids = {meal.restaurant_id for meal in day.meals}
        for meal_index, meal in enumerate(day.meals):
            current = facts.restaurant_by_id(meal.restaurant_id)
            if current is None:
                continue
            pool = [
                item
                for item in facts.restaurants
                if item.serves(meal.type)
                and item.avg_price < current.avg_price
                and item.area == current.area
            ]
            # 只在当天还没用过的店里找；没有就放弃这一餐的降档。
            # 早期版本这里退回到「不重复也无所谓」，结果午饭晚饭都成了宴春酒楼。
            fresh = [item for item in pool if item.id not in used_ids]
            if not fresh:
                continue
            pool = fresh
            best = min(pool, key=lambda item: (item.avg_price, item.id))
            saved = current.avg_price - best.avg_price
            detail = (
                f"{day.date} {MEAL_LABEL.get(meal.type, meal.type)}："
                f"{current.name} → {best.name}（人均 {current.avg_price} → {best.avg_price} 元）"
            )
            opportunities.append((saved, day_index, meal_index, detail, best.id))
    opportunities.sort(key=lambda item: (-item[0], item[1], item[2]))
    return opportunities


# ---------------------------------------------------------------------------
# 杠杆 3：去掉非必去景点（从门票最贵的开始，每天至少留 1 个）
# ---------------------------------------------------------------------------
def _drop_attraction_candidate(
    plan: PlanDraft, facts: Facts, request: TripRequest
) -> tuple[int, int, str, int] | None:
    """找最值得去掉的一个景点，返回 (day_index, position, detail, saved)。"""
    best: tuple[int, int, str, int] | None = None
    for day_index, day in enumerate(plan.days):
        if len(day.attraction_ids) <= 1:
            continue  # 每天至少留一个，否则这天就空了
        for position, attraction_id in enumerate(day.attraction_ids):
            attraction = facts.attraction_by_id(attraction_id)
            if attraction is None:
                continue
            # 用户点名要去的、以及数据里标了必去的，都不能动
            if attraction.must_see or attraction_id in request.must_see_ids:
                continue
            saved = attraction.ticket_price
            # 免费景点删了也省不到钱，只会让行程变薄——这不是修复，是损失
            if saved <= 0:
                continue
            if best is None or saved > best[3]:
                detail = (
                    f"{day.date} 去掉 {attraction.name}"
                    f"（门票 {attraction.ticket_price} 元，非必去）"
                )
                best = (day_index, position, detail, saved)
    return best


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def repair_plan(
    plan: PlanDraft, facts: Facts, request: TripRequest
) -> tuple[PlanDraft, RepairReport]:
    """按杠杆顺序修，直到总额 ≤ 预算或杠杆用尽。返回 (新计划, 报告)。"""
    before = _total(plan, facts, request)
    limit = _budget_limit(request)
    # 没设预算、没超、或用户关掉了修复：什么都不做
    if limit is None or before <= limit or not request.budget_repair:
        return plan, RepairReport(applied=False, before=before, after=before)

    working = plan.model_copy(deep=True)
    steps: list[RepairStep] = []

    # 1) 酒店
    working, hotel_steps = _downgrade_hotel(working, facts, request)
    steps.extend(hotel_steps)
    if _total(working, facts, request) <= limit:
        return _finish(plan, working, before, steps, facts, request)

    # 2) 餐厅：按省钱金额从大到小，一顿一顿换，够了就停
    opportunities = _cheaper_meal_candidates(working, facts)
    for saved, day_index, meal_index, detail, restaurant_id in opportunities:
        if _total(working, facts, request) <= limit:
            break
        day = working.days[day_index]
        new_meals = list(day.meals)
        new_meals[meal_index] = day.meals[meal_index].model_copy(
            update={"restaurant_id": restaurant_id}
        )
        new_days = list(working.days)
        new_days[day_index] = day.model_copy(update={"meals": new_meals})
        working = working.model_copy(update={"days": new_days})
        steps.append(RepairStep(lever="restaurant", detail=detail, saved=saved))

    # 3) 景点：从最贵的非必去开始去，每天至少留一个
    while _total(working, facts, request) > limit:
        candidate = _drop_attraction_candidate(working, facts, request)
        if candidate is None:
            break
        day_index, position, detail, saved = candidate
        day = working.days[day_index]
        new_ids = [
            attraction_id
            for index, attraction_id in enumerate(day.attraction_ids)
            if index != position
        ]
        new_days = list(working.days)
        new_days[day_index] = day.model_copy(update={"attraction_ids": new_ids})
        working = working.model_copy(update={"days": new_days})
        steps.append(RepairStep(lever="attraction", detail=detail, saved=saved))

    return _finish(plan, working, before, steps, facts, request)


def _finish(
    original: PlanDraft,
    working: PlanDraft,
    before: int,
    steps: list[RepairStep],
    facts: Facts,
    request: TripRequest,
) -> tuple[PlanDraft, RepairReport]:
    """收尾：确认修完仍然合法，否则整份退回原计划。"""
    after = _total(working, facts, request)
    validation = validate_plan(working, facts, request)
    if not validation.passed:
        # 宁可超预算也不交付一份校验不过的行程；报告也要如实说「没修」
        return original, RepairReport(applied=False, before=before, after=before)
    limit = _budget_limit(request) or 0
    return working, RepairReport(
        applied=bool(steps),
        before=before,
        after=after,
        gap=max(after - limit, 0) if limit else 0,
        steps=steps,
    )


# ---------------------------------------------------------------------------
# DAG 节点
# ---------------------------------------------------------------------------
def budget_repair_node(context: TripContext) -> NodeResult:
    """budget 之后、render 之前：超预算就降档，并把过程写进报告。"""
    if context.facts is None or context.plan is None:
        raise RuntimeError("budget_repair 需要 facts / plan")

    repaired, report = repair_plan(context.plan, context.facts, context.request)
    if report.applied:
        context.plan = repaired
        # 预算和校验都要按新计划重算：render 出来的数字和内嵌的体检报告必须与最终计划一致
        context.budget = budget_plan(repaired, context.facts, context.request)
        context.validation = validate_plan(repaired, context.facts, context.request)
    context.repair = report

    return NodeResult.ok(
        {
            "applied": report.applied,
            "steps": len(report.steps),
            "before": report.before,
            "after": report.after,
            "gap": report.gap,
        },
        over_budget=context.budget.over_budget if context.budget else 0,
    )
