"""用高德 Web 服务校准数据集：坐标、区县、以及可追溯的 POI 链接。

为什么是一个离线脚本，而不是运行时依赖：
    - 数据是「随版本发布的事实」，校准是一次性动作，不该进请求链路；
    - 抓取结果落盘成 `_amap_snapshot.json`，评审时能回答「这条坐标从哪来的」；
    - `--from-snapshot` 让写回这一步变成离线纯函数，测试不用联网。

用法（在 backend 目录下）：
    python -m app.data.tools.amap_sync --dry-run                # 抓取 + 出 diff，不改 CSV
    python -m app.data.tools.amap_sync --apply                  # 抓取 + 写回 CSV
    python -m app.data.tools.amap_sync --apply --from-snapshot  # 只用已有快照写回（幂等、离线）

匹配策略（每条数据依次尝试）：
    1. 用去掉分店括号后的名字查 `place/text`；
    2. 没结果就退一步，去掉「古街/风景区/博物馆」这类通用后缀再查；
    3. 候选按「名字相似度 + 是否同区 + 与原坐标的距离 + 分店关键词」打分，取最高分；
    4. 分数的两个阈值决定命运：`>= MATCH_THRESHOLD` 自动采纳，`>= REVIEW_THRESHOLD`
       只写进报告等你复核，低于它算没找到。
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from dataclasses import dataclass
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable

from ...data.zhenjiang import DATA_DIR

# 高德 Web 服务（不是 JS API）：place/text 能给 POI id，geocode 不能
PLACE_TEXT_URL = "https://restapi.amap.com/v3/place/text"
PLACE_DETAIL_URL = "https://restapi.amap.com/v3/place/detail"
CITY = "镇江"
SNAPSHOT_PATH = DATA_DIR / "_amap_snapshot.json"
REPORT_PATH = DATA_DIR / "_amap_diff.md"

# 自动采纳 / 需人工复核 两条线，实测下来的经验值：同区分店能到 80+，
# 只有名字像但跨区的通常落在 40–55，因此不敢自动写。
MATCH_THRESHOLD = 55.0
REVIEW_THRESHOLD = 40.0

# 数据集里靠这两个标记识别「占位数据」，它们留给 D2 整条替换，不参与校准
PLACEHOLDER_MARK = "示例"

# 场馆名里的通用尾巴，去掉后再查一次能救回「西津渡古街」这种别名
GENERIC_SUFFIXES = ("历史文化街区", "古街", "风景区", "景区", "公园", "博物院", "博物馆", "旧址")

_BRANCH_RE = re.compile(r"[（(]([^）)]*)[）)]")


@dataclass(frozen=True)
class Target:
    """一张表 + 它允许被本脚本改写的列。"""

    kind: str
    filename: str
    types: str
    fields: tuple[str, ...]


TARGETS: tuple[Target, ...] = (
    Target(
        kind="attraction",
        filename="attractions.csv",
        # 不限类型：景点的高德分类五花八门（寺庙/园林/红色景点），过滤反而漏
        types="",
        fields=("lat", "lng", "coord_source", "last_verified", "source_url"),
    ),
    Target(
        kind="hotel",
        filename="hotels.csv",
        types="100000",  # 住宿服务
        fields=("lat", "lng", "last_verified", "source_url"),
    ),
    Target(
        kind="restaurant",
        filename="restaurants.csv",
        types="050000",  # 餐饮服务
        fields=("lat", "lng", "last_verified", "source_url"),
    ),
)


# ---------------------------------------------------------------------------
# 纯函数：名字与坐标的归一化、打分（全部可单测，不碰网络）
# ---------------------------------------------------------------------------
def strip_branch(name: str) -> str:
    """去掉分店括号：`汉庭酒店(镇江火车站店)` -> `汉庭酒店`。"""
    return _BRANCH_RE.sub("", name or "").strip()


def branch_hint(name: str) -> str:
    """取出分店关键词：`汉庭酒店(镇江火车站店)` -> `镇江火车站`。"""
    match = _BRANCH_RE.search(name or "")
    if not match:
        return ""
    hint = match.group(1).strip()
    for tail in ("店", "分店", "景区店"):
        if hint.endswith(tail) and len(hint) > len(tail):
            hint = hint[: -len(tail)]
            break
    return hint.strip()


def core_keyword(name: str) -> str:
    """去掉通用后缀，给「查不到时再试一次」用：`西津渡古街` -> `西津渡`。"""
    text = strip_branch(name)
    for suffix in GENERIC_SUFFIXES:
        if text.endswith(suffix) and len(text) > len(suffix):
            return text[: -len(suffix)].strip()
    return text


def query_variants(name: str) -> list[str]:
    """按「精确 -> 宽松」给出查询词，去重后返回。"""
    variants = [strip_branch(name), core_keyword(name)]
    seen: list[str] = []
    for item in variants:
        item = item.replace("镇江市", "").strip()
        if item and item not in seen:
            seen.append(item)
    return seen


def similarity(left: str, right: str) -> float:
    """名字相似度 0–1，先去掉分店括号再比，避免「(大市口店)」拉低分数。"""
    return SequenceMatcher(None, strip_branch(left), strip_branch(right)).ratio()


def haversine_m(lng1: float, lat1: float, lng2: float, lat2: float) -> float:
    """两点球面距离（米）。数据只有几十条，用不上空间索引。"""
    from math import asin, cos, radians, sin, sqrt

    radius = 6371000.0
    phi1, phi2 = radians(lat1), radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = radians(lng2 - lng1)
    a = sin(d_phi / 2) ** 2 + cos(phi1) * cos(phi2) * sin(d_lambda / 2) ** 2
    return 2 * radius * asin(sqrt(a))


def _csv_coord(row: dict[str, str]) -> tuple[float, float] | None:
    """读 CSV 里的坐标，缺一不可；0 视为没有。"""
    try:
        lat = float(row.get("lat", "") or 0)
        lng = float(row.get("lng", "") or 0)
    except ValueError:
        return None
    if lat == 0 or lng == 0:
        return None
    return lng, lat


def name_contains(csv_name: str, poi_name: str) -> bool:
    """品牌名包含判断：`锦江之星` 与 `锦江之星品尚` 算同一个品牌，
    `镇江国际饭店` 与 `镇江国际中心桔子水晶酒店` 不算。

    酒店/餐厅的主要错配形态是「同品牌不同分店」和「名字有点像的另一家」，
    光靠相似度分不开这两种，必须再加一道品牌名的硬判断。
    """
    left = strip_branch(csv_name).replace("镇江市", "")
    right = strip_branch(poi_name).replace("镇江市", "")
    if not left or not right:
        return False
    return left in right or right in left


# 分店错配的距离闸门（米）：酒店/餐厅的坐标原本就按「区域中心」估，
# 超过这个距离基本是配到了另一家分店，宁可交给人看也不自动写。
BRANCH_DISTANCE_LIMIT_M = 2500


# 这些 POI 类型不是「能进去玩/住/吃的东西」，混进候选会污染打分。
# 典型翻车：`赛珍珠故居` 配到 `赛珍珠故居(公交站)`，`伯先公园` 配到 `伯先公园(伯先路)(公交站)`。
BAD_NAME_TOKENS = (
    "公交站",
    "停车场",
    "停车点",
    "售票处",
    "卫生间",
    "公共厕所",
    "入口",
    "出口",
    "地铁站",
    "游客中心",
)

# 高德 typecode 前缀：11 风景名胜、14 科教文化、08 体育休闲、10 住宿、05 餐饮
ALLOWED_TYPE_PREFIX = {
    "attraction": ("11", "14", "08"),
    "hotel": ("10",),
    "restaurant": ("05",),
}

# 镇江新区是功能区、不是行政区，高德只会报它所在的行政区（京口/丹徒），
# 不能因此判成「跨区」——这条别名表就是为它准备的。
AREA_ALIASES: dict[str, set[str]] = {
    "镇江新区": {"京口区", "丹徒区"},
}


def same_area(adname: str, area: str) -> bool:
    """高德区县和 CSV 区县是否指同一片地方（含功能区别名）。"""
    if not adname:
        return False
    if adname == area:
        return True
    return adname in AREA_ALIASES.get(area, set())


def is_usable_poi(poi: dict[str, Any], kind: str) -> bool:
    """候选是否值得参与打分：类型对、名字里不是公交站/停车场这类附属设施。"""
    if any(token in poi.get("name", "") for token in BAD_NAME_TOKENS):
        return False
    # 高德会返回 `110205|110202` 这种多类型，任一命中即可
    typecodes = [part for part in str(poi.get("typecode", "")).split("|") if part]
    allowed = ALLOWED_TYPE_PREFIX.get(kind)
    if not allowed:
        return True
    for typecode in typecodes:
        if typecode.isdigit() and typecode.startswith(allowed):
            return True
    return False


def score_candidate(
    poi: dict[str, Any],
    row: dict[str, str],
    kind: str = "attraction",
) -> tuple[float, dict[str, Any]]:
    """给一个候选打分，同时返回打分依据，方便在报告里解释「为什么选它」。

    权重按数据类型分开，因为两种数据集的错误形态不同：
        - 景点：名字可能对不上（别名/全称），但坐标本来就是人工估的，位移不奇怪；
        - 酒店/餐厅：名字几乎都对，错的是分店，所以距离必须当硬信号。
    """
    name_sim = similarity(row.get("name", ""), poi.get("name", ""))
    alias_bonus = 0.0
    if kind == "attraction":
        # 中文景点常有「X风景名胜区」「X景区-某某」这类扩展写法：前缀相同就当别名，
        # 但扩展越长越可能是子景点（金山寺-念佛堂），所以按多出来的字数递减加分。
        left = strip_branch(row.get("name", ""))
        right = strip_branch(poi.get("name", ""))
        if left and right:
            if right == left:
                name_sim = 1.0
            elif right.startswith(left) or left.startswith(right):
                name_sim = max(name_sim, 0.72)
                extra = abs(len(right) - len(left))
                alias_bonus = round(8 * (1 - min(extra, 8) / 8), 1)

    area_match = same_area(str(poi.get("adname", "")), row.get("area", ""))
    area_alias = area_match and poi.get("adname") != row.get("area")

    detail: dict[str, Any] = {
        "similarity": round(name_sim, 3),
        "same_area": area_match,
        "area_alias": area_alias,
        "alias_bonus": alias_bonus,
        "distance_m": None,
        "branch_hit": False,
        "brand_contains": None,
    }

    origin = _csv_coord(row)
    location = poi.get("location")
    distance = None
    if origin and location:
        distance = haversine_m(origin[0], origin[1], location[0], location[1])
        detail["distance_m"] = round(distance)

    if kind == "attraction":
        score = name_sim * 70 + alias_bonus
        if area_match:
            score += 20
        # 景点坐标是人工估的，位移 5–8 公里很常见，因此只做轻微惩罚
        if distance is not None:
            score -= min(distance / 8000.0, 1.0) * 10
    else:
        score = name_sim * 60
        if area_match:
            score += 30
        if distance is not None:
            score -= min(distance / float(BRANCH_DISTANCE_LIMIT_M), 1.0) * 10
        detail["brand_contains"] = name_contains(row.get("name", ""), poi.get("name", ""))

    hint = branch_hint(row.get("name", ""))
    if hint:
        haystack = "".join(
            str(poi.get(key, "")) for key in ("name", "address", "business_area")
        )
        if hint in haystack:
            detail["branch_hit"] = True
            score += 10

    return round(score, 1), detail


def decide_status(
    poi: dict[str, Any] | None,
    detail: dict[str, Any] | None,
    kind: str,
) -> tuple[str, str]:
    """把打分翻译成「能不能自动写回」，返回 (状态, 原因)。"""
    if poi is None or detail is None:
        return "no_result", "没有候选"
    if kind != "attraction":
        if not detail.get("brand_contains"):
            # 名字里不含对方的名字，说明是另一家店，不能只因为「同区」就采纳
            return "review", "品牌名对不上"
        distance = detail.get("distance_m")
        if distance is not None and distance > BRANCH_DISTANCE_LIMIT_M:
            return "review", f"疑似配到别的分店（相距 {distance}m）"
    if detail["similarity"] < 0.5:
        return "no_result", f"名字相似度只有 {detail['similarity']}"
    if detail["total"] >= MATCH_THRESHOLD and detail["similarity"] >= 0.62:
        return "matched", ""
    if detail["total"] >= REVIEW_THRESHOLD:
        return "review", f"分数 {detail['total']}，未到自动采纳线"
    return "no_result", f"分数 {detail['total']} 过低"


def pick_best(
    candidates: list[dict[str, Any]],
    row: dict[str, str],
    kind: str = "attraction",
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """在候选里挑最高分；返回 (poi, 打分明细)。没有候选就返回 (None, None)。"""
    if not candidates:
        return None, None
    scored = [(score_candidate(poi, row, kind) + (poi,)) for poi in candidates]
    scored.sort(key=lambda item: (item[0], item[1].get("brand_contains") or False), reverse=True)
    score, detail, poi = scored[0]
    detail = {**detail, "total": score}
    return poi, detail


# ---------------------------------------------------------------------------
# 写回：纯函数，方便离线重跑与单测
# ---------------------------------------------------------------------------
def apply_entry_to_row(
    entry: dict[str, Any],
    row: dict[str, str],
    target: Target,
    verified_on: str,
) -> tuple[dict[str, str], list[str]]:
    """把一条匹配结果写进一行 CSV 数据，返回 (新行, 改了哪些列)。

    只认 `status == "matched"`：review/no_result/placeholder 一律原样返回，
    宁可留着手工估的坐标，也不要写进去一个「看起来像但不确定」的点。
    """
    if entry.get("status") != "matched" or not entry.get("chosen"):
        return dict(row), []

    poi = entry["chosen"]
    lng, lat = poi["location"]
    updated = dict(row)
    changes: list[str] = []

    def assign(column: str, value: str) -> None:
        if column in target.fields and updated.get(column, "") != value:
            updated[column] = value
            changes.append(column)

    assign("lat", f"{lat:.6f}")
    assign("lng", f"{lng:.6f}")
    assign("last_verified", verified_on)
    assign("source_url", f"https://www.amap.com/place/{poi['poi_id']}")
    if "coord_source" in target.fields:
        assign("coord_source", "amap")
    return updated, changes


# ---------------------------------------------------------------------------
# 抓取
# ---------------------------------------------------------------------------
def _parse_poi(raw: dict[str, Any]) -> dict[str, Any] | None:
    """把高德返回的一条 POI 压成脚本用得到的字段；坐标解析失败就丢掉。"""
    location = raw.get("location") or ""
    if not isinstance(location, str) or "," not in location:
        return None
    try:
        lng_text, lat_text = location.split(",", 1)
        lng, lat = float(lng_text), float(lat_text)
    except ValueError:
        return None

    biz_ext = raw.get("biz_ext") or {}
    photos = [
        item.get("url", "")
        for item in (raw.get("photos") or [])
        if isinstance(item, dict) and item.get("url")
    ]
    return {
        "poi_id": raw.get("id", ""),
        "name": raw.get("name", ""),
        "adname": raw.get("adname", ""),
        "address": raw.get("address", ""),
        "business_area": raw.get("business_area", ""),
        "typecode": raw.get("typecode", ""),
        "location": [lng, lat],
        "tel": raw.get("tel", "") if isinstance(raw.get("tel"), str) else "",
        # 实景图（D5 补记）：高德 POI 自带照片，比 Unsplash 关键词搜索准得多
        "photos": photos,
        # 餐厅的人均、营业时间就在这两个字段里，D2 替换占位数据时会用到
        "cost": biz_ext.get("cost", "") if isinstance(biz_ext, dict) else "",
        "rating": biz_ext.get("rating", "") if isinstance(biz_ext, dict) else "",
        "open_time": biz_ext.get("opentime2", "") if isinstance(biz_ext, dict) else "",
    }


class AmapClient:
    """极薄的 requests 封装：重试 + 限速 + 统一错误信息。"""

    def __init__(self, key: str, *, sleep_s: float = 0.2, timeout_s: float = 10.0) -> None:
        import requests

        if not key:
            raise ValueError("缺少 AMAP_API_KEY：请先在 backend/.env 里配置")
        self._key = key
        self._sleep_s = sleep_s
        self._timeout_s = timeout_s
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": "trip-planner-dataset-tool/1.0"})

    def search(self, keywords: str, *, types: str = "", limit: int = 10) -> list[dict[str, Any]]:
        params = {
            "keywords": keywords,
            "city": CITY,
            "citylimit": "true",
            "offset": str(limit),
            "page": "1",
            "extensions": "all",
            "key": self._key,
        }
        if types:
            params["types"] = types

        last_error = ""
        for attempt in range(3):
            try:
                response = self._session.get(
                    PLACE_TEXT_URL, params=params, timeout=self._timeout_s
                )
                payload = response.json()
            except Exception as exc:  # noqa: BLE001 - 网络抖动不该中断整批
                last_error = str(exc)
                time.sleep(0.5 * (attempt + 1))
                continue

            if payload.get("status") == "1":
                pois = [item for item in payload.get("pois", []) if item.get("id")]
                time.sleep(self._sleep_s)
                return [_parse_poi(item) for item in pois if _parse_poi(item)]

            # 高德用 info 给原因（如「超出配额」），原样带到报告里
            last_error = f"{payload.get('info', 'unknown')} (infocode={payload.get('infocode')})"
            time.sleep(0.5 * (attempt + 1))

        raise RuntimeError(f"高德查询失败：{last_error}")

    # 按 POI ID 取详情：主要是为了 photos（place/text 的列表里不一定带图）
    def detail(self, poi_id: str) -> dict[str, Any] | None:
        params = {"id": poi_id, "extensions": "all", "key": self._key}
        last_error = ""
        for attempt in range(3):
            try:
                response = self._session.get(
                    PLACE_DETAIL_URL, params=params, timeout=self._timeout_s
                )
                payload = response.json()
            except Exception as exc:  # noqa: BLE001 - 网络抖动不该中断整批
                last_error = str(exc)
                time.sleep(0.5 * (attempt + 1))
                continue

            if payload.get("status") == "1":
                pois = [item for item in payload.get("pois", []) if item.get("id")]
                time.sleep(self._sleep_s)
                return _parse_poi(pois[0]) if pois else None

            last_error = f"{payload.get('info', 'unknown')} (infocode={payload.get('infocode')})"
            time.sleep(0.5 * (attempt + 1))

        raise RuntimeError(f"高德详情查询失败：{last_error}")


# 人工复核后的定点：自动匹配会偏向「短名字」的候选，但下面这两条的父级 POI
# 才是数据集想表达的地点（子景点会让行程落在景区边缘）。按精确名字指定，
# 记录在案、可复现，而不是让每次重跑都随机漂回子景点。
MANUAL_PICK: dict[str, str] = {
    # 自动匹配到「茅山望悠谷景区」（子景点），5A 主景区在数据里只有「茅山风景区-茅山道院」这一条
    "A009": "茅山风景区-茅山道院",
    # 自动匹配到「圌山竹林」（子景点）
    "A015": "圌山风景名胜区",
}

# 手工订正过的行：脚本不改这些列，但报告里必须写清楚，否则下次没人知道为什么
# 快照里的区县和 CSV 对不上。
MANUAL_DATA_FIXES: dict[str, str] = {
    "R004": "名称改为「大华面馆」、区县改为「润州区」：高德条目 B0FFF9TE17 在大西路363号，"
            "原「大市口店/京口区」查无此店",
}


def match_row(
    row: dict[str, str],
    target: Target,
    client: AmapClient,
) -> dict[str, Any]:
    """对一行数据做匹配，返回快照里的一条记录。"""
    entry: dict[str, Any] = {
        "kind": target.kind,
        "id": row.get("id", ""),
        "csv_name": row.get("name", ""),
        "csv_area": row.get("area", ""),
        "csv_coord": list(_csv_coord(row) or []) or None,
        "queries": [],
        "status": "no_result",
        "reason": "",
        "chosen": None,
        "score": None,
        "candidates": [],
    }

    if PLACEHOLDER_MARK in row.get("name", "") or PLACEHOLDER_MARK in row.get("note", ""):
        # 占位数据不校准：坐标也会随条目一起在 D2 被替换
        entry["status"] = "placeholder"
        return entry

    if _csv_coord(row) is None:
        entry["status"] = "invalid_coord"

    # 人工指定优先：只有精确名字命中才采纳，没命中就退回自动匹配
    wanted = MANUAL_PICK.get(row.get("id", ""))
    if wanted:
        entry["queries"].append(wanted)
        for poi in client.search(wanted, types=target.types):
            if poi.get("name") == wanted and is_usable_poi(poi, target.kind):
                detail = score_candidate(poi, row, target.kind)[1]
                entry.update(
                    status="matched",
                    reason="人工指定父级 POI",
                    chosen=poi,
                    score={**detail, "total": 100.0},
                )
                return entry

    candidates: list[dict[str, Any]] = []
    filtered = 0
    for query in query_variants(row.get("name", "")):
        entry["queries"].append(query)
        try:
            found = client.search(query, types=target.types)
        except RuntimeError as exc:
            entry["status"] = "error"
            entry["error"] = str(exc)
            return entry
        usable = [item for item in found if is_usable_poi(item, target.kind)]
        filtered += len(found) - len(usable)
        candidates.extend(usable)
        # 命中同区的候选就不必再放宽查询，省一次配额
        if any(item.get("adname") == row.get("area") for item in usable):
            break
    entry["filtered_out"] = filtered

    # 同一个 POI 可能被多个查询词返回，按 id 去重
    unique: dict[str, dict[str, Any]] = {}
    for item in candidates:
        unique.setdefault(item["poi_id"], item)
    entry["candidates"] = list(unique.values())[:5]

    poi, detail = pick_best(list(unique.values()), row, target.kind)
    if poi is None:
        entry["status"], entry["reason"] = "no_result", "没有候选"
        return entry

    entry["chosen"] = poi
    entry["score"] = detail
    entry["status"], entry["reason"] = decide_status(poi, detail, target.kind)
    return entry


# ---------------------------------------------------------------------------
# 落盘
# ---------------------------------------------------------------------------
def read_csv(path: Path) -> tuple[list[dict[str, str]], list[str], str]:
    """读 CSV，顺带把表头顺序和行尾风格带出来，写回时不制造无意义 diff。"""
    raw = path.read_bytes()
    newline = "\r\n" if b"\r\n" in raw else "\n"
    text = raw.decode("utf-8-sig")
    reader = csv.DictReader(text.splitlines())
    fieldnames = list(reader.fieldnames or [])
    rows = [dict(row) for row in reader]
    return rows, fieldnames, newline


def write_csv(path: Path, rows: Iterable[dict[str, str]], fieldnames: list[str], newline: str) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator=newline)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fieldnames})


def build_report(entries: list[dict[str, Any]], applied: list[str]) -> str:
    """生成给人看的 diff 报告：能自动采信的、要人工复核的分开列。"""
    lines = ["# 高德校准报告", "", f"- 生成时间：{entries and time.strftime('%Y-%m-%d %H:%M')}", ""]

    by_status: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        by_status.setdefault(entry["status"], []).append(entry)

    lines.append("## 概览")
    lines.append("")
    lines.append("| 状态 | 条数 | 含义 |")
    lines.append("|---|---:|---|")
    meaning = {
        "matched": "已自动采纳，坐标/来源已写回",
        "review": "分数偏低，只在报告里，等你决定",
        "no_result": "没找到可信候选",
        "placeholder": "占位数据，D2 整条替换",
        "invalid_coord": "原坐标缺失",
        "error": "查询失败",
    }
    for status in ("matched", "review", "no_result", "placeholder", "invalid_coord", "error"):
        rows = by_status.get(status, [])
        lines.append(f"| {status} | {len(rows)} | {meaning.get(status, '')} |")
    lines.append("")

    def table(title: str, items: list[dict[str, Any]]) -> None:
        if not items:
            return
        lines.append(f"## {title}")
        lines.append("")
        lines.append("| id | 名称 | 原区县 | 高德区县 | 位移(m) | 得分 | 高德 POI | 说明 |")
        lines.append("|---|---|---|---|---:|---:|---|---|")
        for entry in sorted(items, key=lambda item: item["id"]):
            chosen = entry.get("chosen") or {}
            score = entry.get("score") or {}
            moved = score.get("distance_m")
            lines.append(
                "| {id} | {name} | {area} | {adname} | {moved} | {total} | {poi} | {reason} |".format(
                    id=entry["id"],
                    name=entry["csv_name"],
                    area=entry["csv_area"],
                    adname=chosen.get("adname", "-"),
                    moved="-" if moved is None else moved,
                    total=score.get("total", "-"),
                    poi=f"{chosen.get('name', '')} / {chosen.get('poi_id', '')}".strip(" /") or "-",
                    reason=entry.get("reason") or "-",
                )
            )
        lines.append("")

    table("已自动采纳（坐标与来源已写回 CSV）", by_status.get("matched", []))
    table("需要你复核（未写回，请在上面这些行里手工定夺）", by_status.get("review", []))
    table("没找到可信候选（保持原样）", by_status.get("no_result", []))
    table("占位数据（D2 整条替换）", by_status.get("placeholder", []))

    # 区县不一致是最值得人看的一类：要么 CSV 写错了，要么匹配到了同名的另一个地方
    mismatched = [
        entry
        for entry in by_status.get("matched", [])
        if (entry.get("chosen") or {}).get("adname")
        and (entry["chosen"]["adname"] != entry["csv_area"])
    ]
    if mismatched:
        lines.append("## 区县不一致（已采纳但和 CSV 不同，请重点看）")
        lines.append("")
        for entry in mismatched:
            lines.append(
                f"- {entry['id']} {entry['csv_name']}：CSV={entry['csv_area']}，"
                f"高德={entry['chosen']['adname']}，POI={entry['chosen']['name']}"
            )
        lines.append("")

    if applied:
        lines.append("## 写回的文件")
        lines.append("")
        for name in applied:
            lines.append(f"- `{name}`")
        lines.append("")

    if MANUAL_DATA_FIXES:
        lines.append("## 人工订正（脚本不动这些列，但必须记住）")
        lines.append("")
        for trip_id, note in MANUAL_DATA_FIXES.items():
            lines.append(f"- {trip_id}：{note}")
        lines.append("")

    return "\n".join(lines)


def load_snapshot(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def run(args: argparse.Namespace) -> int:
    """主流程：抓取（或用快照）-> 报告 -> 可选写回。"""
    verified_on = args.verified_on or date.today().isoformat()
    today = date.today().isoformat()

    if args.from_snapshot:
        if not SNAPSHOT_PATH.exists():
            print(f"[FAIL] 找不到快照：{SNAPSHOT_PATH}", file=sys.stderr)
            return 2
        snapshot = load_snapshot(SNAPSHOT_PATH)
        entries = snapshot["entries"]
        print(f"[OK] 从快照加载 {len(entries)} 条")
    else:
        from ...config import get_settings

        key = get_settings().amap_api_key
        client = AmapClient(key, sleep_s=args.sleep)
        targets = [item for item in TARGETS if args.kind in ("all", item.kind)]
        entries = []
        for target in targets:
            path = DATA_DIR / target.filename
            rows, _, _ = read_csv(path)
            print(f"[..] {target.filename}: {len(rows)} 行")
            for index, row in enumerate(rows, start=1):
                entry = match_row(row, target, client)
                entries.append(entry)
                print(
                    f"     {index:>2}/{len(rows)} {entry['id']} {entry['csv_name'][:16]:<18}"
                    f" {entry['status']:<11} {(entry.get('score') or {}).get('total', '-')}"
                )
        snapshot = {
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "city": CITY,
            "city_code": "321100",
            "endpoint": PLACE_TEXT_URL,
            "match_threshold": MATCH_THRESHOLD,
            "review_threshold": REVIEW_THRESHOLD,
            "manual_picks": MANUAL_PICK,
            "manual_data_fixes": MANUAL_DATA_FIXES,
            "entries": entries,
        }
        SNAPSHOT_PATH.write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"[OK] 快照写入 {SNAPSHOT_PATH.relative_to(DATA_DIR.parent.parent.parent.parent)}")

    applied: list[str] = []
    if args.apply:
        for target in TARGETS:
            if args.kind not in ("all", target.kind):
                continue
            path = DATA_DIR / target.filename
            rows, fieldnames, newline = read_csv(path)
            by_id = {entry["id"]: entry for entry in entries if entry["kind"] == target.kind}
            changed_total = 0
            for index, row in enumerate(rows):
                entry = by_id.get(row.get("id", ""))
                if not entry:
                    continue
                updated, changes = apply_entry_to_row(entry, row, target, verified_on)
                if changes:
                    rows[index] = updated
                    changed_total += 1
            write_csv(path, rows, fieldnames, newline)
            applied.append(f"{target.filename}（{changed_total} 行）")
            print(f"[OK] 写回 {target.filename}: {changed_total} 行")

    REPORT_PATH.write_text(build_report(entries, applied), encoding="utf-8")
    print(f"[OK] 报告写入 {REPORT_PATH.name}")
    if args.apply:
        print(f"[OK] 校准日期 {verified_on}（今天 {today}）")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="用高德 Web 服务校准镇江数据集的坐标与来源")
    parser.add_argument("--apply", action="store_true", help="把 matched 结果写回 CSV")
    parser.add_argument("--dry-run", action="store_true", help="只抓取和出报告（默认）")
    parser.add_argument("--from-snapshot", action="store_true", help="不联网，只用已有快照写回")
    parser.add_argument("--kind", default="all", choices=("all", "attraction", "hotel", "restaurant"))
    parser.add_argument("--sleep", type=float, default=0.2, help="每次请求后的等待秒数，防触发配额")
    parser.add_argument("--verified-on", default="", help="写回的 last_verified 日期，默认今天")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.apply and args.dry_run:
        print("[FAIL] --apply 与 --dry-run 不能同时用", file=sys.stderr)
        return 2
    try:
        return run(args)
    except ValueError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
