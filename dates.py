"""Civil calendar and explicit lunar occurrences; no inferred lunar dates."""

import re
from calendar import monthrange
from datetime import UTC, date, datetime, time, timedelta

from lunar_python import Lunar, Solar

ISO_TIME = r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?"
CLOCK = (
    r"(?:凌晨|早上|清晨|上午|中午|下午|晚上|傍晚)?\s*"
    r"(?:\d{1,2}|[零〇一二两三四五六七八九十]{1,3})(?::\d{1,2}|点(?:\d{1,2}分?|半)?)"
)
CHAT_TIME = (
    r"(?:(?:(?:下周|下星期|周|星期)[一二三四五六日天]|前天|今天|明天|后天|今晚|明晚|明早|明晨)\s*"
    rf"|\d{{2}}-\d{{2}}\s+)?{CLOCK}"
)
COMMAND_TIME = rf"(?:{ISO_TIME}|{CHAT_TIME})"

LUNAR_HOLIDAYS = {
    (1, 1): "春节",
    (1, 15): "元宵节",
    (5, 5): "端午节",
    (7, 7): "七夕",
    (8, 15): "中秋节",
    (9, 9): "重阳节",
    (12, 8): "腊八节",
}
SOLAR_HOLIDAYS = {
    (1, 1): "元旦",
    (2, 14): "情人节",
    (3, 8): "妇女节",
    (5, 1): "劳动节",
    (6, 1): "儿童节",
    (10, 1): "国庆节",
}


def civil_context(day, config):
    solar = Solar.fromYmd(day.year, day.month, day.day)
    lunar = solar.getLunar()
    names = []
    if config.enable_solar_terms and lunar.getJieQi():
        names.append(lunar.getJieQi())
    if config.enable_traditional_lunar_holidays:
        name = LUNAR_HOLIDAYS.get((lunar.getMonth(), lunar.getDay()))
        if name:
            names.append(name)
        next_lunar = solar.next(1).getLunar()
        if next_lunar.getMonth() == 1 and next_lunar.getDay() == 1:
            names.append("除夕")
    if config.enable_solar_holidays and (day.month, day.day) in SOLAR_HOLIDAYS:
        names.append(SOLAR_HOLIDAYS[(day.month, day.day)])
    return {
        "lunar": lunar.toString(),
        "lunar_short": lunar.getMonthInChinese() + "月" if lunar.getDay() == 1 else lunar.getDayInChinese(),
        "lunar_month_day": lunar.getMonthInChinese() + "月" + lunar.getDayInChinese(),
        "solar_term": lunar.getJieQi() if config.enable_solar_terms else "",
        "names": list(dict.fromkeys(names)),
    }


def occurrence(entry, day):
    if entry.calendar == "solar":
        original = date.fromisoformat(entry.date)
        if not entry.yearly:
            return original
        for year in range(day.year, min(9999, day.year + 9)):
            try:
                target = original.replace(year=year)
            except ValueError:
                continue
            if target >= day:
                return target
        return None
    year, month, number = map(int, entry.date.split("-"))
    years = range(day.year - 1, day.year + 3) if entry.yearly else [year]
    for candidate in years:
        try:
            converted = Lunar.fromYmd(candidate, -month if entry.leap_month else month, number).getSolar()
            target = date(converted.getYear(), converted.getMonth(), converted.getDay())
        except Exception:
            continue
        if not entry.yearly or target >= day:
            return target
    return None


