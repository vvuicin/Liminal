import io
import json
import tarfile
from datetime import date

import pytest

from app.cli.import_everef_archive import archive_day_from_url
from app.importers.everef import ArchiveStats, iter_archive


def test_streaming_archive_filters_kspace() -> None:
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:bz2") as archive:
        for killmail_id, system_id in ((1, 31000005), (2, 30000142)):
            payload = json.dumps({"killmail_id": killmail_id, "killmail_hash": "hash", "killmail_time": "2026-01-01T00:00:00Z", "solar_system_id": system_id, "victim": {"ship_type_id": 1}, "attackers": []}).encode()
            info = tarfile.TarInfo(f"killmails/{killmail_id}.json"); info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
    data.seek(0)
    stats = ArchiveStats()
    events = list(iter_archive(data, {31000005}, stats))
    assert [event.killmail_id for event in events] == [1]
    assert events[0].payload_hash
    assert stats.rejected == 1


def test_archive_day_from_url_requires_the_daily_everef_filename() -> None:
    assert archive_day_from_url(
        "https://data.everef.net/killmails/2026/killmails-2026-11-05.tar.bz2"
    ) == date(2026, 11, 5)
    with pytest.raises(ValueError, match="killmails-YYYY-MM-DD"):
        archive_day_from_url("https://data.everef.net/killmails/not-a-daily-archive")
