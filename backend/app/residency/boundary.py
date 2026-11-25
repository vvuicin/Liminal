"""Bounded dated support certificates, never inherited across rule changes.

Certificates describe accepted algorithm state, not observed combat. A revision
on a dependency day invalidates affected proofs across corporations/systems,
because residential sides share evidence rather than only a single owner's rows.
When original facts have expired, invalidation deliberately withdraws support;
operators must reimport archives to reconstruct unavailable proof.
"""
from __future__ import annotations

import hashlib
import json
from bisect import bisect_left, bisect_right
from dataclasses import asdict
from datetime import date, timedelta
from functools import cache

from psycopg2.extras import execute_values


def fingerprint(config):
    return hashlib.sha256(json.dumps(asdict(config), sort_keys=True).encode()).hexdigest()


def load_boundary(connection, *, ruleset_id, config, as_of, first, system_id=None):
    seeds, provenance, invalidated = {}, {}, set()
    with connection.cursor() as q:
        q.execute("""SELECT state.solar_system_id,state.support
          FROM residency_boundary_state state
          WHERE state.ruleset_id=%s AND state.config_fingerprint=%s
            AND state.evaluated_at<=%s
            AND (%s::integer IS NULL OR state.solar_system_id=%s)""",
          (ruleset_id, fingerprint(config), as_of, system_id, system_id))
        states = q.fetchall()
        q.execute("SELECT day,max(revision) FROM source_fact_revisions WHERE day<=%s GROUP BY day ORDER BY day", (as_of,))
        revisions = q.fetchall()
        revision_days = [r[0] for r in revisions]
        @cache
        def changed(start, end, watermark):
            return any(r > watermark for _,r in revisions[
                bisect_left(revision_days,start):bisect_right(revision_days,end)])
        for sid, support in states:
            accepted = {}
            for cid, points in support.items():
                ds = {}
                for d, kind, start, end, watermark in points:
                    day = date.fromisoformat(d)
                    if changed(date.fromisoformat(start),date.fromisoformat(end),watermark):
                        invalidated.add(sid)
                        continue
                    ds[day] = kind
                    provenance[sid,int(cid),day] = (start,end,watermark)
                if not ds or max(ds) < first:
                    continue
                before = max((d for d in ds if d < first), default=first)
                accepted[int(cid)] = {d: kind for d, kind in ds.items()
                    if d >= first or d == before and (first-d).days <= config.departure_days}
            seeds[sid] = accepted
    return seeds, provenance, invalidated


def save_boundary(connection, *, ruleset_id, config, as_of, first,
                  assessments, dependency_start):
    records = []
    with connection.cursor() as q:
        # Sequence revisions are monotonic; dropping an expired source row must
        # not look like a correction. Only later revisions invalidate proof.
        q.execute("SELECT COALESCE(max(revision),0) FROM source_fact_revisions")
        revision = q.fetchone()[0]
        for sid, results in assessments.items():
            support = {}
            for cid, result in results.items():
                points = result.accepted_support
                if not points or max(points) < first:
                    continue
                before = max((d for d in points if d < first), default=first)
                saved = []
                for day, kind in sorted(points.items()):
                    if day < first and not (day == before and (first-day).days <= config.departure_days):
                        continue
                    proof = result.boundary_provenance.get(day)
                    if proof is None:
                        # Later ordinary live days cannot rewrite a finalized
                        # old proof. Include the entire bounded conflict/side
                        # context following this support, when already known.
                        proof = (str(dependency_start[sid]),
                                 str(min(as_of,day+timedelta(days=context_days(config)))), revision)
                    saved.append((str(day), kind, *proof))
                support[str(cid)] = saved
            if support:
                records.append((ruleset_id, sid, fingerprint(config), as_of,
                                dependency_start[sid], revision, json.dumps(support)))
        q.execute("DELETE FROM residency_boundary_state WHERE ruleset_id=%s", (ruleset_id,))
        if records:
            execute_values(q, """INSERT INTO residency_boundary_state
              (ruleset_id,solar_system_id,config_fingerprint,evaluated_at,
               dependency_start,source_revision,support) VALUES %s""", records)


def context_days(config):
    """Cold recovery uses available normalized facts, not a longer public year."""
    return max(config.structure_support_days, config.activity_window_days,
               config.visitor_window_days, config.operation_max_days + config.operation_lookback_days)
