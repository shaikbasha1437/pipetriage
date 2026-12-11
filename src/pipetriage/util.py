"""Small helpers shared by the engine and the reports.

Every number that reaches a report goes through these, so the JavaScript port in docs/ can
produce exactly the same text.
"""

from __future__ import annotations

import math
import re
from typing import Any

from .errors import InputError

_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_whole(value: Any) -> bool:
    return is_number(value) and float(value).is_integer()


def r4(x: float) -> float:
    return math.floor(x * 10000 + 0.5) / 10000


def fmt_num(x: Any) -> str:
    if x is None:
        return "n/a"
    if float(x).is_integer() and abs(x) < 1e15:
        return str(int(x))
    v = math.floor(x * 100 + 0.5) / 100
    return str(int(v)) if v.is_integer() else repr(v)


def fmt_count(x: Any) -> str:
    if x is None:
        return "n/a"
    if not (float(x).is_integer() and abs(x) < 1e15):
        return fmt_num(x)
    n = int(x)
    digits = str(abs(n))
    groups = []
    while len(digits) > 3:
        groups.insert(0, digits[-3:])
        digits = digits[:-3]
    groups.insert(0, digits)
    return ("-" if n < 0 else "") + ",".join(groups)


def fmt_pct(x: float, signed: bool = False) -> str:
    t = math.floor(abs(x) * 1000 + 0.5)
    sign = ""
    if t > 0 and x < 0:
        sign = "-"
    elif t > 0 and signed:
        sign = "+"
    return f"{sign}{t // 10}.{t % 10}%"


def fmt2(x: float) -> str:
    t = math.floor(x * 100 + 0.5)
    return f"{t // 100}.{t % 100:02d}"


def plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def days_from_civil(y: int, m: int, d: int) -> int:
    y -= 1 if m <= 2 else 0
    era = y // 400
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def is_date(value: Any) -> bool:
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        return False
    y, m, d = int(value[:4]), int(value[5:7]), int(value[8:10])
    if not 1 <= m <= 12 or d < 1:
        return False
    nxt = days_from_civil(y + (1 if m == 12 else 0), 1 if m == 12 else m + 1, 1)
    return d <= nxt - days_from_civil(y, m, 1)


def check_date(value: Any, what: str) -> str:
    if not is_date(value):
        raise InputError(f"{what} must be a date like 2026-12-07")
    return value


def day_number(value: str) -> int:
    return days_from_civil(int(value[:4]), int(value[5:7]), int(value[8:10]))


def days_inclusive(start: str, end: str) -> int:
    return day_number(end) - day_number(start) + 1


def date_range(start: str, end: str) -> str:
    return start if start == end else f"{start}..{end}"
