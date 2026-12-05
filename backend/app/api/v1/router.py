"""v1 接口：生成行程、重算、取 DAG 图、健康检查、景点配图。

这一层很薄：取 IP、把 service 抛的异常翻译成 HTTP 状态码、拼响应壳。
业务逻辑全在 services/trip_service.py，这里不做任何计算。
"""

from __future__ import annotations

import csv
from functools import lru_cache
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response

from ...agents.planner import PlannerError
from ...config import get_settings
from ...dag.context import TripResult
from ...data.zhenjiang import DATA_DIR
from ...domain.models import TripRequest
from ...infra.identity import COOKIE_MAX_AGE_S, COOKIE_NAME, new_uid, sign, verify
from ...infra.logging import get_logger, get_request_id
from ...llm.client import LLMConfigError
from ...services.export_csv import build_csv
from ...services.export_ics import build_ics
from ...services.trip_service import (
    PlanOutcome,
    PlanValidationError,
    RateLimitExceeded,
    TripNotFound,
    TripService,
    get_trip_service,
)
from .schemas import (
    RecalculateRequest,
    SaveTripResponse,
    ShareLinkResponse,
    SharedTripResponse,
    TripListResponse,
    TripPlanResponse,
    TripSummary,
)

logger = get_logger(__name__)
router = APIRouter(prefix="/v1", tags=["v1"])


# 从请求里取客户端 IP，给限流当 key
# 注意取的是 X-Forwarded-For 的第一个值，而这个头客户端能自己伪造，公网部署下等于没限流
def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    return request.client.host if request.client else "unknown"


# 把 PlanOutcome 包成统一响应壳：success + message + data + trip_id
# message 用人话说明「超没超、修没修、还差多少」，前端直接显示
def _response(outcome: PlanOutcome, request_id: str) -> TripPlanResponse:
    result = outcome.result
    message = "旅行计划生成成功"
    repair = result.repair
    if repair is not None and repair.applied and repair.after < repair.before:
        message = (
            f"已按预算重排：从 {repair.before} 元压到 {repair.after} 元"
            f"（省 {repair.before - repair.after} 元）"
        )
        if repair.gap > 0:
            message += f"，仍超出 {repair.gap} 元"
    elif result.budget.over_budget:
        message = f"旅行计划生成成功，超出预算 {result.budget.over_budget} 元"
    if outcome.cached:
        message += "（命中缓存）"
    return TripPlanResponse(
        success=True,
        message=message,
        data=result,
        trip_id=outcome.trip_id,
        request_id=request_id,
        cached=outcome.cached,
    )


# 生成行程：整条链路唯一的"花钱"入口
# 幂等、限流、缓存都在 service.plan 里，这里只负责把异常翻译成状态码
@router.post(
    "/trips",
    response_model=TripPlanResponse,
    summary="生成镇江旅行计划",
)
async def create_trip(
    payload: TripRequest,
    http_request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    service: TripService = Depends(get_trip_service),
) -> TripPlanResponse:
    # 只查长度不查字符集：这个值会拼进缓存 key，太长会把 key 撑爆
    if idempotency_key and len(idempotency_key) > 128:
        raise HTTPException(status_code=422, detail="Idempotency-Key 过长")

    try:
        outcome = await service.plan(
            payload,
            idempotency_key=idempotency_key,
            client_ip=_client_ip(http_request),
        )
    except RateLimitExceeded as exc:
        # 429 带 Retry-After，前端可以据此倒计时
        raise HTTPException(
            status_code=429,
            detail={"code": "RATE_LIMITED", "message": str(exc)},
            headers={"Retry-After": str(exc.retry_after_s)},
        ) from exc
    except LLMConfigError as exc:
        # 503：服务端自己没配好（缺 key），和"模型调失败"要分开
        raise HTTPException(
            status_code=503,
            detail={"code": "LLM_NOT_CONFIGURED", "message": str(exc)},
        ) from exc
    except PlannerError as exc:
        # 502：上游模型出问题
        logger.warning("planner failed: %s", exc)
        raise HTTPException(
            status_code=502,
            detail={"code": "PLANNER_FAILED", "message": str(exc)},
        ) from exc
    except Exception as exc:  # noqa: BLE001 - API boundary
        # 兜底：把异常文本原样透传给客户端，理论上存在泄露内部信息的风险
        logger.exception("create_trip failed")
        raise HTTPException(
            status_code=502,
            detail={"code": "TRIP_FAILED", "message": str(exc)},
        ) from exc

    return _response(outcome, get_request_id())


