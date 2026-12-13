import math
from decimal import Decimal

DAY_SECONDS = 86400


def parse_availability(value: str) -> tuple[tuple[int, int], ...]:
    windows = []
    try:
        for part in value.split(","):
            start, end = part.strip().split("-")

            def seconds(text: str) -> int:
                hour, minute = map(int, text.strip().split(":"))
                if not (0 <= hour <= 24 and 0 <= minute < 60) or (hour == 24 and minute != 0):
                    raise ValueError
                return (hour * 60 + minute) * 60

            a, b = seconds(start), seconds(end)
            if a in (b, DAY_SECONDS):
                raise ValueError
            windows.extend([(a, b)] if a < b else [(a, DAY_SECONDS), (0, b)])
        merged: list[tuple[int, int]] = []
        for a, b in sorted(windows):
            if a == b:
                continue
            if merged and a <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
            else:
                merged.append((a, b))
        if not merged:
            raise ValueError
        return tuple(merged)
    except (ValueError, TypeError) as error:
        raise ValueError(
            "Use daily windows such as 09:00-23:00 or 08:00-09:00,18:00-23:00"
        ) from error


def calculate_schedule_efficiency(
    duration: Decimal, availability: str, delay_minutes: int
) -> Decimal:
    windows = parse_availability(availability)
    work = max(1, math.ceil(duration))
    cycle = work + delay_minutes * 60

    def next_start(stamp: int) -> int:
        day, phase = divmod(stamp, DAY_SECONDS)
        for a, b in windows:
            if phase < b:
                return day * DAY_SECONDS + max(a, phase)
        return (day + 1) * DAY_SECONDS + windows[0][0]

    stamp = next_start(0)
    start = stamp
    busy = 0
    seen: dict[int, tuple[int, int]] = {}
    for _ in range(512):
        phase = stamp % DAY_SECONDS
        if phase in seen:
            previous_time, previous_busy = seen[phase]
            return min(Decimal(1), Decimal(busy - previous_busy) / Decimal(stamp - previous_time))
        seen[phase] = (stamp, busy)
        end = next(b for a, b in windows if a <= phase < b)
        jobs = max(1, (end - 1 - phase) // cycle + 1)
        busy += jobs * work
        stamp = next_start(stamp + jobs * cycle)
    return min(Decimal(1), Decimal(busy) / Decimal(stamp - start))
