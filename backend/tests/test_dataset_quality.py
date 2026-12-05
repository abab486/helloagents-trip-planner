"""数据集质量门：这些断言失败，说明数据「看起来能用但其实不可信」。

和 `test_zhenjiang_dataset.py`（校验器契约）的分工：
    - 那个测「校验器能不能拦住坏数据」；
    - 这个测「当前这份数据本身够不够干净」，是数据侧的护栏。

断言的依据来自 D1/D2 的工作口径：每条数据都要能追到高德条目，
酒店价格必须说明是档位参考价，餐厅营业时间要能覆盖它被安排的餐型。
"""

from __future__ import annotations

import csv
import re
from datetime import date
from pathlib import Path

import pytest

from app.data.tools.amap_fill import PINS
from app.data.validate_zhenjiang import AREAS
from app.data.zhenjiang import DATA_DIR

AMAP_PLACE_RE = re.compile(r"^https://www\.amap\.com/place/[A-Za-z0-9]+$")
WINDOW_RE = re.compile(r"(\d{1,2}):(\d{2})\s*[-–]\s*(\d{1,2}):(\d{2})")
TIERS = {"经济型", "舒适型", "豪华型", "民宿"}
MEAL_TYPES = {"breakfast", "lunch", "dinner"}

# 每餐「合理发生」的时间窗，用来判断营业时间是否真的覆盖它
MEAL_WINDOWS = {
    "breakfast": (6 * 60, 10 * 60 + 30),
    "lunch": (11 * 60, 14 * 60),
    "dinner": (17 * 60, 21 * 60),
}

FILES = ("attractions.csv", "hotels.csv", "restaurants.csv")