# 用户改完行程后重算：不调模型，只重跑校验 + 预算 + 渲染
# 快照过期或查不到就是 404，校验不过把 issues 一起返回给前端
@router.post(
    "/trips/{trip_id}/recalculate",
    response_model=TripPlanResponse,
    summary="编辑后重算预算",
)
async def recalculate_trip(
    trip_id: str,
    payload: RecalculateRequest,
    service: TripService = Depends(get_trip_service),
) -> TripPlanResponse:
    try:
        outcome = await service.recalculate(trip_id, payload.plan)
    except TripNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "TRIP_NOT_FOUND", "message": str(exc)},
        ) from exc
    except PlanValidationError as exc:
        # 422 带上全部 issues 明细，前端可以逐条标红
        raise HTTPException(
            status_code=422,
            detail={
                "code": "PLAN_INVALID",
                "message": str(exc),
                "issues": [issue.model_dump() for issue in exc.issues],
            },
        ) from exc
    except Exception as exc:  # noqa: BLE001 - API boundary
        logger.exception("recalculate failed")
        raise HTTPException(
            status_code=500,
            detail={"code": "RECALCULATE_FAILED", "message": str(exc)},
        ) from exc

    return _response(outcome, get_request_id())


# ---------------------------------------------------------------------------
# 匿名身份
# ---------------------------------------------------------------------------
# 每个请求保证拿到一个 uid：cookie 验签通过就复用，否则发一个新的。
# 不发 cookie 也能用（只是每次都是新身份），这样「生成」永远不因为身份失败。
def current_uid(request: Request, response: Response) -> str:
    uid = verify(request.cookies.get(COOKIE_NAME, ""))
    if uid:
        return uid
    uid = new_uid()
    response.set_cookie(
        COOKIE_NAME,
        sign(uid),
        max_age=COOKIE_MAX_AGE_S,
        httponly=True,
        samesite="lax",
        secure=get_settings().cookie_secure,
        path="/",
    )
    return uid


# 保存到「我的行程」：把缓存里的快照落库。
# 快照过期（1h）后保存会 404，这是刻意的：不替用户长期保留「还没说要」的东西
@router.post(
    "/trips/{trip_id}/save",
    response_model=SaveTripResponse,
    summary="保存到我的行程",
)
async def save_trip(
    trip_id: str,
    owner_uid: str = Depends(current_uid),
    service: TripService = Depends(get_trip_service),
) -> SaveTripResponse:
    try:
        payload = service.save_trip(trip_id, owner_uid)
    except TripNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "TRIP_NOT_FOUND", "message": str(exc)},
        ) from exc
    return SaveTripResponse(**payload)


# 读取一条已保存的行程（只有 owner 能读；share_token 的公开读取在 D5 加）
@router.get(
    "/trips/{trip_id}",
    response_model=TripPlanResponse,
    summary="读取已保存的行程",
)
async def get_trip(
    trip_id: str,
    owner_uid: str = Depends(current_uid),
    service: TripService = Depends(get_trip_service),
) -> TripPlanResponse:
    try:
        result = service.get_trip(trip_id, owner_uid)
    except TripNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "TRIP_NOT_FOUND", "message": str(exc)},
        ) from exc
    return TripPlanResponse(
        success=True,
        message="已保存的行程",
        data=result,
        trip_id=trip_id,
        request_id=get_request_id(),
        cached=False,
    )


# 「我的行程」列表：只回摘要，一页 50 条时体积差很多
@router.get("/me/trips", response_model=TripListResponse, summary="我的行程列表")
async def list_my_trips(
    owner_uid: str = Depends(current_uid),
    service: TripService = Depends(get_trip_service),
) -> TripListResponse:
    trips = service.list_trips(owner_uid)
    return TripListResponse(
        trips=[TripSummary(**item) for item in trips],
        count=len(trips),
    )


# 删除：软删。重复删返回 404（已经不在列表里了）
@router.delete("/trips/{trip_id}", summary="删除我的行程")
async def delete_trip(
    trip_id: str,
    owner_uid: str = Depends(current_uid),
    service: TripService = Depends(get_trip_service),
) -> dict[str, str | bool]:
    try:
        service.delete_trip(trip_id, owner_uid)
    except TripNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "TRIP_NOT_FOUND", "message": str(exc)},
        ) from exc
    return {"success": True, "trip_id": trip_id, "deleted": True}


# ---------------------------------------------------------------------------
# 只读分享
# ---------------------------------------------------------------------------
# 分享视图要裁掉两类东西：
#   1. trace —— 内部节点、token 数、成本，不该给外人看；
#   2. free_text_input —— 用户可能在里面写了「带爸妈」这类个人信息。
def _trim_for_share(result: TripResult) -> TripResult:
    trimmed = result.model_copy(deep=True)
    trimmed.trace = []
    trimmed.request = trimmed.request.model_copy(update={"free_text_input": ""})
    return trimmed


# 生成分享链接：重复调用返回同一个令牌（不会让已经发出去的链接失效）
@router.post(
    "/trips/{trip_id}/share",
    response_model=ShareLinkResponse,
    summary="生成只读分享链接",
)
async def create_share_link(
    trip_id: str,
    owner_uid: str = Depends(current_uid),
    service: TripService = Depends(get_trip_service),
) -> ShareLinkResponse:
    try:
        token = service.ensure_share_token(trip_id, owner_uid)
    except TripNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "TRIP_NOT_FOUND", "message": str(exc)},
        ) from exc
    return ShareLinkResponse(
        trip_id=trip_id,
        share_token=token,
        share_path=f"/t/{trip_id}?token={token}",
    )


