"""Read the one active public history namespace."""

from psycopg2.extensions import connection as Connection


def resolve_ruleset_id(connection: Connection, requested: str | None) -> str:
    if requested is not None:
        if not requested or len(requested) > 128:
            raise ValueError("invalid ruleset id")
        return requested
    with connection.cursor() as cursor:
        cursor.execute("SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true")
        row = cursor.fetchone()
    if row is None:
        raise RuntimeError("active history ruleset is missing")
    return row[0]


def previous_ruleset_id(connection: Connection) -> str | None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT previous_ruleset_id FROM active_history_ruleset WHERE singleton=true"
        )
        row = cursor.fetchone()
    return row[0] if row else None