def load(name: str) -> list[dict[str, str]]:
    with (DATA_DIR / name).open(encoding="utf-8", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


@pytest.fixture(scope="module")
def hotels() -> list[dict[str, str]]:
    return load("hotels.csv")


@pytest.fixture(scope="module")
def restaurants() -> list[dict[str, str]]:
    return load("restaurants.csv")


@pytest.fixture(scope="module")
def attractions() -> list[dict[str, str]]:
    return load("attractions.csv")


def poi_id_of(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1]


def windows(text: str) -> list[tuple[int, int]]:
    """把「周一至周日 11:00-14:00,17:00-21:30」解析成分钟区间。"""
    result = []
    for hour_a, minute_a, hour_b, minute_b in WINDOW_RE.findall(text or ""):
        start = int(hour_a) * 60 + int(minute_a)
        end = int(hour_b) * 60 + int(minute_b)
        # 跨零点（如 05:00-03:00）按营业到次日处理
        if end <= start:
            end += 24 * 60
        result.append((start, end))
    return result


def covers(windows_list: list[tuple[int, int]], meal: str) -> bool:
    low, high = MEAL_WINDOWS[meal]
    return any(start < high and end > low for start, end in windows_list)


# ---------------------------------------------------------------------------
# 1. 不许再出现占位数据
# ---------------------------------------------------------------------------
def test_no_placeholder_rows():
    offenders = []
    for name in FILES:
        for row in load(name):
            text = " ".join(row.values())
            if "示例" in text:
                offenders.append(f"{name}:{row.get('id')}")
    assert offenders == [], f"仍有占位数据：{offenders}"


# ---------------------------------------------------------------------------
# 2. 每条数据都要能追到高德条目
# ---------------------------------------------------------------------------
def test_every_row_traces_to_amap_place():
    bad = []
    for name in FILES:
        for row in load(name):
            url = row.get("source_url", "")
            if not AMAP_PLACE_RE.match(url):
                bad.append(f"{row.get('id')}: {url}")
            # 核实日期必须能解析，防止写成「2026-12-02 上午」
            date.fromisoformat(row.get("last_verified", ""))
    assert bad == [], f"来源不是高德条目页：{bad}"


def test_no_duplicate_poi_reference():
    """同一个 POI 不能既当酒店又当餐厅，也不能两行重复。"""
    seen: dict[str, str] = {}
    duplicates = []
    for name in ("hotels.csv", "restaurants.csv"):
        for row in load(name):
            poi = poi_id_of(row["source_url"])
            if poi in seen:
                duplicates.append(f"{poi} 被 {seen[poi]} 和 {row['id']} 同时引用")
            seen[poi] = row["id"]
    assert duplicates == []


# ---------------------------------------------------------------------------
# 3. 酒店：档位、价格、区县
# ---------------------------------------------------------------------------
def test_hotel_tiers_prices_and_areas(hotels):
    for row in hotels:
        assert row["tier"] in TIERS, row["id"]
        assert int(row["price_per_night"]) > 0, row["id"]
        assert row["area"] in AREAS, f"{row['id']} 区县非法: {row['area']}"


def test_hotel_prices_are_declared_as_band_estimates(hotels):
    """高德没有房价字段，D2 起酒店价一律标成「档位参考价」，不能让人误以为是该店报价。"""
    for row in hotels:
        if row["last_verified"] >= "2026-12-02":
            assert "档位参考价" in row["note"], f"{row['id']} 价格口径没写清: {row['note']}"


# ---------------------------------------------------------------------------
# 4. 餐厅：餐型、人均、营业时间能否覆盖该餐
# ---------------------------------------------------------------------------
def test_restaurant_meal_types_and_prices(restaurants):
    for row in restaurants:
        types = [item for item in row["meal_types"].split("|") if item]
        assert types, row["id"]
        assert set(types) <= MEAL_TYPES, f"{row['id']} 餐型非法: {types}"
        assert int(row["avg_price"]) > 0, row["id"]
        assert row["area"] in AREAS, row["id"]


def test_restaurant_open_hours_cover_meal_types(restaurants):
    """「晚餐店 14:00 关门」这类错，只有靠营业时间能发现。

    只检查有营业时间的行（老数据可能为空，空表示未核实，不当成错）。
    """
    problems = []
    for row in restaurants:
        text = row.get("open_hours", "").strip()
        if not text:
            continue
        parsed = windows(text)
        assert parsed, f"{row['id']} 营业时间解析失败: {text}"
        for meal in row["meal_types"].split("|"):
            if meal and not covers(parsed, meal):
                problems.append(f"{row['id']} {row['name']} 标了 {meal} 但营业时间 {text}")
    assert problems == []


# ---------------------------------------------------------------------------
# 6. 景点配图：https 直链，且「没有就留空」，不许填占位图
# ---------------------------------------------------------------------------
def test_attraction_photos_are_https_and_real(attractions):
    """配图来自高德 POI 实景图。

    要求：有图的一律 https（否则 HTTPS 页面会被混合内容拦掉）；
    没图的允许留空（前端走渐变占位）——但空的比例不能失控。
    """
    with_photo = 0
    for row in attractions:
        url = row.get("photo_url", "").strip()
        if not url:
            continue
        assert url.startswith("https://"), f"{row['id']} 配图不是 https: {url}"
        with_photo += 1
    assert with_photo >= 15, f"配图覆盖太低：{with_photo}/{len(attractions)}"
def test_replaced_rows_match_pinned_choices(hotels, restaurants):
    """数据与 `amap_fill.PINS` 必须一致。

    作用：以后有人手改 CSV 却没改工具（或反过来），这条会立刻红，
    避免「数据和决策记录对不上」这种最难查的漂移。
    """
    by_id = {row["id"]: row for row in [*hotels, *restaurants]}
    mismatched = []
    for row_id, pinned in PINS.items():
        row = by_id.get(row_id)
        assert row is not None, f"PINS 里的 {row_id} 在 CSV 里不存在"
        if poi_id_of(row["source_url"]) != pinned:
            mismatched.append(f"{row_id}: CSV={poi_id_of(row['source_url'])} PINS={pinned}")
    assert mismatched == []


def test_replaced_rows_have_district_level_address_provenance(hotels, restaurants):
    """新换的行都应该是 2026-12-02 核实的，说明它们不是 D1 残留。"""
    for row in [*hotels, *restaurants]:
        if row["id"] in PINS:
            assert row["last_verified"] == "2026-12-02", row["id"]