# 撤销分享：把令牌置空，旧链接立刻失效
@router.delete("/trips/{trip_id}/share", summary="撤销只读分享链接")
async def revoke_share_link(
    trip_id: str,
    owner_uid: str = Depends(current_uid),
    service: TripService = Depends(get_trip_service),
) -> dict[str, str | bool]:
    try:
        service.revoke_share_token(trip_id, owner_uid)
    except TripNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "TRIP_NOT_FOUND", "message": str(exc)},
        ) from exc
    return {"success": True, "trip_id": trip_id, "shared": False}


# 公开读取：凭令牌，不需要 cookie。token 必填，缺了就 422
@router.get(
    "/shared/trips/{trip_id}",
    response_model=SharedTripResponse,
    summary="凭分享令牌读取行程（公开）",
)
async def get_shared_trip(
    trip_id: str,
    token: str,
    service: TripService = Depends(get_trip_service),
) -> SharedTripResponse:
    try:
        result = service.get_shared_trip(trip_id, token)
    except TripNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "SHARE_NOT_FOUND", "message": str(exc)},
        ) from exc
    return SharedTripResponse(trip_id=trip_id, data=_trim_for_share(result))


# ---------------------------------------------------------------------------
# 导出（ICS / CSV）
# ---------------------------------------------------------------------------
# 导出做成「渲染层」：读的是同一条已保存行程的 TripResult，
# 所以页面、分享页、导出三处的数字永远一致，不会出现「网页 902、日历 880」。
def _load_exportable(
    service: TripService, trip_id: str, owner_uid: str, token: str | None
) -> TripResult:
    """两种读法：分享令牌（公开）或 owner cookie（本人）。"""
    if token:
        return service.get_shared_trip(trip_id, token)
    return service.get_trip(trip_id, owner_uid)


# 文件名带中文：ASCII 兜底 + RFC 5987 的 filename*，避免各浏览器各显神通
def _attachment(ascii_name: str, unicode_name: str) -> str:
    return (
        f'attachment; filename="{ascii_name}"; '
        f"filename*=UTF-8''{quote(unicode_name)}"
    )


@router.get("/trips/{trip_id}/export.ics", summary="导出行程为 ICS 日历")
def export_trip_ics(
    trip_id: str,
    token: str | None = None,
    owner_uid: str = Depends(current_uid),
    service: TripService = Depends(get_trip_service),
) -> Response:
    try:
        result = _load_exportable(service, trip_id, owner_uid, token)
    except TripNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "TRIP_NOT_FOUND", "message": str(exc)},
        ) from exc
    body = build_ics(result, trip_id=trip_id)
    filename = f"{result.request.city}行程_{result.request.start_date}.ics"
    return Response(
        content=body.encode("utf-8"),
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": _attachment("trip.ics", filename)},
    )


@router.get("/trips/{trip_id}/export.csv", summary="导出行程预算为 CSV")
def export_trip_csv(
    trip_id: str,
    token: str | None = None,
    owner_uid: str = Depends(current_uid),
    service: TripService = Depends(get_trip_service),
) -> Response:
    try:
        result = _load_exportable(service, trip_id, owner_uid, token)
    except TripNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "TRIP_NOT_FOUND", "message": str(exc)},
        ) from exc
    exported = build_csv(result, trip_id=trip_id)
    return Response(
        content=exported.content,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": _attachment("trip.csv", exported.filename)
        },
    )


# 把 DAG 导成 Mermaid 文本，前端拿去画流程图
@router.get("/graph", summary="获取 DAG 的 Mermaid 图")
async def get_graph(
    service: TripService = Depends(get_trip_service),
) -> dict[str, str]:
    return {"mermaid": service.graph_mermaid()}


# v1 健康检查：缓存后端、模型配置、图里有几个节点
@router.get("/health", summary="v1 健康检查")
async def health(
    service: TripService = Depends(get_trip_service),
) -> dict:
    return service.health()


# 景点 ID -> (名称, 实景图)。直接读 CSV，不经过 load_facts：
# 配图接口不该为了一个名字去跑整套数据集校验（那是有 365 条规则的重活）
@lru_cache(maxsize=1)
def _attraction_index() -> dict[str, tuple[str, str]]:
    with (DATA_DIR / "attractions.csv").open(encoding="utf-8", newline="") as handle:
        return {
            row["id"]: (row["name"], (row.get("photo_url") or "").strip())
            for row in csv.DictReader(handle)
        }


# 景点配图：图片直链来自高德 POI（D5 补记）。
# 之前是运行时调 Unsplash 关键词搜索，问题有两个：要额外 key、搜出来的常常不是该景点。
# 现在零外部依赖、零 key，且图确实是「这个景点」。
@router.get("/pois/{poi_id}/photo", summary="获取景点配图")
async def get_poi_photo(poi_id: str) -> dict[str, str | None]:
    entry = _attraction_index().get(poi_id)
    if entry is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "POI_NOT_FOUND", "message": f"景点不存在: {poi_id}"},
        )
    name, photo_url = entry
    return {"poi_id": poi_id, "name": name, "photo_url": photo_url or None}
    return {"poi_id": poi_id, "name": name, "photo_url": photo_url}
