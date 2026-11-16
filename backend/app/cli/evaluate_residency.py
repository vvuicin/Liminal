"""Read-only chronological evaluation and dated calibration assertions."""
import argparse
import json
import os
from dataclasses import asdict
from datetime import date

import psycopg2

from app.residency.episode_store import load_assessments
from app.residency.episodes import DEFAULT_EPISODE_CONFIG, EpisodeConfig


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--system", action="append")
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--config", help="JSON overrides for episode_config.json")
    parser.add_argument("--assertions", help="JSON list: system, corporation_id, as_of, status, optional eviction_status")
    args = parser.parse_args()
    config = DEFAULT_EPISODE_CONFIG
    if args.config:
        with open(args.config) as f:
            config = EpisodeConfig(**(asdict(config) | json.load(f)))
    assertions = []
    if args.assertions:
        with open(args.assertions) as f:
            assertions = json.load(f)
    failed = 0
    with psycopg2.connect(os.environ["DATABASE_URL"]) as c:
        c.set_session(readonly=True, isolation_level="REPEATABLE READ")
        with c.cursor() as q:
            q.execute("SELECT max(day) FROM archive_import_runs WHERE status='completed'")
            end = args.as_of or q.fetchone()[0]
            requests = [(s, end, None) for s in args.system or []]
            requests += [(a["system"], date.fromisoformat(a["as_of"]), a) for a in assertions]
            if not requests:
                parser.error("--system or --assertions required")
            cache = {}
            for system, day, assertion in requests:
                q.execute("SELECT solar_system_id FROM wormhole_systems WHERE lower(j_name)=lower(%s)", (system,))
                row = q.fetchone()
                if row is None:
                    parser.error(f"unknown system {system}")
                sid = row[0]
                if (sid, day) not in cache:
                    cache[sid, day] = load_assessments(c, as_of=day, system_id=sid, config=config).get(sid, {})
                results = cache[sid, day]
                if assertion:
                    r = results.get(assertion["corporation_id"])
                    matched = r is not None and r.status == assertion["status"]
                    if r and "eviction_status" in assertion:
                        matched = matched and r.eviction_status == assertion["eviction_status"]
                    failed += not matched
                    print(json.dumps({"system": system, "as_of": str(day), "expected": assertion,
                        "actual": {"status": r.status, "eviction_status": r.eviction_status,
                                   "last_supported": str(r.last_supported)} if r else None,
                        "passed": matched}, default=str))
                else:
                    print(json.dumps({"system": system, "as_of": str(day), "config": asdict(config),
                        "corporations": [asdict(r) for r in results.values()]}, default=str))
    if failed:
        raise SystemExit(f"{failed} calibration assertions failed")


if __name__ == "__main__":
    main()
