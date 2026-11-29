"""Chronological personal evidence projected beside the corporation model."""
from __future__ import annotations

import json
from bisect import bisect_right
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from functools import cache
from itertools import pairwise
from uuid import NAMESPACE_URL, uuid5

from psycopg2.extras import execute_values

from app.history.ruleset_pointer import resolve_ruleset_id
from app.residency.boundary import context_days, load_boundary, save_boundary
from app.residency.character_episodes import (
    DEFAULT_CHARACTER_EPISODE_CONFIG,
    corporation_anchor,
    personal_combats,
)
from app.residency.episodes import DEFAULT_EPISODE_CONFIG, HomeLoss, evaluate_system
from app.residency.scoring import CorporationDailyActivity, SystemEligibility


def load_character_assessments(connection, *, as_of, ruleset_id=None, system_id=None,
                               config=DEFAULT_CHARACTER_EPISODE_CONFIG, character_id=None,
                               _corporate_projection_current=False):
    """SELECT-only; all participation and memberships use event-time facts."""
    ruleset_id=resolve_ruleset_id(connection,ruleset_id)
    corporate_assessments=None
    if not _corporate_projection_current:
        # Standalone/historical diagnostics must reconstruct dated anchors and
        # validate source revisions, not silently use an absent future snapshot.
        from app.residency.episode_store import load_assessments
        corporate_assessments=load_assessments(connection,as_of=as_of,
            ruleset_id=ruleset_id,system_id=system_id)
    public_first=as_of-timedelta(days=config.history_days-1)
    with connection.cursor() as q:
        q.execute("""SELECT min(day) FROM (SELECT day FROM archive_import_runs
          WHERE status='completed' AND day<=%s ORDER BY day DESC LIMIT %s) selected""",(as_of,config.history_days))
        selected=q.fetchone()[0]
        if selected:
            public_first=min(public_first,selected)
        first=public_first-timedelta(days=context_days(config))
        seeds,provenance,invalidated=load_boundary(connection,ruleset_id=ruleset_id,config=config,
            as_of=as_of,first=public_first,system_id=system_id,entity_type="character")
        q.execute("""SELECT solar_system_id,residency_inference_allowed,can_anchor_structures,has_npc_stations
          FROM wormhole_systems WHERE (%s::integer IS NULL OR solar_system_id=%s)""",(system_id,system_id))
        eligibility={r[0]:SystemEligibility(*r) for r in q}
        q.execute("""SELECT day FROM archive_import_runs WHERE status='completed' AND day BETWEEN %s AND %s
          UNION SELECT day FROM historical_replay_runs,unnest(selected_days) day
            WHERE status='promoted' AND day BETWEEN %s AND %s""",(first,as_of,first,as_of))
        covered={r[0] for r in q}
        q.execute("""SELECT character_id,solar_system_id,day,kills,losses,encounters,corporation_id
          FROM character_system_daily WHERE day BETWEEN %s AND %s
            AND character_id>0 AND encounters>0
            AND (%s::bigint IS NULL OR character_id=%s)
            AND (%s::integer IS NULL OR solar_system_id=%s) ORDER BY solar_system_id,character_id,day""",
          (first,as_of,character_id,character_id,system_id,system_id))
        activities=defaultdict(lambda:defaultdict(list))
        memberships=defaultdict(list)
        for pid,sid,day,kills,losses,encounters,cid in q:
            activities[sid][pid].append(CorporationDailyActivity(pid,sid,day,kills=kills,losses=losses,
                encounters=encounters,active_pilot_ids=(pid,)))
            memberships[sid,pid].append((day,cid))
        # The corporation projection has just been computed at this checkpoint.
        # Use only its accepted dated support, never today's ESI affiliation.
        q.execute("""SELECT solar_system_id,support,dependency_start FROM residency_boundary_state
          WHERE ruleset_id=%s AND evaluated_at<=%s
            AND (%s::integer IS NULL OR solar_system_id=%s)""",(ruleset_id,as_of,system_id,system_id))
        corporate_support={}
        dependencies={sid:first for sid in set(activities)|set(seeds)}
        for sid,support,dependency in q:
            corporate_support[sid]={corporation_anchor(int(cid)):sorted(date.fromisoformat(p[0])
                for p in points if p[1] != "potential_activity" and date.fromisoformat(p[0])<=as_of) for cid,points in support.items()}
            dependencies[sid]=min(first,dependency)
        if corporate_assessments is not None:
            corporate_support={}
            for sid,corporations in corporate_assessments.items():
                corporate_support[sid]={corporation_anchor(cid):sorted(r.accepted_support)
                                        for cid,r in corporations.items() if r.accepted_support}
                dependencies[sid]=min([first]+[date.fromisoformat(r.evidence['boundary_dependency_start'])
                    for r in corporations.values() if 'boundary_dependency_start' in r.evidence])
        for (sid,pid,day),proof in provenance.items():
            dependencies[sid]=min(dependencies.get(sid,first),date.fromisoformat(proof[0]))
        start=datetime.combine(first,time.min,UTC)
        end=datetime.combine(as_of+timedelta(days=1),time.min,UTC)
        q.execute("""SELECT k.solar_system_id,k.killmail_id,(k.occurred_at AT TIME ZONE 'UTC')::date,
          v.character_id,COALESCE(v.event_corporation_id,v.corporation_id),
          array_agg(DISTINCT a.character_id) FILTER(WHERE a.character_id>0),
          array_agg(DISTINCT COALESCE(a.event_corporation_id,a.corporation_id))
            FILTER(WHERE COALESCE(a.event_corporation_id,a.corporation_id)>=2000000),
          bool_or(t.structure_tier IS NOT NULL)
          FROM killmails k JOIN killmail_participants v USING(killmail_id,occurred_at)
          JOIN killmail_participants a USING(killmail_id,occurred_at)
          LEFT JOIN eve_type_classifications t ON t.type_id=v.ship_type_id
          WHERE k.occurred_at>=%s AND k.occurred_at<%s AND v.role='victim'
            AND a.role IN ('attacker','final_blow')
            AND (%s::integer IS NULL OR k.solar_system_id=%s)
          GROUP BY k.solar_system_id,k.killmail_id,k.occurred_at,v.character_id,
            COALESCE(v.event_corporation_id,v.corporation_id)""",(start,end,system_id,system_id))
        fights=defaultdict(list)
        attackers={}
        for sid,kid,day,victim,cid,pilots,corps,structure in q:
            pilots=tuple(pilots or ())
            attackers[kid]=pilots
            perspectives=personal_combats(kid,day,victim,cid,pilots,corps or (),bool(structure))
            if pilots:
                for pid in pilots:
                    if character_id is not None and pid!=character_id:
                        continue
                    # Each evaluation concerns this pilot only. Keeping a full
                    # fleet on every perspective makes indexing quadratic.
                    fights[sid,pid].append(replace(perspectives[0],attacker_corporation_ids=(pid,)))
            if victim and (character_id is None or victim==character_id):
                fights[sid,victim].append(perspectives[-1])
        q.execute("""SELECT solar_system_id,killmail_id,(occurred_at AT TIME ZONE 'UTC')::date,
          owner_corporation_id,structure_tier FROM structure_loss_events
          WHERE occurred_at>=%s AND occurred_at<%s
            AND structure_tier IN ('high_residency','medium_utility')
            AND (%s::integer IS NULL OR solar_system_id=%s)""",(start,end,system_id,system_id))
        homes=defaultdict(list)
        public_home_ids=set()
        for sid,kid,day,cid,tier in q:
            event=HomeLoss(kid,day,corporation_anchor(cid),tier,attackers.get(kid,()))
            if day>=public_first:
                public_home_ids.add(kid)
            for pid in attackers.get(kid,()):
                if character_id is None or pid==character_id:
                    homes[sid,pid].append(replace(event,attacker_corporation_ids=(pid,)))
    assessments={}
    for sid in sorted(set(activities)|set(seeds)):
        if sid not in eligibility:
            continue
        if not eligibility[sid].residency_inference_allowed:
            assessments[sid]={}
            continue
        anchor_support=corporate_support.get(sid,{})
        @cache
        def anchors_at(day, anchor_support=anchor_support):
            found=[]
            for cid,points in anchor_support.items():
                index=bisect_right(points,day)-1
                if index>=0 and (day-points[index]).days<DEFAULT_EPISODE_CONFIG.departure_days:
                    found.append(cid)
            return frozenset(found)
        assessments[sid]={}
        for pid in sorted(set(activities[sid])|set(seeds.get(sid,{}))):
            if character_id is not None and pid!=character_id:
                continue
            rows=activities[sid][pid]
            # A never-established pilot below even the potential day minimum
            # cannot produce a conclusion. Avoid evaluating hundreds of
            # thousands of one-off system visits during a full-year replay.
            # Explicit diagnostics still return the complete unclassified data.
            if (character_id is None and not seeds.get(sid,{}).get(pid)
                    and len({r.day for r in rows if r.kills+r.losses>0})<config.potential_days):
                continue
            result=evaluate_system(activities=rows,losses=homes[sid,pid],combats=fights[sid,pid],
                covered_dates=covered,eligibility=eligibility[sid],as_of=as_of,config=config,
                history_start=first,established_support={pid:seeds[sid][pid]} if pid in seeds.get(sid,{}) else None,
                establishment_origins={pid: {d: date.fromisoformat(provenance[sid,pid,d][3])
                    if provenance[sid,pid,d][3] else None for d in seeds.get(sid,{}).get(pid,{})
                    if (sid,pid,d) in provenance}},
                external_residents=anchors_at,infer_ownership=False,minimum_entity_id=1).get(pid)
            if result is None:
                continue
            result.boundary_provenance={d:provenance[sid,pid,d] for d in seeds.get(sid,{}).get(pid,{})
                                        if (sid,pid,d) in provenance}
            result.episodes=[e for e in result.episodes if e.last_supported>=public_first or e.status in {'resident','potential_resident'}]
            for episode in result.episodes:
                if episode.first_supported<public_first:
                    episode.first_supported=public_first
                    episode.window_limited=True
            if result.last_supported and result.last_supported<public_first and not result.episodes:
                result.status='unclassified'
                result.last_supported=None
                result.evidence['last_supporting_evidence']=None
            visible=[r for r in rows if r.day>=public_first]
            active=sorted({r.day for r in visible if r.kills+r.losses>0})
            result.last_activity=max(active,default=None)
            e=result.evidence
            for name in ('opposition_excluded_activity_days','operation_excluded_activity_days','potential_operation_excluded_activity_days'):
                e[name]=[d for d in e[name] if d>=str(public_first)]
            e['attacker_operations']=[op|{'start':max(op['start'],str(public_first)),
                'home_loss_ids':[kid for kid in op['home_loss_ids'] if kid in public_home_ids]}
                for op in e['attacker_operations'] if op['end']>=str(public_first)]
            same_home=any(corporation_anchor(cid) in anchors_at(day) for day,cid in memberships[sid,pid]
                          if day>=as_of-timedelta(days=config.activity_window_days-1))
            e.update({'entity_type':'character','ownership_inference':False,
                'corporation_support':'same_system_event_time_membership' if same_home else 'no_same_system_support',
                'corporation_support_assigns_residency':False,'public_history_start':str(public_first),
                'year_active_days':len(active),
                'year_active_weeks':len({(d.isocalendar().year,d.isocalendar().week) for d in active}),
                'last_direct_activity':str(result.last_activity) if result.last_activity else None,
                'max_inactive_gap_days':max(((b-a).days-1 for a,b in pairwise(active)),default=0),
                'boundary_support_used':bool(seeds.get(sid,{}).get(pid)),
                'boundary_source_invalidated':sid in invalidated,
                'boundary_dependency_start':str(dependencies.get(sid,first))})
            assessments[sid][pid]=result
    return assessments


