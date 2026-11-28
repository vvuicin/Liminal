"""Build the retained year and atomically publish current personal residency."""
from __future__ import annotations

import argparse
import os
from datetime import UTC, date, datetime

import psycopg2

from app.history.materialize import materialize_history_as_of
from app.history.replay import (
    HISTORY_REPLAY_LOCK_ID,
    promote_candidate,
    rebuild_candidate,
    retire_obsolete_rulesets,
)
from app.history.ruleset import target_ruleset_id
from app.history.source_revisions import HISTORY_HANDOFF_LOCK_ID
from app.residency.boundary import fingerprint
from app.residency.episodes import DEFAULT_EPISODE_CONFIG


def _generation(ruleset):
    return ruleset.rsplit('-ref',1)[-1] if '-ref' in ruleset else '0'


def _carry_corporate_boundary(connection, source, target, as_of):
    """Same corporate rules/reference only; all proofs are revalidated below.

    Changing character settings must not discard already proved corporate
    establishment at the public-year boundary. Never copy labels or scores.
    """
    if _generation(source)!=_generation(target):
        return 0
    with connection.cursor() as q:
        q.execute("""INSERT INTO residency_boundary_state
          (ruleset_id,solar_system_id,config_fingerprint,evaluated_at,dependency_start,source_revision,support)
          SELECT %s,solar_system_id,config_fingerprint,evaluated_at,dependency_start,source_revision,support
          FROM residency_boundary_state WHERE ruleset_id=%s AND config_fingerprint=%s AND evaluated_at<=%s
          ON CONFLICT(ruleset_id,solar_system_id) DO UPDATE SET
            config_fingerprint=EXCLUDED.config_fingerprint,evaluated_at=EXCLUDED.evaluated_at,
            dependency_start=EXCLUDED.dependency_start,source_revision=EXCLUDED.source_revision,support=EXCLUDED.support""",
          (target,source,fingerprint(DEFAULT_EPISODE_CONFIG),as_of))
        return q.rowcount


def reprocess(connection, *, as_of=None, archive_count=365):
    as_of=as_of or datetime.now(UTC).date()
    with connection.cursor() as q:
        q.execute('SELECT pg_try_advisory_lock(%s)',(HISTORY_REPLAY_LOCK_ID,))
        if not q.fetchone()[0]:
            raise RuntimeError('history replay is already running')
    connection.commit()
    try:
        from app.cli.run_live_ingestion import refresh_pending_live_aggregates
        refresh_pending_live_aggregates(connection,commit=False)
        connection.commit()
        target=target_ruleset_id(connection)
        with connection.cursor() as q:
            q.execute('SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true')
            source=q.fetchone()[0]
            q.execute("SELECT max(day) FROM archive_import_runs WHERE status='completed'")
            if q.fetchone()[0]>as_of:
                raise ValueError('publication date must include the latest completed archive')
        connection.commit()
        if source==target:
            return {'ruleset_id':target,'already_current':True}
        # Both episode engines replay all actual dates inside each assessment.
        # Annual checkpoints avoid replaying the same year every seven days.
        result=rebuild_candidate(connection,ruleset_id=target,archive_count=archive_count,
            observation_interval_days=archive_count,verify_target=True,promote_when_ready=False)
        refresh_pending_live_aggregates(connection,commit=False)
        connection.commit()
        with connection.cursor() as q:
            q.execute("SELECT status FROM historical_replay_runs WHERE ruleset_id=%s",(target,))
            if q.fetchone()[0]!='ready':
                raise RuntimeError('candidate paused for changed source evidence; rerun after source catch-up')
            q.execute('SELECT pg_advisory_xact_lock(%s)',(HISTORY_HANDOFF_LOCK_ID,))
        carried=_carry_corporate_boundary(connection,source,target,as_of)
        materialize_history_as_of(connection,as_of=as_of,ruleset_id=target,commit=False)
        if target_ruleset_id(connection)!=target:
            raise RuntimeError('scoring reference changed before character publication')
        promote_candidate(connection,target,archive_count=archive_count)
        retire_obsolete_rulesets(connection,target_ruleset_id=target)
        return {'ruleset_id':target,'completed_checkpoints':result.completed_checkpoints,
                'as_of':str(as_of),'carried_corporate_boundaries':carried,'promoted':True}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.rollback()
        with connection.cursor() as q:
            q.execute('SELECT pg_advisory_unlock(%s)',(HISTORY_REPLAY_LOCK_ID,))
        connection.commit()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of',type=date.fromisoformat)
    args=parser.parse_args()
    with psycopg2.connect(os.environ['DATABASE_URL']) as c:
        print(reprocess(c,as_of=args.as_of),flush=True)


if __name__=='__main__':
    main()
