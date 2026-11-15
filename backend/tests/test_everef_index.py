import io
import json
from datetime import date
from urllib.error import HTTPError

from app.history.everef_index import available_archive_days


def test_selects_newest_available_archives_across_years() -> None:
    indexes = {
        2026: ["2026-01-01", "2026-01-02"],
        2025: ["2025-12-30", "2025-12-31"],
    }
    requested = []

    def transport(request, timeout):
        assert timeout == 30
        if request.get_method() == "HEAD":
            raise HTTPError(request.full_url, 404, "Not Found", {}, None)
        year = int(request.full_url.split("/")[-2])
        requested.append(year)
        payload = {"files": [{"name": f"killmails-{day}.tar.bz2"} for day in indexes[year]]}
        return io.BytesIO(json.dumps(payload).encode())

    selected = available_archive_days(
        date(2026, 1, 2), 3, excluded={date(2026, 1, 1)}, transport=transport
    )

    assert selected == (
        date(2025, 12, 30), date(2025, 12, 31), date(2026, 1, 2),
    )
    assert requested == [2026, 2025]


def test_unlisted_new_archive_is_included_after_direct_probe() -> None:
    def transport(request, timeout):
        if request.get_method() == "HEAD":
            if "2026-01-03" in request.full_url:
                return io.BytesIO()
            raise HTTPError(request.full_url, 404, "Not Found", {}, None)
        year = int(request.full_url.split("/")[-2])
        days = ["2026-01-01", "2026-01-02"] if year == 2026 else ["2025-12-31"]
        return io.BytesIO(json.dumps({"files": [
            {"name": f"killmails-{day}.tar.bz2"} for day in days
        ]}).encode())

    assert available_archive_days(date(2026, 1, 3), 3, transport=transport) == (
        date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3),
    )
