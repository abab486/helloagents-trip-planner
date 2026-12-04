"""Request/response models for /api/v1."""

from __future__ import annotations

from pydantic import BaseModel, Field

from ...dag.context import TripResult
from ...domain.models import PlanDraft


class TripPlanResponse(BaseModel):
    success: bool = True
    message: str = ""
    data: TripResult
    trip_id: str
    request_id: str = Field(default="")
    cached: bool = False


class RecalculateRequest(BaseModel):
    plan: PlanDraft | None = None


# 保存结果：只回必要字段，不回整份行程
class SaveTripResponse(BaseModel):
    success: bool = True
    trip_id: str
    saved: bool = True
    data_version: str = ""


# 「我的行程」列表项：够前端画一行即可，不带整份行程
class TripSummary(BaseModel):
    trip_id: str
    city: str = ""
    start_date: str = ""
    end_date: str = ""
    travel_days: int = 0
    budget_limit: int | None = None
    total: int = 0
    over_budget: int = 0
    created_at: str = ""
    data_version: str = ""


class TripListResponse(BaseModel):
    success: bool = True
    trips: list[TripSummary] = Field(default_factory=list)
    count: int = 0


# 分享链接：只回路径，绝对地址由前端用 location.origin 拼（后端不知道对外域名）
class ShareLinkResponse(BaseModel):
    success: bool = True
    trip_id: str
    share_token: str
    share_path: str


# 公开只读：data 是裁过的 TripResult（无 trace、无 free_text_input）
class SharedTripResponse(BaseModel):
    success: bool = True
    trip_id: str
    data: TripResult
