"""Operator entry point for the resumable historical residency foundation."""
from __future__ import annotations

import argparse
import os
from datetime import UTC, date, datetime, timedelta

import psycopg2

from app.history.bootstrap import HistoricalFoundationConfig, rebuild_historical_foundation
from app.history.missing_archive_retry import wait_for_missing_archives


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lookback-days", type=int, default=365)
    parser.add_argument("--as-of", type=date.fromisoformat, default=None)
    parser.add_argument("--resume", action="store_true", help="Resume the fixed range after a failed run")
    parser.add_argument("--retry-interval-seconds", type=int, default=3600)
    args = parser.parse_args()
    with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT requested_start_day,requested_end_day,status
                     FROM historical_residency_runs
                     WHERE run_key='historical_residency_foundation'"""
            )
            existing = cursor.fetchone()
        as_of = args.as_of or (existing[1] + timedelta(days=1) if existing else datetime.now(UTC).date())
        config = HistoricalFoundationConfig(lookback_days=args.lookback_days)
        while True:
            if existing and existing[2] == "failed":
                wait_for_missing_archives(
                    connection, start=existing[0], end=existing[1],
                    interval_seconds=args.retry_interval_seconds,
                )
            try:
                result = rebuild_historical_foundation(
                    connection, as_of=as_of, config=config,
                    resume=args.resume or bool(existing),
                )
                break
            except RuntimeError as error:
                if not str(error).startswith("EVE Ref archive unavailable for "):
                    raise
                existing = (as_of - timedelta(days=config.lookback_days),
                            as_of - timedelta(days=1), "failed")
    print(f"run={result.run_key} imported_days={result.imported_days} completed={result.completed}")


if __name__ == "__main__":
    main()
