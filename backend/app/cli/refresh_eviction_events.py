"""Group public qualifying structure losses and reassess eviction events."""
from __future__ import annotations
import os
import psycopg2
from app.evictions.materialize_events import refresh_eviction_events
def main() -> None:
    with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
        result = refresh_eviction_events(connection)
    print(f"Grouped {result.grouped_losses} losses; assessed {result.assessed_events} events.")
if __name__ == "__main__":
    main()
