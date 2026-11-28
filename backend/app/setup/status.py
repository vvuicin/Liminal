from dataclasses import dataclass

from app.history.ruleset import target_ruleset_id


@dataclass(frozen=True)
class SetupStatus:
    phase: str
    message: str
    completed_days: int = 0
    required_days: int = 365
    active_ruleset: str | None = None
    candidate_ruleset: str | None = None
    history_phase: str = "idle"
    completed_checkpoints: int = 0
    total_checkpoints: int = 0
    history_error: str | None = None


def load_setup_status(connection) -> SetupStatus:
    with connection.cursor() as cursor:
        cursor.execute("""SELECT status,failure_summary,lookback_days,requested_start_day,requested_end_day,
                            completed_checkpoints,total_checkpoints
            FROM historical_residency_runs WHERE run_key='historical_residency_foundation'""")
        run = cursor.fetchone()
        if run is None:
            cursor.execute(
                """SELECT last_error FROM reference_refresh_state
                   WHERE source_name='bundled' AND last_status='failed'"""
            )
            reference_error = cursor.fetchone()
            if reference_error:
                return SetupStatus(
                    "needs_attention", f"Local reference setup failed: {reference_error[0]}"
                )
            return SetupStatus("initializing_reference", "Preparing reference data")
        status, failure, required, start_day, end_day, checkpoints_done, checkpoints_total = run
        if status == "completed":
            # Archive tracking is pruned after setup. This durable marker is
            # written only after archive selection and materialization finish.
            cursor.execute("SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true")
            active = cursor.fetchone()[0]
            cursor.execute(
                """SELECT ruleset_id,selected_days,checkpoint_index,status,failure_summary,checkpoint_days
                   FROM historical_replay_runs WHERE ruleset_id=%s
                     AND ruleset_id<>%s
                     AND status IN ('running','failed','ready')
                   ORDER BY started_at DESC LIMIT 1""",
                (target_ruleset_id(connection), active),
            )
            candidate = cursor.fetchone()
            if candidate:
                return SetupStatus(
                    "ready", "Database ready", required, required,
                    active_ruleset=active, candidate_ruleset=candidate[0],
                    history_phase=candidate[3],
                    completed_checkpoints=max(0, candidate[2] + 1),
                    total_checkpoints=len(candidate[5]) if candidate[5] else (len(candidate[1]) + 6) // 7,
                    history_error=candidate[4],
                )
            return SetupStatus(
                "ready", "Database ready", required, required,
                active_ruleset=active,
            )
        cursor.execute("""SELECT count(*) FROM archive_import_runs
            WHERE status='completed' AND day BETWEEN %s AND %s""", (start_day, end_day))
        completed = cursor.fetchone()[0]
    if status == "failed" and failure and failure.startswith("EVE Ref archive unavailable for "):
        missing = failure.removeprefix("EVE Ref archive unavailable for ")
        return SetupStatus("waiting_for_archive", f"EVE Ref archive {missing} is missing; selecting an older available day", completed, required)
    if status == "failed":
        return SetupStatus("needs_attention", failure or "Historical import needs attention", completed, required)
    if checkpoints_total or completed >= required:
        return SetupStatus(
            "building_history", "Building residency history", completed, required,
            history_phase="running", completed_checkpoints=checkpoints_done,
            total_checkpoints=checkpoints_total,
        )
    return SetupStatus("downloading_archives", "Downloading historical combat archives", completed, required)
