"""Zero-dependency 5-field cron parser, schedule calculator, and quiet-hours evaluator."""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

_CRON_MACROS: dict[str, str] = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
    "@weekdays": "0 9 * * 1-5",
    "@weekends": "0 9 * * 0,6",
}

_MONTH_NAMES: dict[str, int] = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}

_DOW_NAMES: dict[str, int] = {
    "sun": 0,
    "mon": 1,
    "tue": 2,
    "wed": 3,
    "thu": 4,
    "fri": 5,
    "sat": 6,
}

_HHMM_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*$")


@dataclass(frozen=True)
class CronSchedule:
    """Compiled 5-field Vixie cron matcher (minute, hour, dom, month, dow)."""

    expression: str
    minutes: frozenset[int]
    hours: frozenset[int]
    doms: frozenset[int]
    months: frozenset[int]
    dows: frozenset[int]
    dom_wildcard: bool
    dow_wildcard: bool

    def matches(self, dt: datetime) -> bool:
        if (
            dt.minute not in self.minutes
            or dt.hour not in self.hours
            or dt.month not in self.months
        ):
            return False
        # Convert Python weekday (Mon=0..Sun=6) to Vixie cron weekday (Sun=0..Sat=6).
        cron_dow = (dt.weekday() + 1) % 7
        dom_match = dt.day in self.doms
        dow_match = cron_dow in self.dows
        if not self.dom_wildcard and not self.dow_wildcard:
            return dom_match or dow_match
        return dom_match and dow_match

    def next_after(self, after: datetime) -> datetime:
        """Return next strict future minute >= after+1m matching this cron schedule."""
        cur = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
        limit_year = cur.year + 4

        while cur.year <= limit_year:
            if cur.month not in self.months:
                next_month = cur.month + 1
                next_year = cur.year + (1 if next_month > 12 else 0)
                if next_month > 12:
                    next_month = 1
                cur = cur.replace(year=next_year, month=next_month, day=1, hour=0, minute=0)
                continue

            days_in_month = calendar.monthrange(cur.year, cur.month)[1]
            if cur.day > days_in_month:
                next_month = cur.month + 1
                next_year = cur.year + (1 if next_month > 12 else 0)
                if next_month > 12:
                    next_month = 1
                cur = cur.replace(year=next_year, month=next_month, day=1, hour=0, minute=0)
                continue

            cron_dow = (cur.weekday() + 1) % 7
            dom_match = cur.day in self.doms
            dow_match = cron_dow in self.dows
            day_ok = (
                (dom_match or dow_match)
                if (not self.dom_wildcard and not self.dow_wildcard)
                else (dom_match and dow_match)
            )
            if not day_ok:
                cur = (cur + timedelta(days=1)).replace(hour=0, minute=0)
                continue

            if cur.hour not in self.hours:
                cur = (cur + timedelta(hours=1)).replace(minute=0)
                continue

            if cur.minute not in self.minutes:
                cur = cur + timedelta(minutes=1)
                continue

            return cur

        raise ValueError(
            f"Cron expression '{self.expression}' produced no fire time within 4 years."
        )


def _parse_atom(
    token: str,
    *,
    min_val: int,
    max_val: int,
    names: dict[str, int] | None = None,
    allow_seven_as_zero: bool = False,
) -> int:
    clean = token.strip().lower()
    if names and clean in names:
        return names[clean]
    val = int(clean)
    if allow_seven_as_zero and val == 7:
        return 0
    if val < min_val or val > max_val:
        raise ValueError(f"Cron value '{token}' out of range [{min_val}..{max_val}].")
    return val


