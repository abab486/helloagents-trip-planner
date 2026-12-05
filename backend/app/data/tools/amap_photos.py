"""给景点补「高德实景图」：place/detail → photos[0].url。

为什么不用 Unsplash：
    Unsplash 是按关键词搜，「金山寺 China landmark」搜出来往往是随便一座中国寺庙；
    而高德 POI 自带的照片就是该景点实景。对「可信」这个定位，宁可没有图，
    也不要挂一张别处的图。

产物：`attractions.csv` 增加一列 `photo_url`（没有图的留空，前端走渐变占位）。
图片地址统一成 https，避免将来页面走 HTTPS 时被混合内容拦掉。

用法（在 backend 目录下）：
    python -m app.data.tools.amap_photos --dry-run     # 只看覆盖率，不写文件
    python -m app.data.tools.amap_photos --apply       # 原地写回 CSV
    python -m app.data.tools.amap_photos --apply --out-dir /tmp/x   # 受限环境先写临时目录
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .amap_sync import AmapClient, read_csv, write_csv
from ..zhenjiang import DATA_DIR

ATTRACTIONS = "attractions.csv"
PHOTO_COLUMN = "photo_url"


def poi_id_from_source_url(url: str) -> str:
    """从 https://www.amap.com/place/B0FF... 里取出 POI ID。"""
    return (url or "").rstrip("/").rsplit("/", 1)[-1]


def pick_photo(photos: list[str]) -> str:
    """取第一张可用照片，统一 https。"""
    for url in photos or []:
        if url:
            return url.replace("http://", "https://")
    return ""


def run(args: argparse.Namespace) -> int:
    from ...config import get_settings

    rows, fieldnames, newline = read_csv(DATA_DIR / ATTRACTIONS)
    if PHOTO_COLUMN not in fieldnames:
        fieldnames.append(PHOTO_COLUMN)

    client = AmapClient(get_settings().amap_api_key, sleep_s=args.sleep)
    filled = 0
    for row in rows:
        poi_id = poi_id_from_source_url(row.get("source_url", ""))
        if not poi_id:
            print(f"  {row['id']} 没有 POI ID，跳过")
            continue
        try:
            detail = client.detail(poi_id)
        except RuntimeError as exc:
            print(f"  {row['id']} 查询失败：{exc}")
            continue
        url = pick_photo((detail or {}).get("photos", []))
        row[PHOTO_COLUMN] = url
        if url:
            filled += 1
        print(f"  {row['id']} {row['name'][:10]:<12} {'OK' if url else '无图'}")

    print(f"\n有图 {filled}/{len(rows)}")
    if args.dry_run:
        return 0

    target_dir = Path(args.out_dir) if args.out_dir else DATA_DIR
    if args.out_dir:
        target_dir.mkdir(parents=True, exist_ok=True)
    write_csv(target_dir / ATTRACTIONS, rows, fieldnames, newline)
    print(f"[OK] 写回 {target_dir / ATTRACTIONS}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="给景点补高德实景图")
    parser.add_argument("--apply", action="store_true", help="写回 CSV")
    parser.add_argument("--dry-run", action="store_true", help="只打印覆盖率")
    parser.add_argument("--out-dir", default="", help="写到指定目录而不是原地覆盖")
    parser.add_argument("--sleep", type=float, default=0.2)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.apply and args.dry_run:
        print("[FAIL] --apply 与 --dry-run 不能同时用", file=sys.stderr)
        return 2
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
