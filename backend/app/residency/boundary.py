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


def _table(entity_type):
    return {"corporation":"residency_boundary_state", "character":"character_residency_boundary"}[entity_type]


def load_boundary(connection, *, ruleset_id, config, as_of, first, system_id=None, entity_type="corporation"):
    seeds, provenance, invalidated = {}, {}, set()
    with connection.cursor() as q:
        q.execute(f"""SELECT state.solar_system_id,state.support
          FROM {_table(entity_type)} state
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
                for point in points:
                    d, kind, start, end, watermark = point[:5]
                    origin = point[5] if len(point) > 5 else None
                    day = date.fromisoformat(d)
                    if changed(date.fromisoformat(start),date.fromisoformat(end),watermark):
                        invalidated.add(sid)
                        continue
                    ds[day] = kind
                    provenance[sid,int(cid),day] = (start,end,watermark,origin)
                if not ds or max(ds) < first:
                    continue
                before = {kind: max(d for d in ds if d < first and ds[d] == kind)
                          for kind in set(ds.values()) if any(d < first and ds[d] == kind for d in ds)}
                accepted[int(cid)] = {d: kind for d, kind in ds.items()
                    if d >= first or d == before.get(kind) and (first-d).days <= config.departure_days}
            seeds[sid] = accepted
    return seeds, provenance, invalidated


def save_boundary(connection, *, ruleset_id, config, as_of, first,
                  assessments, dependency_start, entity_type="corporation"):
    records = []
    with connection.cursor() as q:
        # Future live sequences cannot influence a historical certificate.
        # Use only revisions in the dated facts on which each proof depends.
        q.execute("SELECT day,max(revision) FROM source_fact_revisions WHERE day<=%s GROUP BY day ORDER BY day",
                  (as_of,))
        revisions = q.fetchall()
        revision_days = [day for day, _ in revisions]

        @cache
        def watermark(start, end):
            first_index = bisect_left(revision_days, start)
            last_index = bisect_right(revision_days, end)
            return max((revision for _, revision in revisions[first_index:last_index]), default=0)

        for sid, results in assessments.items():
            support = {}
            for cid, result in results.items():
                points = result.potential_support | result.accepted_support
                if not points or max(points) < first:
                    continue
                before = {kind: max(d for d in points if d < first and points[d] == kind)
                          for kind in set(points.values()) if any(d < first and points[d] == kind for d in points)}
                saved = []
                for day, kind in sorted(points.items()):
                    if day < first and not (day == before.get(kind) and (first-day).days <= config.departure_days):
                        continue
                    proof = result.boundary_provenance.get(day)
                    if proof is None:
                        # Later ordinary live days cannot rewrite a finalized
                        # old proof. Include the entire bounded conflict/side
                        # context following this support, when already known.
                        start = dependency_start[sid]
                        end = min(as_of, day + timedelta(days=context_days(config)))
                    else:
                        start, end = map(date.fromisoformat, proof[:2])
                    origin = next((e.established_at for e in result.episodes
                                   if e.qualification == "established" and day <= e.last_supported
                                   and (e.established_at is None or e.established_at <= day)), None)
                    saved.append((str(day), kind, str(start), str(end), watermark(start, end),
                                  str(origin) if origin is not None and kind != "potential_activity" else None))
                support[str(cid)] = saved
            if support:
                records.append((ruleset_id, sid, fingerprint(config), as_of,
                                dependency_start[sid], watermark(dependency_start[sid], as_of),
                                json.dumps(support)))
        q.execute(f"DELETE FROM {_table(entity_type)} WHERE ruleset_id=%s", (ruleset_id,))
        if records:
            execute_values(q, f"""INSERT INTO {_table(entity_type)}
              (ruleset_id,solar_system_id,config_fingerprint,evaluated_at,
               dependency_start,source_revision,support) VALUES %s""", records)


def context_days(config):
    """Cold recovery uses available normalized facts, not a longer public year."""
    return max(config.structure_support_days, config.activity_window_days,
               config.visitor_window_days, config.operation_max_days + config.operation_lookback_days)
