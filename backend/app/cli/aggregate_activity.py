"""Recompute deterministic daily J-space activity aggregates."""
from __future__ import annotations

import argparse
import os
from datetime import UTC, date, datetime, timedelta

import psycopg2

from app.activity.aggregates import aggregate_day


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--day",
        type=date.fromisoformat,
        default=datetime.now(UTC).date() - timedelta(days=1),
    )
    args = parser.parse_args()
    with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
        result = aggregate_day(connection, args.day)
    print(
        f"Aggregated {result.day}: {result.character_rows} character rows, "
        f"{result.corporation_rows} corporation rows, "
        f"{result.structure_losses} structure losses."
    )


if __name__ == "__main__":
    main()
