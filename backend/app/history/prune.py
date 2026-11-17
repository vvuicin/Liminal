"""Keep derived history inside the newest available EVE Ref archive window."""

from __future__ import annotations

from datetime import date

from psycopg2.extensions import connection as Connection


def prune_history_window(
    connection: Connection, cutoff: date, ruleset_id: str, *, commit: bool = True
) -> None:
    """Expire ended conclusions and clip continuing occupancy to the visible year.

    Call only after the newest archive has been reconciled into this ruleset.
    Source evidence is retained separately until maintenance runs.
    """
    with connection.cursor() as cursor:
        # Retired tables can still contain the frozen previous projection.
        # Expire those rows safely without computing new assessments.
        cursor.execute(
            """DELETE FROM eviction_assessments AS assessment
               USING eviction_events AS event
               WHERE assessment.event_id=event.event_id
                 AND assessment.ruleset_id=%s AND event.ruleset_id=%s
                 AND event.last_loss_at < %s""",
            (ruleset_id, ruleset_id, cutoff),
        )
        cursor.execute(
            """DELETE FROM eviction_event_structure_losses AS link
               USING eviction_events AS event
               WHERE link.event_id=event.event_id
                 AND link.ruleset_id=%s AND event.ruleset_id=%s
                 AND event.last_loss_at < %s""",
            (ruleset_id, ruleset_id, cutoff),
        )
        cursor.execute(
            "DELETE FROM eviction_events WHERE ruleset_id=%s AND last_loss_at < %s",
            (ruleset_id, cutoff),
        )
        cursor.execute(
            """DELETE FROM structure_loss_correlations AS correlation
               USING structure_loss_events AS loss
               WHERE correlation.killmail_id=loss.killmail_id
                 AND correlation.ruleset_id=%s AND loss.occurred_at < %s""",
            (ruleset_id, cutoff),
        )
        cursor.execute(
            "DELETE FROM residency_observations WHERE ruleset_id=%s AND observed_at < %s",
            (ruleset_id, cutoff),
        )
        cursor.execute(
            "DELETE FROM residency_history WHERE ruleset_id=%s AND valid_to < %s",
            (ruleset_id, cutoff),
        )
        cursor.execute(
            """UPDATE residency_history
               SET valid_from=%s,
                   first_observed_at=GREATEST(first_observed_at,%s::timestamptz),
                   summary_evidence=summary_evidence || '{"window_limited":true}'::jsonb
               WHERE ruleset_id=%s AND valid_from < %s""",
            (cutoff, cutoff, ruleset_id, cutoff),
        )
    if commit:
        connection.commit()
