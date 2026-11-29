"""Load public facts and project chronological conclusions into a ruleset."""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from uuid import NAMESPACE_URL, uuid5

from psycopg2.extras import execute_values

from app.history.ruleset_pointer import resolve_ruleset_id
from app.residency.episodes import (
    DEFAULT_EPISODE_CONFIG,
    Combat,
    EpisodeConfig,
    HomeLoss,
    evaluate_system,
)
from app.residency.scoring import CorporationDailyActivity, SystemEligibility



def lock_projection(connection, ruleset_id: str, *, lock_source: bool = True) -> None:
    """Serialize snapshot replacements, including manual/worker catch-up races."""
    with connection.cursor() as cursor:
        # Same order as aggregation/ingestion. Certificates must not record a
        # revision written after their input snapshot was read.
        from app.history.source_revisions import HISTORY_HANDOFF_LOCK_ID
        if lock_source:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", (HISTORY_HANDOFF_LOCK_ID,))
        cursor.execute("SELECT pg_advisory_xact_lock(673913109,hashtext(%s))",(ruleset_id,))

def load_assessments(connection, *, as_of: date, system_id: int | None = None,
                     config: EpisodeConfig = DEFAULT_EPISODE_CONFIG,
                     ruleset_id: str | None = None):
    """SELECT-only evaluator, also usable inside a read-only transaction."""
    first = as_of - timedelta(days=config.history_days - 1)
    from app.residency.boundary import context_days, load_boundary
    ruleset_id = resolve_ruleset_id(connection, ruleset_id)
    end = datetime.combine(as_of + timedelta(days=1), time.min, UTC)
    start = datetime.combine(first, time.min, UTC)
    with connection.cursor() as q:
        q.execute("""SELECT day FROM archive_import_runs WHERE status='completed'
          AND day <= %s ORDER BY day DESC LIMIT %s""", (as_of, config.history_days))
        selected = [r[0] for r in q.fetchall()]
        if selected:
            first = min(first, min(selected))
        public_first = first
        first -= timedelta(days=context_days(config))
        start = datetime.combine(first, time.min, UTC)
        seeds, provenance, invalidated = load_boundary(connection,
            ruleset_id=ruleset_id, config=config, as_of=as_of,
            first=public_first, system_id=system_id)
        q.execute("""SELECT solar_system_id,residency_inference_allowed,
          can_anchor_structures,has_npc_stations FROM wormhole_systems
          WHERE (%s::integer IS NULL OR solar_system_id=%s)""", (system_id, system_id))
        eligibility = {r[0]: SystemEligibility(*r) for r in q.fetchall()}
        q.execute("""SELECT day FROM archive_import_runs WHERE status='completed'
          AND day BETWEEN %s AND %s""", (first, as_of))
        covered = [r[0] for r in q.fetchall()]
        # Prior successful replays retain their exact reconciled date selection
        # after old archive bookkeeping is pruned. This supplies coverage only,
        # never source events or residency from another ruleset.
        q.execute("""SELECT DISTINCT day FROM historical_replay_runs,
          unnest(selected_days) day WHERE status='promoted' AND day BETWEEN %s AND %s""",
          (first, as_of))
        covered = sorted(set(covered) | {r[0] for r in q.fetchall()})
        q.execute("""SELECT corporation_id,solar_system_id,day,kills,losses,
          utility_losses,pod_losses,ratting_losses,structure_losses,encounters,active_pilot_ids
          FROM corp_system_daily WHERE day BETWEEN %s AND %s
          AND (%s::integer IS NULL OR solar_system_id=%s) ORDER BY solar_system_id,day""",
                  (first, as_of, system_id, system_id))
        activities = defaultdict(list)
        for r in q:
            activities[r[1]].append(CorporationDailyActivity(*r[:-1], tuple(r[-1])))
        # Daily rollups intentionally collapse affiliations. Retain explicit
        # no-alliance and contradictory same-day observations for side checks.
        q.execute("""SELECT DISTINCT k.solar_system_id,
          COALESCE(p.event_corporation_id,p.corporation_id),
          (k.occurred_at AT TIME ZONE 'UTC')::date,
          COALESCE(p.event_alliance_id,p.alliance_id)
          FROM killmails k JOIN killmail_participants p USING(killmail_id,occurred_at)
          WHERE k.occurred_at >= %s AND k.occurred_at < %s
            AND p.character_id IS NOT NULL
            AND COALESCE(p.event_corporation_id,p.corporation_id) >= 2000000
            AND (%s::integer IS NULL OR k.solar_system_id=%s)""", (start,end,system_id,system_id))
        affiliations = defaultdict(list)
        for sid, cid, day, alliance in q:
            affiliations[sid].append((cid,day,alliance))
        q.execute("""SELECT solar_system_id,killmail_id,(occurred_at AT TIME ZONE 'UTC')::date,
          owner_corporation_id,structure_tier,attacker_summary,owner_alliance_id
          FROM structure_loss_events WHERE occurred_at >= %s AND occurred_at < %s
          AND (%s::integer IS NULL OR solar_system_id=%s) ORDER BY occurred_at,killmail_id""",
                  (start, end, system_id, system_id))
        losses = defaultdict(list)
        for sid, kid, day, owner, tier, attackers, alliance in q:
            losses[sid].append(HomeLoss(kid, day, owner, tier,
                tuple(attackers.get("corporation_ids", [])),
                tuple(attackers.get("alliance_ids", [])), alliance))
        q.execute("""SELECT k.solar_system_id,k.killmail_id,
          (k.occurred_at AT TIME ZONE 'UTC')::date,
          COALESCE(v.event_corporation_id,v.corporation_id),
          array_agg(DISTINCT COALESCE(a.event_corporation_id,a.corporation_id))
            FILTER(WHERE COALESCE(a.event_corporation_id,a.corporation_id) IS NOT NULL),
          COALESCE(v.event_alliance_id,v.alliance_id),
          array_agg(DISTINCT COALESCE(a.event_alliance_id,a.alliance_id))
            FILTER(WHERE COALESCE(a.event_alliance_id,a.alliance_id) IS NOT NULL),
          bool_or(t.structure_tier IS NOT NULL)
          FROM killmails k JOIN killmail_participants v USING(killmail_id,occurred_at)
          JOIN killmail_participants a USING(killmail_id,occurred_at)
          LEFT JOIN eve_type_classifications t ON t.type_id=v.ship_type_id
          WHERE k.occurred_at >= %s AND k.occurred_at < %s AND v.role='victim'
            AND a.role IN ('attacker','final_blow')
            AND (%s::integer IS NULL OR k.solar_system_id=%s)
          GROUP BY k.solar_system_id,k.killmail_id,k.occurred_at,
            COALESCE(v.event_corporation_id,v.corporation_id),
            COALESCE(v.event_alliance_id,v.alliance_id)""", (start, end, system_id, system_id))
        combats = defaultdict(list)
        for sid, kid, day, victim, attackers, alliance, alliances, structure in q:
            combats[sid].append(Combat(kid, day, victim, tuple(attackers or ()),
                                       alliance, tuple(alliances or ()), structure))
    assessments = {sid: evaluate_system(activities=activities[sid], losses=losses[sid],
                combats=combats[sid], covered_dates=covered, eligibility=eligibility[sid],
                as_of=as_of, config=config, history_start=first, affiliations=affiliations[sid],
                established_support=seeds.get(sid), establishment_origins={cid: {
                    d: date.fromisoformat(provenance[sid,cid,d][3]) if provenance[sid,cid,d][3] else None
                    for d in points if (sid,cid,d) in provenance}
                    for cid,points in seeds.get(sid, {}).items()})
            for sid in sorted(set(activities) | set(losses) | set(seeds)) if sid in eligibility}
    dependency_starts = {sid: first for sid in assessments}
    for (sid, cid, day), proof in provenance.items():
        dependency_starts[sid] = min(dependency_starts.get(sid,first),date.fromisoformat(proof[0]))
    for sid, results in assessments.items():
        public_losses = {h.killmail_id for h in losses[sid] if h.day >= public_first}
        by_corp = defaultdict(list)
        for row in activities[sid]:
            if row.day >= public_first:
                by_corp[row.corporation_id].append(row)
        for cid, result in results.items():
            result.boundary_provenance = {d: provenance[sid,cid,d]
                for d in seeds.get(sid, {}).get(cid, {}) if (sid,cid,d) in provenance}
            result.episodes = [e for e in result.episodes if e.last_supported >= public_first
                               or e.status in {"resident", "potential_resident"}]
            for episode in result.episodes:
                if episode.first_supported < public_first:
                    episode.first_supported = public_first
                    episode.window_limited = True
            if result.last_supported and result.last_supported < public_first and not result.episodes:
                result.status = "unclassified"
                result.last_supported = None
                result.evidence["last_supporting_evidence"] = None
            visible = by_corp[cid]
            active = {r.day for r in visible if r.active_pilot_ids and r.kills+r.losses > 0}
            ordered_active = sorted(active)
            result.last_activity = max(active, default=None)
            for name in ("opposition_excluded_activity_days","operation_excluded_activity_days","potential_operation_excluded_activity_days"):
                result.evidence[name] = [d for d in result.evidence.get(name,()) if d >= str(public_first)]
            for name in ("excluded_home_losses","excluded_home_associations","excluded_home_context"):
                result.evidence[name] = {kid:v for kid,v in result.evidence.get(name,{}).items()
                                         if int(kid) in public_losses}
            result.evidence["attacker_staging_loss_ids"] = [kid for kid in result.evidence.get("attacker_staging_loss_ids",())
                                                            if kid in public_losses]
            result.evidence["attacker_operations"] = [op | {
                "start":max(str(public_first),op["start"]),
                "home_loss_ids":[kid for kid in op["home_loss_ids"] if kid in public_losses]}
                for op in result.evidence.get("attacker_operations",()) if op["end"] >= str(public_first)]
            result.home_loss_support = {kid:v for kid,v in result.home_loss_support.items() if kid in public_losses}
            result.evidence.update({
                "year_active_days": len(active),
                "year_active_weeks": len({(d.isocalendar().year,d.isocalendar().week) for d in active}),
                "unique_pilots": len({p for r in visible for p in r.active_pilot_ids}),
                "max_inactive_gap_days": max(((b-a).days-1 for a,b in zip(ordered_active,ordered_active[1:])),default=0),
                "last_direct_activity": str(result.last_activity) if result.last_activity else None,
                "boundary_support_used": bool(seeds.get(sid, {}).get(cid)),
                "boundary_dependency_start": str(dependency_starts[sid]),
                "boundary_source_invalidated": sid in invalidated,
                "public_history_start": str(public_first),
            })
    return assessments


