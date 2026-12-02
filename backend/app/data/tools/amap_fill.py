"""按「区县 + 档位/餐型」从高德挑选真实 POI，替换数据集里的占位条目。

和 `amap_sync.py` 的分工：
    - `amap_sync` 是「我有一条数据，找它的高德条目」（校准已有条目）；
    - `amap_fill` 是「我要一个某区县的经济型酒店/某餐型的餐厅」（补空缺）。

后者不能靠名字匹配，必须靠「区域 + 类型 + 有没有人均/营业时间」来筛，
选出来的候选先打印给人看，确认后用 `--pin R006=B0FF...` 固定，避免每次重跑漂移。

用法（在 backend 目录下）：
    python -m app.data.tools.amap_fill --explore          # 打印每个缺口的候选
    python -m app.data.tools.amap_fill --apply            # 按候选/固定项写回 CSV
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from .amap_sync import AmapClient, is_usable_poi, read_csv, same_area, write_csv
from ..zhenjiang import DATA_DIR

HOTEL_FILE = "hotels.csv"
RESTAURANT_FILE = "restaurants.csv"
REPORT_PATH = DATA_DIR / "_amap_fill.md"

HOTEL_TYPES = "100000"
RESTAURANT_TYPES = "050000"


@dataclass(frozen=True)
class FillSpec:
    """一个待补的行：要保持哪一列不变，以及用什么关键词去找。"""

    kind: str
    row_id: str
    area: str
    queries: tuple[str, ...]
    tier: str = ""
    meal_types: tuple[str, ...] = ()
    # 名字里出现这些词会加分；用来表达「这家店是不是这个意思」
    name_hits: tuple[str, ...] = field(default_factory=tuple)
    # 高德没有房价字段，酒店价只能用「档位参考价」，这里给每档一个数
    price: int = 0


# 档位参考价：这是**档位**的参考价，不是该店报价，写进 note 里明确说明
HOTEL_PRICE_BAND = {"经济型": 220, "舒适型": 350, "豪华型": 600, "民宿": 300}


# 14 个缺口的搜索方案。区县和档位/餐型都是**不能变**的硬约束，
# 变了会让规划器的「同区就餐/按档位选酒店」失效。
SPECS: tuple[FillSpec, ...] = (
    # ---- 酒店：7 家（4 家查无此店 + 3 家占位） ----
    FillSpec("hotel", "H002", "京口区", ("如家酒店", "锦江之星", "莫泰酒店"), tier="经济型", name_hits=("如家", "锦江之星", "莫泰"), price=200),
    FillSpec("hotel", "H005", "京口区", ("全季酒店", "桔子酒店", "维也纳酒店"), tier="舒适型", name_hits=("全季", "桔子", "维也纳"), price=380),
    FillSpec("hotel", "H006", "京口区", ("五星级酒店", "皇冠假日", "大酒店"), tier="豪华型", name_hits=("酒店", "饭店", "皇冠"), price=600),
    # 高德把「镇江新区」报成京口区，所以这条要靠名字/地址里的大港、新区来锁范围
    FillSpec("hotel", "H009", "镇江新区", ("大港 酒店", "镇江新区 酒店", "华美达"), tier="舒适型", name_hits=("大港", "华美达", "新区"), price=300),
    FillSpec("hotel", "H007", "润州区", ("民宿", "西津渡 民宿", "客栈"), tier="民宿", name_hits=("民宿", "客栈", "小院"), price=280),
    FillSpec("hotel", "H008", "丹徒区", ("民宿", "南山 民宿", "农家乐"), tier="民宿", name_hits=("民宿", "客栈", "山庄"), price=350),
    FillSpec("hotel", "H010", "句容市", ("茅山 温泉酒店", "茅山 度假酒店", "句容 酒店"), tier="舒适型", name_hits=("温泉", "度假", "酒店"), price=400),
    # ---- 餐厅：7 家（全是占位） ----
    FillSpec("restaurant", "R006", "京口区", ("镇江菜", "本帮菜", "酒楼"), meal_types=("lunch", "dinner"), name_hits=("酒楼", "饭店", "菜馆")),
    FillSpec("restaurant", "R007", "润州区", ("宴请", "酒楼", "大酒店 餐厅"), meal_types=("lunch", "dinner"), name_hits=("酒楼", "饭店", "酒店")),
    FillSpec("restaurant", "R008", "润州区", ("西津渡 茶馆", "小吃", "茶楼"), meal_types=("lunch", "dinner"), name_hits=("茶", "小吃")),
    FillSpec("restaurant", "R009", "句容市", ("茅山 农家菜", "农家菜", "土菜馆"), meal_types=("lunch", "dinner"), name_hits=("农家", "土菜", "山庄")),
    FillSpec("restaurant", "R010", "扬中市", ("河豚", "江鲜", "刀鱼"), meal_types=("lunch", "dinner"), name_hits=("河豚", "江鲜", "渔")),
    # 远郊县市要带地名检索，否则高德只返回镇江城区
    FillSpec("restaurant", "R011", "丹阳市", ("丹阳 快餐", "丹阳 面馆", "丹阳 小吃"), meal_types=("breakfast", "lunch"), name_hits=("快餐", "面", "小吃")),
    FillSpec("restaurant", "R012", "润州区", ("锅盖面", "面馆", "小吃"), meal_types=("breakfast", "lunch"), name_hits=("锅盖面", "面馆")),
)

# 人工确认后固定的选择：row_id -> poi_id。写死在这里保证重跑结果一致。
# 选的原则：区县对、档位/餐型对、名字是真店、地址具体、营业时间覆盖该餐。
PINS: dict[str, str] = {
    # 酒店：城区两家里程碑位，句容选茅山温泉，新区的华美达是唯一在新区核心的舒适型
    "H002": "B0FFHJXR2W",  # 锦江之星(镇江江苏大学店) 京口区 学府路59号
    "H005": "B0L1T61Q4S",  # 镇江国际中心桔子水晶酒店 京口区 解放路218号
    "H006": "B01FF0OE0V",  # 镇江兆和皇冠假日酒店 京口区 长江路27号
    "H009": "B0I02AHODQ",  # 镇江大港新区华美达酒店 大港新区通港路96号
    "H007": "B0L22YZ479",  # 梦雅轻奢影院民宿(镇江火车站万达店) 润州区 黄山西路19号
    "H008": "B0HB37AJYT",  # 镇江林间小筑民宿 丹徒区 石马镇邹家村16号
    "H010": "B0FFLKVD5X",  # 茅山温泉假日度假酒店 句容市 茅山镇句茅路88号
    # 餐厅：优先「本地菜系 + 营业时间覆盖该餐」
    "R006": "B01FF012HR",  # 永安鱼庄·镇江菜(东吴路总店) 京口区 人均98
    "R007": "B0FFF5UXBB",  # 美华镇江宴 润州区 大西路476号 人均193
    "R008": "B01FF0OGAH",  # 茶肆(西津渡店) 润州区 西津渡古街24号 人均64
    "R009": "B0H0CDXW73",  # 梅记缘土菜馆(万福山庄店) 句容市 茅山镇 人均50
    "R010": "B01FF0OGAY",  # 广德河豚馆 扬中市 三茅镇 人均269
    "R011": "B0JGR54VUF",  # 张嫂子镇江锅盖面(丹阳店) 丹阳市 06:00-14:00 人均29
    "R012": "B01FF01V0K",  # 镇南锅盖面馆(解放路店) 润州区 06:00-14:30 人均29
}


def _type_ok(spec: FillSpec) -> str:
    return HOTEL_TYPES if spec.kind == "hotel" else RESTAURANT_TYPES


def _name_score(poi: dict[str, Any], spec: FillSpec) -> int:
    name = poi.get("name", "")
    return sum(15 for hit in spec.name_hits if hit in name)


def _candidate_score(poi: dict[str, Any], spec: FillSpec) -> int:
    """候选打分：名字命中 > 有人均/有营业时间 > 其他。"""
    score = 50 + _name_score(poi, spec)
    if poi.get("cost"):
        score += 10
    if poi.get("open_time"):
        score += 5
    # 明显的连锁/景区词加分，避免选到「XX酒店大堂」「XX酒楼宴会厅」这类附属点
    if re.search(r"(大堂|宴会厅|前台|停车场|售票|入口)", poi.get("name", "")):
        score -= 40
    return score


def _fetch(spec: FillSpec, client: AmapClient) -> list[dict[str, Any]]:
    """按查询词抓候选，只留「同区县 + 类型可用」的。"""
    found: dict[str, dict[str, Any]] = {}
    for query in spec.queries:
        for poi in client.search(query, types=_type_ok(spec)):
            if poi["poi_id"] in found:
                continue
            if not is_usable_poi(poi, spec.kind):
                continue
            # 镇江新区是功能区，高德只报京口/丹徒，所以还得靠地址里的「大港/新区」锁范围
            if not same_area(poi.get("adname", ""), spec.area):
                continue
            if spec.area == "镇江新区" and not re.search(
                r"大港|新区", poi.get("address", "") + poi.get("name", "")
            ):
                continue
            found[poi["poi_id"]] = poi
    ranked = sorted(found.values(), key=lambda item: _candidate_score(item, spec), reverse=True)
    return ranked[:5]


def _fmt(poi: dict[str, Any], spec: FillSpec) -> str:
    return (
        f"{_candidate_score(poi, spec):>3} | {poi['name'][:26]:<28} | {poi['poi_id']:<12} | "
        f"人均={poi.get('cost') or '-':<6} | 营业={poi.get('open_time') or '-':<24} | {poi.get('address','')[:18]}"
    )


def explore(client: AmapClient) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    for spec in SPECS:
        cands = _fetch(spec, client)
        result[spec.row_id] = cands
        title = f"{spec.row_id} {spec.kind} {spec.area} {spec.tier or '/'.join(spec.meal_types)}"
        print(f"\n== {title} ==")
        if not cands:
            print("   （无同区县候选，需要换关键词）")
        for poi in cands:
            print("   " + _fmt(poi, spec))
    return result


def pick(spec: FillSpec, cands: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not cands:
        return None
    pinned = PINS.get(spec.row_id)
    if pinned:
        for poi in cands:
            if poi["poi_id"] == pinned:
                return poi
        return None
    return cands[0]


def apply(cands_by_row: dict[str, list[dict[str, Any]]], verified_on: str, out_dir: Path | None = None) -> list[str]:
    """把选中的候选写回两张 CSV，返回变更摘要。"""
    plans = {HOTEL_FILE: [], RESTAURANT_FILE: []}
    for spec in SPECS:
        chosen = pick(spec, cands_by_row.get(spec.row_id, []))
        plans[HOTEL_FILE if spec.kind == "hotel" else RESTAURANT_FILE].append((spec, chosen))

    changed: list[str] = []
    for filename, items in plans.items():
        path = (out_dir / filename) if out_dir else (DATA_DIR / filename)
        if out_dir:
            out_dir.mkdir(parents=True, exist_ok=True)
        # 读始终从仓库里读：即使输出到临时目录，输入还是那份「原始数据」
        rows, fieldnames, newline = read_csv(DATA_DIR / filename)
        index = {row["id"]: row for row in rows}
        for spec, poi in items:
            row = index.get(spec.row_id)
            if row is None:
                continue
            if poi is None:
                changed.append(f"{spec.row_id}: 未找到候选，保持原样")
                continue
            lng, lat = poi["location"]
            row["name"] = poi["name"]
            row["lat"] = f"{lat:.6f}"
            row["lng"] = f"{lng:.6f}"
            row["area"] = spec.area
            row["source_url"] = f"https://www.amap.com/place/{poi['poi_id']}"
            row["last_verified"] = verified_on
            if spec.kind == "hotel":
                row["tier"] = spec.tier
                price = spec.price or HOTEL_PRICE_BAND.get(spec.tier, 300)
                row["price_per_night"] = str(price)
                # 高德不提供房价，所以这里只说清楚「这个数是什么」，
                # 不能让读者以为是这家店的实际报价
                row["note"] = (
                    f"房价为{spec.tier}档位参考价，非该店报价；"
                    f"名称与坐标已于 {verified_on} 按高德条目核实"
                )
            else:
                row["meal_types"] = "|".join(spec.meal_types)
                row["avg_price"] = str(int(float(poi["cost"]))) if poi.get("cost") else row["avg_price"]
                row["tags"] = _restaurant_tags(poi, spec)
                if "open_hours" not in fieldnames:
                    fieldnames.append("open_hours")
                row["open_hours"] = poi.get("open_time") or ""
                row["note"] = (
                    f"人均来自高德 {poi['cost']}，核实于 {verified_on}"
                    if poi.get("cost")
                    else f"人均待核实，核实于 {verified_on}"
                )
            changed.append(f"{spec.row_id}: {row['name']} ({poi['poi_id']})")
        write_csv(path, rows, fieldnames, newline)
    return changed


def _restaurant_tags(poi: dict[str, Any], spec: FillSpec) -> str:
    """标签决定「是不是本地特色」，所以按语义给，不用高德的菜名串。

    「镇江菜」只作兜底：一家句容土菜馆不该被标成镇江菜。
    """
    name = poi.get("name", "")
    tags: list[str] = []

    def add(tag: str) -> None:
        if tag not in tags:
            tags.append(tag)

    for keyword, tag in (
        ("锅盖面", "锅盖面"),
        ("河豚", "河豚"),
        ("江鲜", "江鲜"),
        ("农家", "农家菜"),
        ("土菜", "农家菜"),
        ("茶", "茶点"),
        ("宴", "宴请"),
    ):
        if keyword in name:
            add(tag)

    if not tags and any(key in name for key in ("镇江", "酒楼", "饭店", "菜馆")):
        add("镇江菜")
    if not tags:
        add("本地菜")
    return "|".join(tags[:3])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="按区县/档位从高德补全占位条目")
    parser.add_argument("--explore", action="store_true", help="只打印候选，不写文件")
    parser.add_argument("--apply", action="store_true", help="按候选/固定项写回 CSV")
    parser.add_argument("--verified-on", default="", help="写回的 last_verified 日期，默认今天")
    parser.add_argument(
        "--out-dir",
        default="",
        help="把结果 CSV 写到指定目录而不是原地覆盖（在受限环境里用：先写临时目录，再人工落盘）",
    )
    parser.add_argument("--pin", action="append", default=[], metavar="ROW_ID=POI_ID", help="固定某行的选择")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    for item in args.pin:
        if "=" not in item:
            print(f"[FAIL] --pin 格式应为 ROW_ID=POI_ID: {item}", file=sys.stderr)
            return 2
        row_id, poi_id = item.split("=", 1)
        PINS[row_id.strip()] = poi_id.strip()

    from ...config import get_settings

    client = AmapClient(get_settings().amap_api_key, sleep_s=0.2)
    cands = explore(client)

    if not args.apply:
        return 0

    verified_on = args.verified_on or date.today().isoformat()
    out_dir = Path(args.out_dir) if args.out_dir else None
    changed = apply(cands, verified_on, out_dir)
    print("\n== 写回 ==")
    for line in changed:
        print("  " + line)

    report_path = (out_dir / REPORT_PATH.name) if out_dir else REPORT_PATH
    sections: list[str] = []
    for spec in SPECS:
        body = "\n".join(
            f"{_candidate_score(p, spec):>3} | {p['name']} | {p['poi_id']} | 人均={p.get('cost') or '-'} | 营业={p.get('open_time') or '-'}"
            for p in cands.get(spec.row_id, [])
        )
        chosen = PINS.get(spec.row_id, "（自动）")
        sections.append(
            f"## {spec.row_id} · {spec.kind} · {spec.area} · {spec.tier or '/'.join(spec.meal_types)}\n"
            f"固定选择：{chosen}\n\n```\n{body}\n```"
        )
    report_path.write_text("# 补全候选报告\n\n" + "\n\n".join(sections) + "\n", encoding="utf-8")
    print(f"[OK] 报告写入 {REPORT_PATH.name}，校准日期 {verified_on}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