def parse_time(value, now):
    """Resolve a chat time or normalize an existing local or offset timestamp."""
    if not value:
        return ""
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text)
        return (parsed.replace(tzinfo=now.tzinfo) if parsed.tzinfo is None else parsed).isoformat()
    except ValueError:
        pass
    target = now.date()
    explicit_weekday = False
    explicit_day = False
    month_day = None
    match = re.match(r"^(下周|下星期|周|星期)([一二三四五六日天])\s*", text)
    if match:
        weekday = "一二三四五六日".index(match[2].replace("天", "日"))
        delta = (weekday - now.weekday()) % 7
        if match[1] in ("下周", "下星期"):
            delta = (7 - now.weekday()) + weekday
        target += timedelta(days=delta)
        explicit_weekday = True
        text = text[match.end() :]
    else:
        match = re.match(r"^(前天|今天|明天|后天|今晚|明晚|明早|明晨)\s*", text)
        if match:
            explicit_day = True
            target += timedelta(
                days={
                    "前天": -2,
                    "今天": 0,
                    "今晚": 0,
                    "明天": 1,
                    "明晚": 1,
                    "明早": 1,
                    "明晨": 1,
                    "后天": 2,
                }[match[1]]
            )
            if match[1] in ("今晚", "明晚"):
                text = "晚上" + text[match.end() :]
            elif match[1] in ("明早", "明晨"):
                text = "早上" + text[match.end() :]
            else:
                text = text[match.end() :]
        else:
            match = re.match(r"^(\d{2})-(\d{2})\s+", text)
            if match:
                try:
                    month_day = date(2000, int(match[1]), int(match[2]))
                except ValueError as exc:
                    raise ValueError("日期不存在，请检查月份和日期") from exc
                text = text[match.end() :]

    digit = {
        "零": 0,
        "〇": 0,
        "一": 1,
        "二": 2,
        "两": 2,
        "三": 3,
        "四": 4,
        "五": 5,
        "六": 6,
        "七": 7,
        "八": 8,
        "九": 9,
    }

    def number(raw):
        if raw.isdecimal():
            return int(raw)
        if raw == "十":
            return 10
        if "十" in raw:
            tens, ones = raw.split("十", 1)
            return (digit[tens] if tens else 1) * 10 + (digit[ones] if ones else 0)
        return digit[raw]

    match = re.fullmatch(
        r"(凌晨|早上|清晨|上午|中午|下午|晚上|傍晚)?\s*(\d{1,2}|[零〇一二两三四五六七八九十]{1,3})(?::(\d{1,2})|点(?:(\d{1,2})分?|半)?)",
        text,
    )
    if not match:
        raise ValueError("时间请用 今天/明天 20:00、12-01 09:30、周五晚上8点 或 ISO 日期")
    try:
        hour = number(match[2])
    except KeyError as exc:
        raise ValueError("无法识别小时，请用 0–24 的数字") from exc
    minute = int(match[3] or match[4] or (30 if text.endswith("半") else 0))
    if hour > 24 or minute > 59:
        raise ValueError("小时必须为 0–24，分钟必须为 0–59")
    if match[1] in ("下午", "傍晚", "晚上") and hour == 12 and match[1] != "下午":
        target += timedelta(days=1)
        hour = 0
    elif match[1] in ("下午", "傍晚", "晚上") and 0 < hour < 12:
        hour += 12
    elif match[1] in ("下午", "傍晚", "晚上") and hour > 12:
        raise ValueError("下午或晚上请填写 1–12 点")
    if match[1] == "中午" and hour < 11:
        hour += 12
    if match[1] in ("凌晨", "早上", "清晨") and hour == 12:
        hour = 0
    if hour == 24:
        if minute:
            raise ValueError("24 点只能表示 24:00")
        target += timedelta(days=1)
        hour = 0
    if match[1] in ("凌晨", "早上", "清晨", "上午") and hour > 11:
        raise ValueError("上午小时须为 0–12")
    if match[1] in ("下午", "傍晚", "晚上") and hour > 23:
        raise ValueError("下午或晚上小时超出范围")
    parsed = datetime(target.year, target.month, target.day, hour, minute, tzinfo=now.tzinfo)
    if month_day:
        for year in range(now.year, min(now.year + 9, 10000)):
            try:
                candidate = month_day.replace(year=year)
            except ValueError:
                continue
            candidate = datetime.combine(candidate + (target - now.date()), parsed.timetz())
            if candidate >= now:
                return candidate.isoformat()
        raise ValueError("找不到下一次有效日期，请指定完整年月日")
    if explicit_weekday and parsed <= now:
        parsed += timedelta(days=7)
    elif parsed < now:
        if explicit_day:
            raise ValueError("指定的时间已经过去，请填写未来时间")
        parsed += timedelta(days=1)
    return parsed.isoformat()


