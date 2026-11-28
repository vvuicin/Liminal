"""Turn persisted source and operator observations into actionable release signals."""

from datetime import datetime, timedelta


def _age_exceeds(now, value, limit):
    if not value:
        return True
    observed = datetime.fromisoformat(value) if isinstance(value, str) else value
    return now - observed > limit


def release_signals(report, *, now, backup_verified_at=None, disk_free_bytes=None, http_5xx=None):
    def signal(level, detail):
        return {"level": level, "detail": detail}

    live, archive, history, jobs = (
        report[name] for name in ("live", "daily_archive", "history", "jobs")
    )
    gaps = archive["gaps"]
    invalid = [gap["day"] for gap in gaps if gap["phase"] == "failed"]
    unpublished = [gap["day"] for gap in gaps if gap["phase"] == "awaiting_source"]
    required = archive.get("required_day")
    if invalid:
        archive_signal = signal("warning", f"Archive verification failed on {', '.join(invalid)}")
    elif unpublished:
        archive_signal = signal("info", f"{', '.join(unpublished)} awaits publication")
    elif required and now.hour >= 2 and required in archive.get("missing_days", []):
        archive_signal = signal("warning", f"{required} has no complete archive verification")
    else:
        archive_signal = signal("ok", "No actionable archive verification failure")

    oldest = jobs.get("oldest_pending_correction")
    maintenance_stale = _age_exceeds(now, jobs.get("last_maintenance"), timedelta(hours=36))
    references_failed = jobs.get("failed_references") or []
    return {
        "live": signal("warning" if live["phase"] == "delayed" else "ok",
                       f"R2Z2 {live['phase']}, lag {live.get('lag_feed_entries')} feed entries"),
        "daily_archive": archive_signal,
        "history": signal("warning" if history.get("phase") in {"delayed", "failed"} else "ok",
                          f"History {history.get('phase', 'unknown')}"),
        "historical_corrections": signal(
            "warning" if oldest and _age_exceeds(now, oldest, timedelta(hours=24)) else "ok",
            f"Oldest correction requiring verification {oldest or 'none'}",
        ),
        "maintenance": signal("warning" if maintenance_stale else "ok",
                              f"Last successful maintenance {jobs.get('last_maintenance') or 'none'}"),
        "references": signal("warning" if references_failed else "ok",
                             f"Failed reference sources {', '.join(references_failed) or 'none'}"),
        "backup": signal(
            "unknown" if backup_verified_at is None else
            "warning" if _age_exceeds(now, backup_verified_at, timedelta(hours=36)) else "ok",
            f"Last restore verification {backup_verified_at or 'unobserved'}",
        ),
        "disk": signal(
            "unknown" if disk_free_bytes is None else "warning" if disk_free_bytes < 2**33 else "ok",
            f"Database volume free bytes {disk_free_bytes if disk_free_bytes is not None else 'unobserved'}",
        ),
        "http": signal("unknown" if http_5xx is None else "warning" if http_5xx >= 5 else "ok",
                       f"HTTP 5xx in five minutes {http_5xx if http_5xx is not None else 'unobserved'}"),
    }
