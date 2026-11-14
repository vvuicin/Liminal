"""Resolve one batch of pending killmail entity names through bulk ESI."""
from __future__ import annotations

import argparse
import os

import psycopg2

from app.esi.client import EsiCircuitOpen, EsiClient
from app.identity.resolver import BulkNameResolver, PostgresResolutionRepository


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=1000)
    args = parser.parse_args()
    try:
        with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
            resolver = BulkNameResolver(
                EsiClient(),
                PostgresResolutionRepository(connection),
            )
            summary = resolver.resolve_pending(batch_size=args.batch_size)
    except EsiCircuitOpen as error:
        print(f"Entity resolution paused: {error}")
        return 0
    print(
        f"Entity resolution: {summary.resolved} resolved, "
        f"{summary.unresolvable} unresolvable across {summary.requests} requests."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
