import psycopg2

from app.core.config import settings


def database_is_available() -> bool:
    """Perform a minimal connection check without exposing database details."""
    try:
        with (
            psycopg2.connect(settings.database_url, connect_timeout=2) as connection,
            connection.cursor() as cursor,
        ):
            cursor.execute("SELECT 1")
            return cursor.fetchone() == (1,)
    except psycopg2.Error:
        return False
