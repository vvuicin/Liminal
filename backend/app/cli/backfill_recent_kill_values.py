"""Enrich recent killmails with zKillboard display values."""

import argparse
import logging
import os

import psycopg2

from app.importers.zkill_values import backfill_recent_values


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-systems", type=int, default=30)
    parser.add_argument("--system-id", type=int)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
        result = backfill_recent_values(
            connection, max_systems=args.max_systems, system_id=args.system_id,
        )
    logging.info("Recent kill values: %s systems checked, %s values added, %s errors",
                 result.systems_checked, result.values_added, result.errors)
    if result.errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
