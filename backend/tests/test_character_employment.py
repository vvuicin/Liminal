from datetime import date

from app.api.routes.characters import clip_employment_history


def test_employment_uses_esi_start_dates_and_archive_boundary():
    entries = [
        {"corporation_id": 2000002, "record_id": 3, "start_date": "2026-06-01T12:00:00Z"},
        {"corporation_id": 2000001, "record_id": 2, "start_date": "2025-01-01T00:00:00Z"},
    ]
    result = clip_employment_history(entries, date(2025, 11, 19))
    assert result[0]["corporation_id"] == 2000002
    assert result[0]["valid_from"] == "2026-06-01T12:00:00Z"
    assert result[0]["valid_to"] is None
    assert result[0]["source"] == "CCP ESI corporation history"
    assert result[1]["valid_from"] == "2025-11-19T00:00:00Z"
    assert result[1]["valid_to"] == "2026-06-01T12:00:00Z"
    assert result[1]["window_limited"] is True


def test_employment_rejects_malformed_records_and_does_not_extend_before_archive():
    entries = [{"corporation_id": 3, "start_date": "bad"},
               {"corporation_id": 4, "start_date": "2024-01-01T00:00:00Z"},
               {"corporation_id": 5, "start_date": "2025-01-01T00:00:00Z"}]
    assert clip_employment_history(entries, date(2025, 11, 19)) == [
        {"corporation_id": 5, "valid_from": "2025-11-19T00:00:00Z",
         "valid_to": None, "source": "CCP ESI corporation history", "window_limited": True,
         "is_deleted": False}]
