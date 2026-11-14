"""Materialize the current public corporation residency score snapshot."""

from __future__ import annotations

import argparse
import os
from datetime import date

import psycopg2

from app.residency.materialize import refresh_corporation_residency_scores


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat)
    args = parser.parse_args()
    with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
        result = refresh_corporation_residency_scores(connection, as_of=args.as_of)
    print(
        f"Materialized {result.written_scores} corporation residency scores "
        f"for {result.as_of} ({result.config_version})."
    )


if __name__ == "__main__":
    main()
