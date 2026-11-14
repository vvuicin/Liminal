import os

import psycopg2
import pytest


@pytest.mark.integration
def test_metadata_domain_rejects_kspace_region() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        with pytest.raises(psycopg2.errors.CheckViolation):
            cursor.execute(
                """INSERT INTO wormhole_systems
                (solar_system_id,j_name,region_id,can_anchor_structures,
                 residency_inference_allowed,source_name,source_version,source_url)
                VALUES (30000142,'Not J-space',10000002,true,true,'test','test','test')"""
            )
        connection.rollback()
