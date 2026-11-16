"""Dated, observed alliance membership; never consult current ESI identity."""
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable
from datetime import date

AllianceObservation = tuple[int, date, int | None]


class ObservedAlliances:
    def __init__(self, observations: Iterable[AllianceObservation], *, max_age_days: int):
        grouped = defaultdict(lambda: defaultdict(set))
        for corporation_id, day, alliance_id in observations:
            grouped[corporation_id][day].add(alliance_id)
        self.rows = {cid: sorted((day, next(iter(values)) if len(values) == 1 else None)
                                for day, values in days.items()) for cid, days in grouped.items()}
        self.days = {cid: [day for day, _ in rows] for cid, rows in self.rows.items()}
        self.max_age_days = max_age_days
        self.cache: dict[tuple[int, date], int | None] = {}

    def at(self, corporation_id: int, day: date) -> int | None:
        key = (corporation_id, day)
        if key in self.cache:
            return self.cache[key]
        index = bisect_right(self.days.get(corporation_id, []), day) - 1
        if index < 0:
            value = None
        else:
            observed, alliance_id = self.rows[corporation_id][index]
            value = alliance_id if (day - observed).days < self.max_age_days else None
        self.cache[key] = value
        return value
