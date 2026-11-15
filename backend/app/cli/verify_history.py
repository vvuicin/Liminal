"""Read-only operator report for durable public residency history."""
from __future__ import annotations

import argparse
import os
from datetime import date

import psycopg2

from app.history.ruleset_pointer import resolve_ruleset_id
from app.history.window import public_history_cutoff


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--system")
    target.add_argument("--corporation-id", type=int)
    target.add_argument("--character-id", type=int)
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--show-observations", action="store_true")
    parser.add_argument("--ruleset", help="Inspect a candidate instead of the active public history")
    args = parser.parse_args()
    with psycopg2.connect(os.environ["DATABASE_URL"]) as connection, connection.cursor() as cursor:
        where, values = _target_clause(args)
        ruleset = resolve_ruleset_id(connection, args.ruleset)
        cutoff = public_history_cutoff(connection)
        print(f"Ruleset: {ruleset}; archive window begins {cutoff}")
        cursor.execute(
            f"""SELECT entity_type,entity_id,solar_system_id,valid_from,valid_to,status,confidence,
                       first_observed_at,last_observed_at,departure_reason,departure_evidence
                  FROM residency_history WHERE {where} AND ruleset_id=%s
                    AND (valid_to IS NULL OR valid_to >= %s::date)
                    AND (%s::date IS NULL OR valid_from < %s::date + interval '1 day')
                  ORDER BY valid_from DESC""",
            values + (ruleset, cutoff, args.as_of, args.as_of),
        )
        for row in cursor:
            print(" ".join(str(value) for value in row))
        if args.show_observations:
            cursor.execute(
                f"""SELECT entity_type,entity_id,solar_system_id,observed_at,direct_score,
                           corporation_score,everef_covered_days,evidence
                      FROM residency_observations WHERE {where} AND ruleset_id=%s
                        AND observed_at >= %s::date
                        AND (%s::date IS NULL OR observed_at < %s::date + interval '1 day')
                      ORDER BY observed_at DESC""",
                values + (ruleset, cutoff, args.as_of, args.as_of),
            )
            for row in cursor:
                print("observation", " ".join(str(value) for value in row))
    print("Limitation: only completed EVE Ref archive days count toward an absence conclusion.")


def _target_clause(args: argparse.Namespace) -> tuple[str, tuple[object, ...]]:
    if args.system:
        return "solar_system_id=(SELECT solar_system_id FROM wormhole_systems WHERE lower(j_name)=lower(%s))", (args.system,)
    if args.corporation_id:
        return "entity_type='corporation' AND entity_id=%s", (args.corporation_id,)
    return "entity_type='character' AND entity_id=%s", (args.character_id,)


if __name__ == "__main__":
    main()
