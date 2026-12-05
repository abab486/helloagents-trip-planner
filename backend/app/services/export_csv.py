"""把预算明细导成 CSV，给 Excel 打开。

两个细节决定「能不能用」：

1. **utf-8-sig（带 BOM）**：Excel 打开不带 BOM 的 UTF-8 中文会乱码。
   这不是洁癖，是 Windows 用户第一次打开就看到乱码的直接原因。
2. **CRLF 行尾**：Excel 对 LF 的兼容性看版本，CRLF 是通用稳妥值。

内容上除了逐条明细，尾部还要有「四类小计 / 总额 / 预算上限 / 超支」，
因为用户导出多半是为了对账，而不是为了看列表。
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from ..dag.context import TripResult

BOM = "\ufeff"
CATEGORY_LABEL = {
    "attraction": "景点门票",
    "hotel": "住宿",
    "meal": "餐饮",
    "transport": "市内交通",
}
SOURCE_LABEL = {
    "csv": "数据表",
    "default": "规则默认",
    "amap": "高德条目",
}
HEADER = ["类别", "项目", "金额(元)", "来源", "说明"]


@dataclass(frozen=True)
class CsvExport:
    """导出结果：内容 + 文件名。文件名带中文，由接口层编码。"""

    content: bytes
    filename: str


def build_csv(result: TripResult, *, trip_id: str = "") -> CsvExport:
    budget = result.budget
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")

    writer.writerow([f"镇江行程 {result.request.start_date} 至 {result.request.end_date}"])
    writer.writerow([f"天数 {result.request.travel_days} 天 · 出行人数口径：{result.request.party}"])
    if trip_id:
        writer.writerow([f"行程编号 {trip_id}"])
    writer.writerow([])

    writer.writerow(HEADER)
    for line in budget.lines:
        writer.writerow(
            [
                CATEGORY_LABEL.get(line.category, line.category),
                line.name,
                line.amount,
                SOURCE_LABEL.get(line.source, line.source),
                line.detail,
            ]
        )

    writer.writerow([])
    writer.writerow(["汇总", "", "", "", ""])
    for category, amount in budget.summary().items():
        if category == "total":
            continue
        writer.writerow([CATEGORY_LABEL.get(category, category), "小计", amount, "", ""])
    writer.writerow(["总计", "", budget.total, "", ""])
    if budget.budget_limit is not None:
        writer.writerow(["预算上限", "", budget.budget_limit, "", ""])
        if budget.over_budget > 0:
            writer.writerow(["超出预算", "", budget.over_budget, "", "建议改期、降档或减少景点"])
        else:
            writer.writerow(["预算结余", "", budget.budget_limit - budget.total, "", ""])
    else:
        writer.writerow(["预算上限", "", "未设置", "", ""])

    writer.writerow([])
    writer.writerow(["说明", "价格为参考价，出行前请以景区/酒店/餐厅当日公示为准"])
    writer.writerow(["说明", "事件时间为建议时段，可自行调整"])

    content = (BOM + buffer.getvalue()).encode("utf-8")
    filename = f"镇江行程_{result.request.start_date}.csv"
    return CsvExport(content=content, filename=filename)