def _parse_field(
    field_text: str,
    *,
    min_val: int,
    max_val: int,
    names: dict[str, int] | None = None,
    allow_seven_as_zero: bool = False,
) -> tuple[frozenset[int], bool]:
    raw = field_text.strip()
    if not raw:
        raise ValueError("Cron field cannot be empty.")
    is_wildcard = raw == "*"
    out: set[int] = set()

    for part in raw.split(","):
        chunk = part.strip()
        if not chunk:
            raise ValueError(f"Invalid empty list element in cron field '{field_text}'.")
        step = 1
        if "/" in chunk:
            pieces = chunk.split("/")
            if len(pieces) != 2:
                raise ValueError(f"Invalid step syntax '{chunk}'.")
            base, step_str = pieces[0].strip(), pieces[1].strip()
            step = int(step_str)
            if step <= 0:
                raise ValueError(f"Cron step must be > 0 in '{chunk}'.")
        else:
            base = chunk

        if base == "*":
            out.update(range(min_val, max_val + 1, step))
        elif "-" in base:
            bounds = base.split("-")
            if len(bounds) != 2:
                raise ValueError(f"Invalid range syntax '{chunk}'.")
            start = _parse_atom(
                bounds[0],
                min_val=min_val,
                max_val=max_val,
                names=names,
                allow_seven_as_zero=allow_seven_as_zero,
            )
            end = _parse_atom(
                bounds[1],
                min_val=min_val,
                max_val=max_val,
                names=names,
                allow_seven_as_zero=allow_seven_as_zero,
            )
            if start > end:
                raise ValueError(f"Invalid descending range '{chunk}'.")
            out.update(range(start, end + 1, step))
        else:
            single = _parse_atom(
                base,
                min_val=min_val,
                max_val=max_val,
                names=names,
                allow_seven_as_zero=allow_seven_as_zero,
            )
            if "/" in chunk:
                out.update(range(single, max_val + 1, step))
            else:
                out.add(single)

    if not out:
        raise ValueError(f"Cron field '{field_text}' matched no values.")
    return frozenset(out), is_wildcard


def parse_cron_expression(expr: str) -> CronSchedule:
    """Parse a 5-field cron string or macro (`@hourly`, `@daily`, `@weekdays`, etc.)."""
    cleaned = expr.strip()
    if cleaned.lower() in _CRON_MACROS:
        cleaned = _CRON_MACROS[cleaned.lower()]
    parts = cleaned.split()
    if len(parts) != 5:
        raise ValueError(
            f"Expected 5-field cron expression ('min hour dom mon dow'), got '{expr}'."
        )

    minutes, _ = _parse_field(parts[0], min_val=0, max_val=59)
    hours, _ = _parse_field(parts[1], min_val=0, max_val=23)
    doms, dom_wild = _parse_field(parts[2], min_val=1, max_val=31)
    months, _ = _parse_field(parts[3], min_val=1, max_val=12, names=_MONTH_NAMES)
    dows, dow_wild = _parse_field(
        parts[4],
        min_val=0,
        max_val=6,
        names=_DOW_NAMES,
        allow_seven_as_zero=True,
    )
    return CronSchedule(
        expression=expr.strip(),
        minutes=minutes,
        hours=hours,
        doms=doms,
        months=months,
        dows=dows,
        dom_wildcard=dom_wild,
        dow_wildcard=dow_wild,
    )


def validate_cron_expression(expr: str) -> str:
    """Validate and return stripped cron expression, raising ValueError on invalid syntax."""
    parse_cron_expression(expr)
    return expr.strip()


def next_cron_fire(expr: str, after: datetime) -> datetime:
    """Compute next fire timestamp strictly after `after`."""
    return parse_cron_expression(expr).next_after(after)


def _parse_hhmm(raw: str) -> int:
    m = _HHMM_RE.match(raw)
    if not m:
        raise ValueError(f"Expected HH:MM quiet hours format, got '{raw}'.")
    hour, minute = int(m.group(1)), int(m.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"Invalid quiet hours time '{raw}'.")
    return hour * 60 + minute


def is_within_quiet_hours(now_local: datetime, start_hhmm: str, end_hhmm: str) -> bool:
    """Return True if `now_local` falls inside [start_hhmm, end_hhmm), supporting overnight wrap."""
    start_m = _parse_hhmm(start_hhmm)
    end_m = _parse_hhmm(end_hhmm)
    if start_m == end_m:
        return False
    cur_m = now_local.hour * 60 + now_local.minute
    if start_m < end_m:
        return start_m <= cur_m < end_m
    return cur_m >= start_m or cur_m < end_m


__all__ = [
    "CronSchedule",
    "is_within_quiet_hours",
    "next_cron_fire",
    "parse_cron_expression",
    "validate_cron_expression",
]