def refresh_character_projection(connection, *, as_of, ruleset_id=None,
                                 config=DEFAULT_CHARACTER_EPISODE_CONFIG,
                                 _corporate_projection_current=False):
    """Replace only this candidate's personal snapshot inside caller transaction."""
    ruleset_id=resolve_ruleset_id(connection,ruleset_id)
    results=load_character_assessments(connection,as_of=as_of,ruleset_id=ruleset_id,config=config,
                                     _corporate_projection_current=_corporate_projection_current)
    scores,histories,observations=[],[],[]
    first=as_of-timedelta(days=config.history_days-1)
    with connection.cursor() as q:
        q.execute("""SELECT min(day) FROM (SELECT day FROM archive_import_runs WHERE status='completed'
          AND day<=%s ORDER BY day DESC LIMIT %s) selected""",(as_of,config.history_days))
        selected=q.fetchone()[0]
        if selected:
            first=min(first,selected)
        q.execute("SELECT count(*) FROM archive_import_runs WHERE status='completed' AND day BETWEEN %s AND %s",
                  (as_of-timedelta(days=config.activity_window_days-1),as_of))
        covered=q.fetchone()[0]
    ratio=min(1.,covered/config.activity_window_days)
    now=datetime.now(UTC)
    for sid,pilots in results.items():
        for pid,result in pilots.items():
            if result.status=='unclassified' and not result.episodes:
                continue
            established=bool(result.episodes and result.episodes[-1].qualification=='established')
            value=80. if established else 45.
            confidence=(.8 if established else .45)*ratio
            rationale={'status':result.status,'as_of':str(as_of),'confidence':confidence,
                'last_activity':str(result.last_activity) if result.last_activity else None,
                'last_supported':str(result.last_supported) if result.last_supported else None,
                'first_supported':str(result.episodes[-1].first_supported) if result.episodes else None,
                'evidence':result.evidence}
            corp_value=80. if result.evidence['corporation_support']=='same_system_event_time_membership' else 0.
            scores.append((pid,sid,config.version,value,corp_value,1,json.dumps(rationale),now,ruleset_id))
            for episode in result.episodes:
                ended=episode.status=='likely_moved_out'
                hid=str(uuid5(NAMESPACE_URL,f'liminal:character:{ruleset_id}:{sid}:{pid}:{episode.first_supported}'))
                histories.append((hid,'character',pid,sid,episode.first_supported,
                    episode.last_supported if ended else None,'likely_moved_out' if ended else ('current_resident' if episode.qualification=='established' else 'potential_resident'),
                    (.8 if episode.qualification=='established' else .45)*ratio,
                    json.dumps(result.evidence|{'evidence_kind':episode.evidence_kind,
                    'residency_qualification':episode.qualification,
                    'established_at':str(episode.established_at) if episode.established_at else None,
                    'last_supporting_evidence':str(episode.last_supported),
                    'departure_coverage_sufficient':ended,
                    'window_limited':episode.window_limited}),config.version,
                    episode.first_supported,episode.last_supported,
                    'no_activity_after_covered_window' if ended else None,
                    json.dumps({'detected_at':str(episode.departure_detected) if episode.departure_detected else None}),
                    as_of,ruleset_id))
            observations.append(('character',pid,sid,datetime.combine(as_of,time.min,UTC),
                first,as_of,value,corp_value,value,confidence,result.status,covered,ratio,
                json.dumps(result.evidence),config.version,ruleset_id))
    with connection.cursor() as q:
        q.execute('DELETE FROM character_home_scores WHERE ruleset_id=%s AND config_version=%s',(ruleset_id,config.version))
        q.execute("DELETE FROM residency_history WHERE ruleset_id=%s AND entity_type='character' AND config_version=%s",
                  (ruleset_id,config.version))
        if scores:
            execute_values(q,"""INSERT INTO character_home_scores(character_id,solar_system_id,config_version,
              direct_score,corporation_score,candidate_rank,rationale,computed_at,ruleset_id) VALUES %s""",scores)
        if histories:
            execute_values(q,"""INSERT INTO residency_history(history_id,entity_type,entity_id,solar_system_id,
              valid_from,valid_to,status,confidence,summary_evidence,config_version,first_observed_at,last_observed_at,
              departure_reason,departure_evidence,last_evaluated_covered_day,ruleset_id) VALUES %s""",histories)
        if observations:
            execute_values(q,"""INSERT INTO residency_observations(entity_type,entity_id,solar_system_id,observed_at,
              window_start,window_end,direct_score,corporation_score,score,confidence,disposition,everef_covered_days,
              coverage_ratio,evidence,config_version,ruleset_id) VALUES %s
              ON CONFLICT(entity_type,entity_id,solar_system_id,observed_at,config_version,ruleset_id)
              DO UPDATE SET direct_score=EXCLUDED.direct_score,corporation_score=EXCLUDED.corporation_score,
              score=EXCLUDED.score,confidence=EXCLUDED.confidence,disposition=EXCLUDED.disposition,
              everef_covered_days=EXCLUDED.everef_covered_days,coverage_ratio=EXCLUDED.coverage_ratio,evidence=EXCLUDED.evidence""",observations)
    save_boundary(connection,ruleset_id=ruleset_id,config=config,as_of=as_of,first=first,
        assessments=results,dependency_start={sid:date.fromisoformat(next(iter(pilots.values())).evidence['boundary_dependency_start'])
                                            for sid,pilots in results.items() if pilots},entity_type='character')
    return len(observations)