def has_episode_projection(connection, ruleset_id: str) -> bool:
    with connection.cursor() as q:
        q.execute("""SELECT EXISTS(SELECT 1 FROM corp_residency_scores
          WHERE ruleset_id=%s AND feature_breakdown->'evidence'->>'algorithm'
            IN ('corp-residency-v12','corp-residency-v13','corp-residency-v14','corp-residency-v15','corp-residency-v16','corp-residency-v17','corp-residency-v18','corp-residency-v19','corp-residency-v20','corp-residency-v21'))""", (ruleset_id,))
        return q.fetchone()[0]


def uses_episode_model(connection, ruleset_id: str) -> bool:
    """Keep a legacy active projection stable while a new candidate is built."""
    from app.history.ruleset import target_ruleset_id
    return has_episode_projection(connection, ruleset_id) or ruleset_id == target_ruleset_id(connection)


def refresh_episode_projection(connection, *, as_of: date | None = None,
                               ruleset_id: str | None = None, commit: bool = True,
                               config: EpisodeConfig = DEFAULT_EPISODE_CONFIG, lock_source: bool = True):
    from app.residency.materialize import MaterializationResult

    ruleset_id = resolve_ruleset_id(connection, ruleset_id)
    lock_projection(connection, ruleset_id, lock_source=lock_source)
    if as_of is None:
        with connection.cursor() as q:
            q.execute("SELECT max(day) FROM corp_system_daily")
            as_of = q.fetchone()[0]
        if as_of is None:
            raise ValueError("no corporation daily aggregates are available")
    # A new binary must not rewrite the old public projection while its own
    # candidate is replaying (or after an explicit rollback to an old version).
    with connection.cursor() as q:
        q.execute("""SELECT score.config_version,count(*),
                    min((score.feature_breakdown->>'as_of')::date)
          FROM corp_residency_scores score JOIN active_history_ruleset active
            ON active.singleton=true AND active.ruleset_id=score.ruleset_id
          WHERE score.ruleset_id=%s
            AND score.feature_breakdown->'evidence'->>'algorithm'
              IN ('corp-residency-v12','corp-residency-v13','corp-residency-v14','corp-residency-v15','corp-residency-v16','corp-residency-v17','corp-residency-v18','corp-residency-v19','corp-residency-v20','corp-residency-v21')
          GROUP BY score.config_version""", (ruleset_id,))
        previous = q.fetchall()
    from app.history.ruleset import target_ruleset_id
    if previous and (ruleset_id != target_ruleset_id(connection)
                     or all(row[0] != config.version for row in previous)):
        if commit:
            connection.commit()
        return MaterializationResult(previous[0][2] or as_of, previous[0][0],
                                     sum(row[1] for row in previous), frozen=True)
    assessments = load_assessments(connection, as_of=as_of, config=config, ruleset_id=ruleset_id)
    now = datetime.now(UTC)
    first = as_of - timedelta(days=config.history_days - 1)
    scores, histories, observations, correlations = [], [], [], {}
    excluded_homes = {}
    excluded_context = {}
    with connection.cursor() as q:
        q.execute("""SELECT count(*) FROM archive_import_runs WHERE status='completed'
          AND day BETWEEN %s AND %s""", (as_of - timedelta(days=config.activity_window_days - 1), as_of))
        covered = q.fetchone()[0]
        q.execute("""SELECT min(day) FROM (SELECT day FROM archive_import_runs
          WHERE status='completed' AND day<=%s ORDER BY day DESC LIMIT %s) selected""",
          (as_of,config.history_days))
        selected_first = q.fetchone()[0]
        if selected_first:
            first = min(first,selected_first)
    ratio = min(1., covered / config.activity_window_days)
    for sid, corporations in assessments.items():
        for cid, result in corporations.items():
            e = result.evidence
            excluded_homes.update(e.get("excluded_home_losses", {}))
            excluded_context.update(e.get("excluded_home_context", {}))
            state = result.status
            if state == "unclassified" and not result.episodes:
                continue  # Raw facts/evaluator retain visitors; public projections store conclusions.
            disposition = {"resident": "resident_candidate", "potential_resident": "potential_resident"}.get(state, "visitor")
            # Compatibility numeric field measures rule evidence, never pilot size
            # or an asserted probability. Labels are driven by the pure rules.
            established = bool(result.episodes and result.episodes[-1].qualification == "established")
            score = (80. if established else 45. if result.episodes
                     else min(40., e.get("active_days", 0) * 5.))
            confidence = (.8 if established else .45) * ratio
            age = (as_of - result.last_activity).days if result.last_activity else config.history_days
            detail = e | {
                "observed_activity": {"active_days": e.get("active_days", 0), "active_weeks": e.get("active_weeks", 0),
                    "unique_pilots": e.get("unique_pilots", 0), "local_losses": e.get("local_losses", 0)},
                "observation_limitations": {"coverage_ratio": ratio,
                    "coverage_below_recommended": ratio < config.minimum_coverage_ratio,
                    "absence_is_not_evidence_of_absence": True},
                "persistence": {"days_since_last_active": age,
                    "last_active_day": str(result.last_activity) if result.last_activity else None,
                    "last_supporting_evidence": e.get("last_supporting_evidence"),
                    "active_days_required": config.resident_days, "active_weeks_required": config.resident_weeks,
                    "max_inactive_gap_days": e.get("max_inactive_gap_days", 0), "active_days_last_14": e.get("active_days_last_14", 0)},
                "resident_conflict": {"opposing_events": e.get("opposing_events", 0),
                    "opposing_days": e.get("opposing_days", 0), "conflict_share": e.get("opposing_share", 0)},
                "resident_conflict_filter_applied": e.get("visitor_filter_applied", False),
            }
            scores.append((cid, sid, config.version, score, confidence, 0.,
                json.dumps({"disposition": disposition, "as_of": str(as_of), "evidence": detail,
                            "feature_contributions": {"persistence": score, "unique_pilot_score": 0}}), now, ruleset_id))
            for episode in result.episodes:
                hid = str(uuid5(NAMESPACE_URL, f"liminal:{ruleset_id}:{sid}:{cid}:{episode.first_supported}"))
                status = "current_resident" if episode.status == "resident" else episode.status
                ended = episode.status == "likely_moved_out"
                episode_confidence = (.8 if episode.qualification == "established" else .45) * ratio
                histories.append((hid, "corporation", cid, sid, episode.first_supported,
                    episode.last_supported if ended else None, status, episode_confidence,
                    json.dumps(detail | {"evidence_kind": episode.evidence_kind,
                                         "residency_qualification": episode.qualification,
                                         "established_at": str(episode.established_at) if episode.established_at else None,
                                         "last_supporting_evidence": str(episode.last_supported),
                                         "departure_coverage_sufficient": ended,
                                         "window_limited": episode.window_limited}), config.version,
                    episode.first_supported, episode.last_supported,
                    "no_activity_after_covered_window" if ended else None,
                    json.dumps({"detected_at": str(episode.departure_detected) if episode.departure_detected else None}),
                    as_of, ruleset_id))
            observations.append(("corporation", cid, sid, datetime.combine(as_of, time.min, UTC),
                first, as_of, score, 0., score, confidence, state, covered, ratio,
                json.dumps(detail), config.version, ruleset_id))
            for kid, attribution in result.home_loss_support.items():
                prior = correlations.get(kid)
                if prior is None:
                    correlations[kid] = [cid, [cid], attribution]
                else:
                    prior[1].append(cid)
                    if attribution == "direct_owner":
                        prior[0], prior[2] = cid, attribution
    with connection.cursor() as q:
        # All mutations remain inside the caller's transaction and this ruleset.
        for table in ["structure_loss_correlations"]:
            q.execute(f"DELETE FROM {table} WHERE ruleset_id=%s", (ruleset_id,))
        q.execute("DELETE FROM corp_residency_scores WHERE ruleset_id=%s AND config_version=%s", (ruleset_id, config.version))
        q.execute("DELETE FROM residency_history WHERE ruleset_id=%s AND entity_type='corporation' AND config_version=%s", (ruleset_id, config.version))
        if scores:
            execute_values(q, """INSERT INTO corp_residency_scores(corporation_id,solar_system_id,config_version,
              score,confidence,system_concentration_ratio,feature_breakdown,computed_at,ruleset_id) VALUES %s""", scores)
        if histories:
            execute_values(q, """INSERT INTO residency_history(history_id,entity_type,entity_id,solar_system_id,
              valid_from,valid_to,status,confidence,summary_evidence,config_version,first_observed_at,
              last_observed_at,departure_reason,departure_evidence,last_evaluated_covered_day,ruleset_id) VALUES %s""", histories)
        if observations:
            execute_values(q, """INSERT INTO residency_observations(entity_type,entity_id,solar_system_id,
              observed_at,window_start,window_end,direct_score,corporation_score,score,confidence,disposition,
              everef_covered_days,coverage_ratio,evidence,config_version,ruleset_id) VALUES %s
              ON CONFLICT(entity_type,entity_id,solar_system_id,observed_at,config_version,ruleset_id)
              DO UPDATE SET score=EXCLUDED.score,confidence=EXCLUDED.confidence,disposition=EXCLUDED.disposition,
              evidence=EXCLUDED.evidence,everef_covered_days=EXCLUDED.everef_covered_days,coverage_ratio=EXCLUDED.coverage_ratio""", observations)
        if correlations or excluded_homes:
            execute_values(q, """INSERT INTO structure_loss_correlations(killmail_id,affected_corporation_id,
              correlation_kind,eligible_for_assessment,rationale,computed_at,ruleset_id) VALUES %s""",
                [(kid, data[0], "direct_resident_owner" if data[2] == "direct_owner" else "co_defender_resident",
                  True, json.dumps({"affected_corporation_ids": sorted(set(data[1])), "reason": data[2]}), now, ruleset_id)
                 for kid, data in correlations.items()] + [
                    (kid, None, "not_assessable", False,
                     json.dumps({"reason": excluded_homes[kid]} | excluded_context.get(kid, {})), now, ruleset_id)
                    for kid in sorted(set(excluded_homes) - set(correlations))])
    from app.residency.boundary import save_boundary
    save_boundary(connection, ruleset_id=ruleset_id, config=config, as_of=as_of,
        first=first, assessments=assessments,
        dependency_start={sid: date.fromisoformat(next(iter(results.values())).evidence["boundary_dependency_start"])
                          for sid,results in assessments.items() if results})
    if commit:
        connection.commit()
    return MaterializationResult(as_of, config.version, len(scores))
