from dataclasses import dataclass


@dataclass(frozen=True)
class SetupStatus:
    phase: str
    message: str
    completed_days: int = 0
    required_days: int = 365


def load_setup_status(connection) -> SetupStatus:
    with connection.cursor() as cursor:
        cursor.execute("""SELECT status,failure_summary,lookback_days
            FROM historical_residency_runs ORDER BY started_at DESC LIMIT 1""")
        run = cursor.fetchone()
        if run is None:
            return SetupStatus("initializing_reference", "Preparing reference data")
        status, failure, required = run
        cursor.execute("SELECT count(*) FROM archive_import_runs WHERE status='completed'")
        completed = cursor.fetchone()[0]
    if status == "completed":
        return SetupStatus("ready", "Database ready", completed, required)
    if status == "failed":
        return SetupStatus("needs_attention", failure or "Historical import needs attention", completed, required)
    return SetupStatus("downloading_archives", "Downloading historical combat archives", completed, required)
