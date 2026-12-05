"""把 TripResult 渲染成 ICS（RFC 5545），给日历软件吃。

三个容易踩的坑，这里都处理了：

1. **75 字节折行**：规则按「八位组」算，不是按字符。中文一个字 3 字节，
   如果按字符数折行，中文日历会出现半截乱码。这里按字节切，并保证
   切点不落在多字节字符中间（回退到字符边界）。
2. **时区**：所有时间都用 `TZID=Asia/Shanghai` + 内嵌 VTIMEZONE。
   中国没有夏令时，所以 VTIMEZONE 是固定 +0800——比让各客户端自己猜稳。
3. **事件时间是规则映射**：不是真实门票时段。所以每个事件的描述里都写明
   「时间为建议时段，可自行调整」，避免用户以为这是官方时刻表。

事件安排（每天）：
    07:30 早餐 · 09:00 起依次排景点（每个景点之间留 20 分钟路上时间）
    12:00 午餐（若与景点冲突，景点顺延到 13:30 之后）
    晚餐 18:00 或最后一个景点结束后 30 分钟（取更晚的那个）
    酒店 21:00 入住 → 次日 08:00 退房（只安排住宿的夜晚，一日游没有酒店事件）
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable

from ..dag.context import DayView, TripResult

TZID = "Asia/Shanghai"
PRODID = "-//helloagents-trip-planner//zhenjiang//CN"
# 中国无夏令时：固定 +08:00
TZ_OFFSET = "+0800"
TZ_OFFSET_FROM = "+0800"
TZ_OFFSET_TO = "+0800"

MEAL_LABEL = {"breakfast": "早餐", "lunch": "午餐", "dinner": "晚餐"}
MEAL_TIME = {"breakfast": (7, 30), "lunch": (12, 0), "dinner": (18, 0)}
MEAL_DURATION_MIN = {"breakfast": 30, "lunch": 60, "dinner": 60}

BREAKFAST_MIN = (7, 30)
START_MIN = (9, 0)
LUNCH_WINDOW = (12 * 60, 13 * 60 + 30)  # 12:00–13:30
TRAVEL_GAP_MIN = 20
DINNER_MIN = (18, 0)
HOTEL_CHECKIN_MIN = (21, 0)
HOTEL_CHECKOUT_MIN = (8, 0)


@dataclass(frozen=True)
class IcsEvent:
    uid: str
    summary: str
    start: datetime
    end: datetime
    description: str = ""
    location: str = ""


def escape_text(value: str) -> str:
    """RFC 5545 的 TEXT 转义：反斜杠、分号、逗号、换行。"""
    return (
        (value or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def fold_line(line: str, limit: int = 75) -> str:
    """按字节折行，续行以单个空格开头（空格本身也计入 75 字节）。"""
    raw = line.encode("utf-8")
    if len(raw) <= limit:
        return line

    chunks: list[bytes] = []
    first = True
    while raw:
        cap = limit if first else limit - 1
        chunk = raw[:cap]
        # 截断点可能落在多字节字符中间：一直丢到「这段能完整解码」为止。
        # 只回退续字节(10xxxxxx)是不够的——末尾也可能留下半个首字节。
        while chunk:
            try:
                chunk.decode("utf-8")
                break
            except UnicodeDecodeError:
                chunk = chunk[:-1]
        if not chunk:  # 理论上不会发生（单字符最长 4 字节）
            chunk = raw[:cap]
        chunks.append(chunk)
        raw = raw[len(chunk):]
        first = False
    return "\r\n ".join(chunk.decode("utf-8") for chunk in chunks)


def _dt(day: str, hour: int, minute: int) -> datetime:
    """用 naive datetime 表示「上海本地时间」，格式化时直接写 TZID 形式。"""
    year, month, dom = (int(part) for part in day.split("-"))
    return datetime(year, month, dom, hour, minute)


def _fmt_local(value: datetime) -> str:
    return value.strftime("%Y%m%dT%H%M%S")


def _fmt_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def schedule_day(day: DayView) -> list[IcsEvent]:
    """排出一天的事件。规则见模块注释，保证景点之间不重叠、午餐只出现一次。"""
    events: list[IcsEvent] = []
    date = day.date
    seq = 0

    def next_uid() -> str:
        nonlocal seq
        seq += 1
        return f"{day.date}-{seq}"

    breakfast_start = _dt(date, *BREAKFAST_MIN)
    breakfast_meal = next((meal for meal in day.meals if meal.type == "breakfast"), None)
    if breakfast_meal:
        events.append(
            IcsEvent(
                uid=next_uid(),
                summary=f"早餐 · {breakfast_meal.name}",
                start=breakfast_start,
                end=breakfast_start + timedelta(minutes=MEAL_DURATION_MIN["breakfast"]),
                description=f"人均约 {breakfast_meal.avg_price} 元 · {breakfast_meal.area}",
                location=breakfast_meal.area,
            )
        )

    cursor = _dt(date, *START_MIN)
    lunch = next((meal for meal in day.meals if meal.type == "lunch"), None)
    midnight = _dt(date, 0, 0)
    lunch_start = midnight + timedelta(minutes=LUNCH_WINDOW[0])
    lunch_end = midnight + timedelta(minutes=LUNCH_WINDOW[1])
    lunch_placed = False

    def place_lunch() -> None:
        nonlocal lunch_placed
        if lunch_placed or lunch is None:
            return
        lunch_placed = True
        events.append(
            IcsEvent(
                uid=next_uid(),
                summary=f"午餐 · {lunch.name}",
                start=lunch_start,
                end=lunch_start + timedelta(minutes=MEAL_DURATION_MIN["lunch"]),
                description=f"人均约 {lunch.avg_price} 元 · {lunch.area}",
                location=lunch.area,
            )
        )

    for attraction in day.attractions:
        duration = timedelta(minutes=max(attraction.duration_min, 30))
        # 和午饭撞了：先把午饭放进去，景点顺延
        if not lunch_placed and cursor < lunch_end and cursor + duration > lunch_start:
            place_lunch()
            if cursor < lunch_end:
                cursor = lunch_end
        events.append(
            IcsEvent(
                uid=next_uid(),
                summary=attraction.name,
                start=cursor,
                end=cursor + duration,
                description=(
                    f"门票 {attraction.ticket_price} 元 · 建议 {attraction.duration_min} 分钟"
                    f" · 时间为建议时段，可自行调整"
                ),
                location=attraction.area,
            )
        )
        cursor = cursor + duration + timedelta(minutes=TRAVEL_GAP_MIN)

    place_lunch()

    dinner = next((meal for meal in day.meals if meal.type == "dinner"), None)
    if dinner:
        dinner_start = max(_dt(date, *DINNER_MIN), cursor + timedelta(minutes=30))
        events.append(
            IcsEvent(
                uid=next_uid(),
                summary=f"晚餐 · {dinner.name}",
                start=dinner_start,
                end=dinner_start + timedelta(minutes=MEAL_DURATION_MIN["dinner"]),
                description=f"人均约 {dinner.avg_price} 元 · {dinner.area}",
                location=dinner.area,
            )
        )

    return sorted(events, key=lambda item: item.start)


def build_ics(
    result: TripResult,
    *,
    dtstamp: datetime | None = None,
    trip_id: str = "",
) -> str:
    """生成整份日历。dtstamp 可注入，测试里用它保证输出可复现。"""
    stamp = _fmt_utc(dtstamp or datetime.now(timezone.utc))
    nights = max(result.request.travel_days - 1, 0)

    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:{PRODID}",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-TIMEZONE:{TZID}",
        # 固定 +08:00 的 VTIMEZONE：中国没有夏令时，不需要 RRULE
        "BEGIN:VTIMEZONE",
        f"TZID:{TZID}",
        "BEGIN:STANDARD",
        "DTSTART:19700101T000000",
        f"TZOFFSETFROM:{TZ_OFFSET_FROM}",
        f"TZOFFSETTO:{TZ_OFFSET_TO}",
        "TZNAME:CST",
        "END:STANDARD",
        "END:VTIMEZONE",
    ]

    prefix = trip_id or result.request.start_date
    for day in result.days:
        for event in schedule_day(day):
            lines.extend(
                [
                    "BEGIN:VEVENT",
                    f"UID:{prefix}-{event.uid}",
                    f"DTSTAMP:{stamp}",
                    f"DTSTART;TZID={TZID}:{_fmt_local(event.start)}",
                    f"DTEND;TZID={TZID}:{_fmt_local(event.end)}",
                    f"SUMMARY:{escape_text(event.summary)}",
                ]
            )
            if event.description:
                lines.append(f"DESCRIPTION:{escape_text(event.description)}")
            if event.location:
                lines.append(f"LOCATION:{escape_text(event.location)}")
            lines.append("END:VEVENT")

    # 酒店：只安排真正住宿的夜晚，跨夜到次日 08:00 退房。
    # 起算点取「当天最后结束 + 15 分钟」与 21:00 中更晚的那个，
    # 否则行程排得满时，入住时间会压在最后一个景点上。
    for index in range(min(nights, len(result.days))):
        day = result.days[index]
        if day.hotel is None:
            continue
        day_events = schedule_day(day)
        last_end = max((item.end for item in day_events), default=None)
        base = _dt(day.date, *HOTEL_CHECKIN_MIN)
        start = max(base, last_end + timedelta(minutes=15)) if last_end else base
        end = start + timedelta(hours=11)  # 21:00 → 次日 08:00
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{prefix}-{day.date}-hotel",
                f"DTSTAMP:{stamp}",
                f"DTSTART;TZID={TZID}:{_fmt_local(start)}",
                f"DTEND;TZID={TZID}:{_fmt_local(end)}",
                f"SUMMARY:{escape_text(f'入住 · {day.hotel.name}')}",
                f"DESCRIPTION:{escape_text(f'{day.hotel.tier} · 参考价 {day.hotel.price_per_night} 元/晚')}",
                f"LOCATION:{escape_text(day.hotel.area)}",
                "END:VEVENT",
            ]
        )

    lines.append("END:VCALENDAR")
    # 每行都要折行，并以 CRLF 结尾（RFC 5545 要求 CRLF）
    return "".join(f"{fold_line(line)}\r\n" for line in lines)


def iter_events(result: TripResult) -> Iterable[IcsEvent]:
    """给测试用：把所有日内事件摊平。"""
    for day in result.days:
        yield from schedule_day(day)
