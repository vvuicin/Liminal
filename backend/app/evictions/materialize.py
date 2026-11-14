"""Persist Task 17 structure-loss correlations from public score snapshots."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from psycopg2.extensions import connection as Connection
from psycopg2.extras import execute_values

from app.evictions.correlation import (
    CorrelationKind,
    ResidentCandidate,
    StructureLoss,
    StructureTier,
    correlate_structure_loss,
)
from app.residency.scoring import DEFAULT_RESIDENCY_CONFIG, ResidencyScoringConfig


@dataclass(frozen=True)
class CorrelationMaterializationResult:
    config_version: str
    processed_losses: int
    matched_losses: int


def refresh_structure_loss_correlations(
    connection: Connection,
    *,
    config: ResidencyScoringConfig = DEFAULT_RESIDENCY_CONFIG,
    computed_at: datetime | None = None,
) -> CorrelationMaterializationResult:
    """Refresh public correlations; no eviction event or conclusion is created."""
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT loss.killmail_id,loss.solar_system_id,loss.owner_corporation_id,
                      loss.owner_alliance_id,loss.structure_tier,loss.co_defender_corp_ids,
                      system.can_anchor_structures
                 FROM structure_loss_events AS loss
                 JOIN wormhole_systems AS system USING(solar_system_id)
                 ORDER BY loss.occurred_at,loss.killmail_id"""
        )
        losses = cursor.fetchall()
        cursor.execute(
            """SELECT score.solar_system_id,score.corporation_id,
                      corporation.alliance_id,score.score,score.confidence
                 FROM corp_residency_scores AS score
                 LEFT JOIN corporations AS corporation USING(corporation_id)
                 WHERE score.config_version=%s
                   AND score.feature_breakdown->>'disposition'='resident_candidate'
                 ORDER BY score.solar_system_id,score.score DESC,
                          score.confidence DESC,score.corporation_id""",
            (config.version,),
        )
        residents_by_system: dict[int, list[ResidentCandidate]] = {}
        for system_id, corporation_id, alliance_id, score, confidence in cursor.fetchall():
            residents_by_system.setdefault(system_id, []).append(
                ResidentCandidate(corporation_id, alliance_id, float(score), float(confidence))
            )
        correlations = [
            correlate_structure_loss(
                StructureLoss(
                    killmail_id=row[0], solar_system_id=row[1], owner_corporation_id=row[2],
                    owner_alliance_id=row[3], tier=StructureTier(row[4]),
                    co_defender_corp_ids=tuple(row[5]), can_anchor_structures=row[6],
                ),
                tuple(residents_by_system.get(row[1], [])),
            )
            for row in losses
        ]
        if correlations:
            execute_values(
                cursor,
                """INSERT INTO structure_loss_correlations
                   (killmail_id,affected_corporation_id,correlation_kind,
                    eligible_for_assessment,rationale,computed_at)
                   VALUES %s
                   ON CONFLICT(killmail_id) DO UPDATE SET
                     affected_corporation_id=EXCLUDED.affected_corporation_id,
                     correlation_kind=EXCLUDED.correlation_kind,
                     eligible_for_assessment=EXCLUDED.eligible_for_assessment,
                     rationale=EXCLUDED.rationale,computed_at=EXCLUDED.computed_at""",
                [
                    (item.killmail_id, item.affected_corporation_id, item.kind.value,
                     item.eligible_for_assessment, json.dumps(item.rationale), computed_at)
                    for item in correlations
                ],
                template="(%s,%s,%s,%s,%s::jsonb,COALESCE(%s,now()))",
            )
    connection.commit()
    return CorrelationMaterializationResult(
        config.version, len(correlations),
        sum(
            item.kind
            not in (CorrelationKind.UNMATCHED, CorrelationKind.NOT_ASSESSABLE)
            for item in correlations
        ),
    )
