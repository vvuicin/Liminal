import os

import psycopg2
import pytest

from app.identity.resolver import BulkNameResolver, PostgresResolutionRepository


@pytest.mark.integration
def test_postgres_resolver_updates_player_entities_and_skips_npc_corporations() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")

    class Client:
        def resolve_names(self, ids: list[int]) -> list[dict[str, object]]:
            categories = {2110000001: "character", 2000001: "corporation", 99000001: "alliance"}
            return [
                {"category": categories[entity_id], "id": entity_id, "name": f"Name {entity_id}"}
                for entity_id in ids
            ]

    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("INSERT INTO characters(character_id) VALUES (2110000001)")
        cursor.execute(
            "INSERT INTO corporations(corporation_id,is_npc) VALUES (2000001,false),(1000001,true)"
        )
        cursor.execute("INSERT INTO alliances(alliance_id) VALUES (99000001)")
        connection.commit()

        summary = BulkNameResolver(
            Client(), PostgresResolutionRepository(connection)
        ).resolve_pending()
        assert summary.resolved == 3

        cursor.execute(
            "SELECT resolution_status::text FROM corporations WHERE corporation_id=1000001"
        )
        assert cursor.fetchone()[0] == "pending"
        cursor.execute(
            "SELECT count(*) FROM characters WHERE resolution_status='resolved' AND name IS NOT NULL"
        )
        assert cursor.fetchone()[0] == 1


@pytest.mark.integration
def test_pending_resolution_prioritizes_corporations_over_characters() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("INSERT INTO characters(character_id) VALUES (2110000099)")
        cursor.execute("INSERT INTO corporations(corporation_id,is_npc) VALUES (21009991,false)")
        cursor.execute("INSERT INTO alliances(alliance_id) VALUES (99009991)")
        connection.commit()
        refs = PostgresResolutionRepository(connection).pending(1)
        assert [(ref.category, ref.entity_id) for ref in refs] == [("corporation", 21009991)]
