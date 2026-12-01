"""高德校准工具的单测：全部离线，用构造的 POI 与已提交的校准快照。

这里刻意不 mock 网络：`match_row` 之外的部分都是纯函数，覆盖它们就够了；
真正「能不能连上高德」属于人工验证，不该进 CI。
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from app.data.tools.amap_sync import (
    AREA_ALIASES,
    MANUAL_DATA_FIXES,
    MANUAL_PICK,
    apply_entry_to_row,
    branch_hint,
    core_keyword,
    decide_status,
    haversine_m,
    is_usable_poi,
    name_contains,
    pick_best,
    query_variants,
    same_area,
    score_candidate,
    strip_branch,
    TARGETS,
    read_csv,
)
from app.data.zhenjiang import DATA_DIR

SNAPSHOT = DATA_DIR / "_amap_snapshot.json"


def poi(name: str, adname: str, lng: float, lat: float, typecode: str = "110000", **extra):
    """造一条最小可用的 POI。"""
    return {
        "poi_id": extra.get("poi_id", "B0TEST"),
        "name": name,
        "adname": adname,
        "address": extra.get("address", ""),
        "business_area": extra.get("business_area", ""),
        "typecode": typecode,
        "location": [lng, lat],
        "tel": "",
        "cost": "",
        "rating": "",
        "open_time": "",
    }


# ---------------------------------------------------------------------------
# 名字与坐标的归一化
# ---------------------------------------------------------------------------
def test_strip_branch_removes_parenthetical():
    assert strip_branch("汉庭酒店(镇江火车站店)") == "汉庭酒店"
    assert strip_branch("宴春酒楼（大市口店）") == "宴春酒楼"
    # 没有括号就原样返回
    assert strip_branch("镇江国际饭店") == "镇江国际饭店"


def test_branch_hint_keeps_area_name():
    assert branch_hint("汉庭酒店(镇江火车站店)") == "镇江火车站"
    assert branch_hint("镇江国际饭店") == ""


def test_core_keyword_drops_generic_suffix():
    # 「西津渡古街」查不到时退一步查「西津渡」
    assert core_keyword("西津渡古街") == "西津渡"
    assert core_keyword("南山风景区") == "南山"
    # 不能把名字吃掉：整个名字就是后缀时保持原样
    assert core_keyword("古街") == "古街"


def test_query_variants_are_deduped_and_relaxing():
    variants = query_variants("西津渡古街")
    assert variants == ["西津渡古街", "西津渡"]
    # 去重：没有通用后缀时不该出现两个一样的查询词
    assert query_variants("金山寺") == ["金山寺"]


def test_haversine_one_degree_of_latitude():
    # 纬度 1 度约 111 公里，允许 1% 误差
    distance = haversine_m(119.0, 32.0, 119.0, 33.0)
    assert 110_000 < distance < 112_500


# ---------------------------------------------------------------------------
# 候选过滤：公交站、停车场、地名一律不要
# ---------------------------------------------------------------------------
def test_is_usable_rejects_bus_stop_by_name_and_type():
    assert not is_usable_poi(poi("赛珍珠故居(公交站)", "润州区", 119.4, 32.2, "BV11199284"), "attraction")
    assert not is_usable_poi(poi("焦山景区南门停车场", "京口区", 119.4, 32.2, "150904"), "attraction")


def test_is_usable_accepts_multitypecode():
    # 高德会返回 `110205|110202` 这种复合类型，不能因为不是纯数字就丢掉
    assert is_usable_poi(poi("金山寺", "润州区", 119.4, 32.2, "110205|110202"), "attraction")
    # 地名类型（19xxxx）即使名字对也不算景点
    assert not is_usable_poi(poi("焦山", "京口区", 119.4, 32.2, "190203"), "attraction")


def test_restaurant_type_filter():
    assert is_usable_poi(poi("大华面馆", "润州区", 119.4, 32.2, "050100"), "restaurant")
    assert not is_usable_poi(poi("大华面馆", "润州区", 119.4, 32.2, "190203"), "restaurant")


# ---------------------------------------------------------------------------
# 区县判断：镇江新区是功能区
# ---------------------------------------------------------------------------
def test_same_area_handles_functional_zone_alias():
    assert same_area("京口区", "镇江新区")
    assert same_area("镇江新区", "镇江新区")
    assert not same_area("句容市", "润州区")
    assert AREA_ALIASES["镇江新区"] == {"京口区", "丹徒区"}


# ---------------------------------------------------------------------------
# 打分与决策
# ---------------------------------------------------------------------------
def test_parent_poi_beats_child_poi():
    row = {"id": "A006", "name": "焦山", "area": "京口区", "lat": "32.2373", "lng": "119.4786"}
    parent = poi("焦山景区", "京口区", 119.488094, 32.236547, "110202")
    child = poi("焦山景区-松寥山", "京口区", 119.484198, 32.240641, "110000")
    chosen, detail = pick_best([child, parent], row, "attraction")
    assert chosen["name"] == "焦山景区"
    assert detail["total"] > score_candidate(child, row, "attraction")[0]


def test_hotel_brand_mismatch_is_review_not_matched():
    row = {"id": "H006", "name": "镇江国际饭店", "area": "京口区", "lat": "32.2030", "lng": "119.4480"}
    # 同址但换了品牌的酒店：坐标虽然对，名字不是这家，必须交给人看
    other = poi("镇江国际中心桔子水晶酒店", "京口区", 119.454683, 32.204808, "100105")
    chosen, detail = pick_best([other], row, "hotel")
    status, reason = decide_status(chosen, detail, "hotel")
    assert status == "review"
    assert "品牌" in reason


def test_hotel_far_branch_is_review():
    row = {"id": "H002", "name": "格林豪泰(镇江大市口店)", "area": "京口区", "lat": "32.2050", "lng": "119.4500"}
    # 5 公里外的同名分店：品牌对、名字对，但位置不是这一家
    far = poi("格林豪泰酒店(镇江丁卯工业园区吾悦广场店)", "京口区", 119.496625, 32.181074, "100105")
    chosen, detail = pick_best([far], row, "hotel")
    status, reason = decide_status(chosen, detail, "hotel")
    assert status == "review"
    assert "分店" in reason


def test_confident_match_is_matched():
    row = {"id": "R001", "name": "宴春酒楼(大市口店)", "area": "京口区", "lat": "32.2050", "lng": "119.4480"}
    hit = poi("宴春酒楼(大市口店)", "京口区", 119.454332, 32.203014, "050101")
    chosen, detail = pick_best([hit], row, "restaurant")
    assert decide_status(chosen, detail, "restaurant")[0] == "matched"


def test_name_contains_is_not_fuzzy():
    assert name_contains("锦江之星(镇江西津渡店)", "锦江之星品尚(镇江万达广场西津渡酒店)")
    assert not name_contains("镇江国际饭店", "镇江国际中心桔子水晶酒店")


# ---------------------------------------------------------------------------
# 写回：只有 matched 才动 CSV
# ---------------------------------------------------------------------------
def test_apply_writes_coordinates_and_source():
    target = next(item for item in TARGETS if item.kind == "attraction")
    row = {"id": "A001", "name": "金山寺", "area": "润州区", "lat": "32.2240", "lng": "119.4170",
           "coord_source": "manual", "source_url": "https://baike.baidu.com/item/金山寺",
           "last_verified": "2026-10-27"}
    entry = {
        "status": "matched",
        "chosen": poi("金山寺", "润州区", 119.415147, 32.215473, "110205|110202", poi_id="B0FFH6P9L9"),
    }
    updated, changes = apply_entry_to_row(entry, row, target, "2026-12-01")
    assert updated["lat"] == "32.215473"
    assert updated["lng"] == "119.415147"
    assert updated["coord_source"] == "amap"
    assert updated["source_url"] == "https://www.amap.com/place/B0FFH6P9L9"
    assert updated["last_verified"] == "2026-12-01"
    assert set(changes) == {"lat", "lng", "coord_source", "source_url", "last_verified"}


def test_apply_refuses_unmatched_entries():
    target = next(item for item in TARGETS if item.kind == "hotel")
    row = {"id": "H002", "name": "格林豪泰(镇江大市口店)", "area": "京口区",
           "lat": "32.2050", "lng": "119.4500", "last_verified": "2026-10-27", "source_url": ""}
    entry = {"status": "review", "chosen": poi("格林豪泰酒店(镇江丁卯店)", "京口区", 119.5, 32.18)}
    updated, changes = apply_entry_to_row(entry, row, target, "2026-12-01")
    assert changes == []
    assert updated == row


# ---------------------------------------------------------------------------
# 已提交的数据：快照与 CSV 必须自洽
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def snapshot() -> dict:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def test_snapshot_exists_and_covers_every_row(snapshot):
    total = 0
    for target in TARGETS:
        rows, _, _ = read_csv(DATA_DIR / target.filename)
        total += len(rows)
    assert len(snapshot["entries"]) == total
    assert snapshot["city"] == "镇江"


def test_matched_rows_keep_district_consistent(snapshot):
    """已采纳的行，高德区县必须和 CSV 一致（功能区别名除外）。

    这条测试的作用：以后谁改了 area 却没重新校准，会当场红。
    """
    mismatched = []
    for entry in snapshot["entries"]:
        if entry["status"] != "matched" or not entry.get("chosen"):
            continue
        # 手工订正过的行在快照里记录的是订正前的区县，不算不一致
        if entry["id"] in MANUAL_DATA_FIXES:
            continue
        csv_area, adname = entry["csv_area"], entry["chosen"]["adname"]
        if not same_area(adname, csv_area):
            mismatched.append((entry["id"], csv_area, adname))
    assert mismatched == []


def test_applied_rows_carry_amap_provenance(snapshot):
    """写回的行必须有 amap 来源：坐标来源、核实日期、POI 链接三者齐全。"""
    by_id = {entry["id"]: entry for entry in snapshot["entries"]}
    snapshot_day = date.fromisoformat(snapshot["generated_at"][:10])
    for target in TARGETS:
        rows, _, _ = read_csv(DATA_DIR / target.filename)
        for row in rows:
            entry = by_id[row["id"]]
            if entry["status"] != "matched":
                continue
            assert row["source_url"].startswith("https://www.amap.com/place/"), row["id"]
            # 核实日期不能早于这次校准，防止有人改回旧值
            assert date.fromisoformat(row["last_verified"]) >= snapshot_day, row["id"]
            if "coord_source" in row:
                assert row["coord_source"] == "amap", row["id"]


def test_matched_pois_are_visitable_types(snapshot):
    """采纳的 POI 不能是公交站/停车场（历史上真的配错过）。"""
    for entry in snapshot["entries"]:
        if entry["status"] != "matched" or not entry.get("chosen"):
            continue
        assert is_usable_poi(entry["chosen"], entry["kind"]), entry["id"]


def test_manual_picks_are_recorded(snapshot):
    """人工指定的两条必须留下理由，避免以后被当成自动匹配结果。"""
    by_id = {entry["id"]: entry for entry in snapshot["entries"]}
    for trip_id, wanted in MANUAL_PICK.items():
        entry = by_id[trip_id]
        assert entry["status"] == "matched"
        assert entry["reason"] == "人工指定父级 POI"
        assert entry["chosen"]["name"] == wanted
