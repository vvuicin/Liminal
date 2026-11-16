import io
import json
from datetime import date

import pytest

DAY = date(2026, 7, 13)
INDEX = {"11": "a" * 40, "12": "b" * 40}


def payload(kill_id=11, system=31000005, stamp="2026-07-13T01:00:00Z"):
    return {
        "killmail_id": kill_id,
        "killmail_time": stamp,
        "solar_system_id": system,
        "victim": {
            "corporation_id": 299300001,
            "character_id": 219300001,
            "ship_type_id": 587,
        },
        "attackers": [],
    }


def parse(raw, index=INDEX, total=2):
    from app.importers.zkill_history import parse_daily_history

    stream = io.BytesIO(raw if isinstance(raw, bytes) else json.dumps(raw).encode())
    return parse_daily_history(
        stream, index=index, total=total, day=DAY, jspace_ids={31000005}
    )


def test_full_history_reconstructs_jspace_and_supplies_index_hash():
    result = parse({"11": payload(), "12": payload(12, 30000142)})
    assert len(result.events) == 1
    assert result.events[0].killmail_id == 11
    assert result.events[0].killmail_hash == "a" * 40
    assert result.source_total == 2
    assert len(result.index_digest) == 64


@pytest.mark.parametrize(
    "raw,index,total",
    [
        ({"11": payload()}, INDEX, 2),
        ({"11": payload(), "12": payload(12)}, INDEX, 3),
        ({"11": payload(), "12": payload(99)}, INDEX, 2),
        ({"11": payload(stamp="2026-07-14T00:00:00Z"), "12": payload(12)}, INDEX, 2),
        ({"11": {**payload(), "killmail_hash": "c" * 40}, "12": payload(12)}, INDEX, 2),
        ({"11": payload()}, {"11": ""}, 1),
        ([], {}, 0),
        (b'{"11":', {"11": "a" * 40}, 1),
        (b'{"11":{},"11":{}}', {"11": "a" * 40}, 1),
    ],
)
def test_incomplete_or_inconsistent_history_never_validates(raw, index, total):
    with pytest.raises(ValueError):
        parse(raw, index, total)


def test_empty_day_requires_matching_empty_source_documents():
    result = parse({}, {}, 0)
    assert result.events == []
    assert result.source_total == 0


def test_offset_timestamp_is_normalized_to_the_validated_utc_day():
    result = parse(
        {"11": payload(stamp="2026-07-14T00:30:00+02:00")}, {"11": "a" * 40}, 1
    )
    assert result.events[0].occurred_at.date() == DAY
