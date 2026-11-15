"""Run bounded-storage maintenance and refresh operational metrics."""
from __future__ import annotations

import os

import psycopg2

from app.core.config import settings
from app.maintenance.retention import MaintenanceDeferred, RetentionConfig, run_retention
from app.observability.metrics import collect_operational_metrics


def main() -> None:
    config = RetentionConfig(
        raw_json_days=settings.raw_json_retention_days,
        combat_days=settings.combat_retention_days,
        daily_days=settings.daily_retention_days,
        coverage_days=settings.coverage_retention_days,
        maintenance_run_days=settings.maintenance_run_retention_days,
        future_months=settings.future_partition_months,
        tuning_mode=settings.history_tuning_mode,
    )
    with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
        try:
            result = run_retention(connection, config=config)
        except MaintenanceDeferred:
            print("Maintenance deferred while historical replay reads source data.")
            raise SystemExit(75)
        collect_operational_metrics(connection)
    print(
        f"Maintenance pruned {result.raw_json_pruned} raw payloads and dropped "
        f"{len(result.dropped_partitions)} partitions."
    )


if __name__ == "__main__":
    main()
