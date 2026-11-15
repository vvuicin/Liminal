from dataclasses import dataclass


@dataclass(frozen=True)
class SetupStatus:
    phase: str
    message: str
    completed_days: int = 0
    required_days: int = 365


def load_setup_status(connection) -> SetupStatus:
    with connection.cursor() as cursor:
        cursor.execute("""SELECT status,failure_summary,lookback_days,requested_start_day,requested_end_day
            FROM historical_residency_runs WHERE run_key='historical_residency_foundation'""")
        run = cursor.fetchone()
        if run is None:
            return SetupStatus("initializing_reference", "Preparing reference data")
        status, failure, required, start_day, end_day = run
        if status == "completed":
            # Archive tracking is pruned after setup. This durable marker is
            # written only after archive selection and materialization finish.
            return SetupStatus("ready", "Database ready", required, required)
        cursor.execute("""SELECT count(*) FROM archive_import_runs
            WHERE status='completed' AND day BETWEEN %s AND %s""", (start_day, end_day))
        completed = cursor.fetchone()[0]
    if status == "failed" and failure and failure.startswith("EVE Ref archive unavailable for "):
        missing = failure.removeprefix("EVE Ref archive unavailable for ")
        return SetupStatus("waiting_for_archive", f"EVE Ref archive {missing} is missing; selecting an older available day", completed, required)
    if status == "failed":
        return SetupStatus("needs_attention", failure or "Historical import needs attention", completed, required)
    if completed >= required:
        return SetupStatus("building_history", "Building residency and eviction history", completed, required)
    return SetupStatus("downloading_archives", "Downloading historical combat archives", completed, required)
