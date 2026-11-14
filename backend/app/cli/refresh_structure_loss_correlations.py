"""Refresh explainable Task 17 structure-loss correlations."""
from __future__ import annotations

import os

import psycopg2

from app.evictions.materialize import refresh_structure_loss_correlations


def main() -> None:
    with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
        result = refresh_structure_loss_correlations(connection)
    print(
        f"Correlated {result.processed_losses} structure losses "
        f"({result.matched_losses} resident matches; {result.config_version})."
    )


if __name__ == "__main__":
    main()