def structured_time(value, now, *, in_minutes=None, in_days=None, at_time=""):
    if in_minutes is not None:
        if (
            value
            or in_days is not None
            or at_time
            or type(in_minutes) is not int
            or not 0 <= in_minutes <= 525600
        ):
            raise ValueError("in_minutes 必须单独使用，填写 0 至 525600 的整数")
        return (now.astimezone(UTC) + timedelta(minutes=in_minutes)).astimezone(now.tzinfo).isoformat()
    if in_days is not None or at_time:
        if (
            value
            or type(in_days) is not int
            or not 0 <= in_days <= 365
            or not re.fullmatch(r"\d{2}:\d{2}", at_time)
        ):
            raise ValueError("请同时填写 in_days（0 至 365）和 at_time（HH:MM）")
        try:
            parsed = datetime.combine(now.date() + timedelta(days=in_days), time.fromisoformat(at_time))
        except ValueError as exc:
            raise ValueError("请检查时刻，使用 00:00 到 23:59") from exc
    elif value and re.fullmatch(CHAT_TIME, value):
        parsed = datetime.fromisoformat(parse_time(value, now)).replace(tzinfo=None)
    elif value:
        if not re.fullmatch(ISO_TIME, value):
            raise ValueError("请同时填写日期和时刻，例如 02-29 09:00、明晚八点或 YYYY-MM-DD HH:MM")
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("日期或时刻不存在，请检查年月日与时间") from exc
    else:
        return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=now.tzinfo)
        utc = parsed.astimezone(UTC)
        if utc.astimezone(now.tzinfo).replace(tzinfo=None) != parsed.replace(tzinfo=None):
            raise ValueError("该本地时间不存在，请填写带实际时区偏移的时间")
        if parsed.replace(fold=1).utcoffset() != parsed.utcoffset():
            raise ValueError("该本地时间有两个时区偏移，请明确指定其中一个")
    if parsed.astimezone(UTC) < now.astimezone(UTC):
        raise ValueError("指定的时间已经过去，请填写未来时间")
    return parsed.isoformat()


def end_time(value, start, now):
    if start and value and re.fullmatch(CLOCK, value):
        return structured_time(value, datetime.fromisoformat(start).astimezone(now.tzinfo))
    return structured_time(value, now)


def repeated_times(start, end, repeat, count, now):
    if type(count) is not int or repeat not in ("none", "daily", "weekly", "monthly"):
        raise ValueError("请选择不重复、每天、每周或每月，并填写整数次数")
    if repeat == "none" and count == 1:
        return [(start, end)]
    if not start or not end or repeat == "none" or not 2 <= count <= 12:
        raise ValueError("重复待办需要起止时间，次数为 2 至 12 次（含首次）")
    initial = datetime.fromisoformat(start).astimezone(now.tzinfo)
    duration = datetime.fromisoformat(end).astimezone(UTC) - initial.astimezone(UTC)
    slots = [(start, end)]
    for offset in range(1, count):
        if repeat == "monthly":
            years, month = divmod(initial.month - 1 + offset, 12)
            year = initial.year + years
            if year > 9999:
                raise ValueError("重复日期超出有效年份")
            day = min(initial.day, monthrange(year, month + 1)[1])
            target = initial.replace(year=year, month=month + 1, day=day)
        else:
            target = initial + timedelta(days=offset * (7 if repeat == "weekly" else 1))
        stamp = structured_time(target.replace(tzinfo=None).isoformat(), now)
        if datetime.fromisoformat(stamp) < datetime.fromisoformat(slots[-1][1]):
            raise ValueError("相邻的重复待办不能重叠")
        finish = (target.astimezone(UTC) + duration).astimezone(now.tzinfo)
        slots.append((stamp, finish.isoformat()))
    return slots
