"""Operator entry point for the resumable historical residency foundation."""
from __future__ import annotations

import argparse
import os
from datetime import UTC, date, datetime, timedelta

import psycopg2

from app.history.bootstrap import HistoricalFoundationConfig, rebuild_historical_foundation


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lookback-days", type=int, default=365)
    parser.add_argument("--as-of", type=date.fromisoformat, default=None)
    parser.add_argument("--resume", action="store_true", help="Resume the saved range after a failed run")
    parser.add_argument("--max-calendar-span-days", type=int, default=730)
    args = parser.parse_args()
    with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT requested_start_day,requested_end_day,status
                     FROM historical_residency_runs
                     WHERE run_key='historical_residency_foundation'"""
            )
            existing = cursor.fetchone()
        if existing and existing[2] == "completed":
            print("historical residency foundation already complete")
            return
        as_of = args.as_of or (existing[1] + timedelta(days=1) if existing else datetime.now(UTC).date())
        config = HistoricalFoundationConfig(
            lookback_days=args.lookback_days,
            max_calendar_span_days=args.max_calendar_span_days,
        )
        result = rebuild_historical_foundation(
            connection, as_of=as_of, config=config,
            resume=args.resume or bool(existing),
        )
    print(f"run={result.run_key} imported_days={result.imported_days} completed={result.completed}")


if __name__ == "__main__":
    main()
