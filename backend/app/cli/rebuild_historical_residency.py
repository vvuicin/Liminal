"""Operator entry point for the resumable historical residency foundation."""
from __future__ import annotations

import argparse
import os
from datetime import date

import psycopg2

from app.history.bootstrap import HistoricalFoundationConfig, rebuild_historical_foundation


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--lookback-days", type=int, default=365)
    parser.add_argument("--as-of", type=date.fromisoformat, default=None)
    parser.add_argument("--resume", action="store_true", help="Replay the fixed range after a failed run")
    args = parser.parse_args()
    with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
        result = rebuild_historical_foundation(
            connection, as_of=args.as_of,
            config=HistoricalFoundationConfig(lookback_days=args.lookback_days),
            resume=args.resume,
        )
    print(f"run={result.run_key} imported_days={result.imported_days} completed={result.completed}")


if __name__ == "__main__":
    main()
