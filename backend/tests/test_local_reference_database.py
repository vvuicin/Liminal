import copy
import os

import psycopg2
import pytest

from app.bootstrap.first_run import BootstrapSettings
from app.reference_data.bundled import load_bundled_anoik
from app.reference_data.importer import import_anoik_catalog, import_bundled_reference
from app.reference_data.refresh import refresh_anoik
from app.reference_data.report import load_system_reference, load_wormhole_type


@pytest.mark.integration
def test_local_reference_import_is_complete_and_rollback_safe() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    with psycopg2.connect(url) as connection:
        try:
            import_bundled_reference(connection, commit=False)
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM wormhole_systems")
                assert cursor.fetchone()[0] == 2604
                cursor.execute("SELECT count(*) FROM eve_type_classifications")
                assert cursor.fetchone()[0] > 50_000
                cursor.execute(
                    """SELECT region.region_name,constellation.constellation_name,
                              reference.class_code,jsonb_array_length(reference.celestials)
                       FROM wormhole_system_reference AS reference
                       JOIN wormhole_systems AS system USING(solar_system_id)
                       JOIN wormhole_regions AS region USING(region_id)
                       JOIN wormhole_constellations AS constellation USING(constellation_id)
                       WHERE reference.solar_system_id=31000513"""
                )
                assert cursor.fetchone() == ("B-R00005", "B-C00036", "c2", 11)
                reference = load_system_reference(cursor, 31000513)
                assert reference["star"]["type_name"] == "Sun K3 (Yellow Small)"
                assert reference["planet_count"] == 9
                assert reference["moon_count"] == 7
                assert reference["effect_modifiers"]["Shield Capacity"] == "+44%"
                assert [item["code"] for item in reference["statics"]] == ["B274", "Y683"]
                assert any(item["code"] == "F135" for item in reference["possible_wanderers"])
                assert reference["map_precision"] == "schematic"
                assert reference["refresh_status"] == []
                connection_type = load_wormhole_type(cursor, "B274")
                assert connection_type["destination_class"] == "hs"
                assert connection_type["lifetime_hours"] == 24
                assert load_wormhole_type(cursor, "UNKNOWN") is None
        finally:
            connection.rollback()
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM wormhole_system_reference")
        assert cursor.fetchone()[0] == 0


@pytest.mark.integration
def test_bad_anoik_refresh_preserves_previous_reference() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    with psycopg2.connect(url) as connection:
        try:
            import_bundled_reference(connection, commit=False)
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM wormhole_system_statics")
                static_count = cursor.fetchone()[0]
            anoik, provenance = load_bundled_anoik()
            broken = copy.deepcopy(anoik)
            broken["systems"]["J135703"]["statics"] = ["MISSING"]
            with pytest.raises(ValueError, match="static"):
                import_anoik_catalog(connection, broken, provenance, commit=False)
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM wormhole_system_statics")
                assert cursor.fetchone()[0] == static_count
        finally:
            connection.rollback()


@pytest.mark.integration
def test_unavailable_anoik_refresh_records_error_without_replacing_rows() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    with psycopg2.connect(url) as connection:
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM wormhole_system_reference")
                original_count = cursor.fetchone()[0]

            def unavailable(*_args):
                raise OSError("source unavailable")

            assert refresh_anoik(connection, BootstrapSettings(url), fetcher=unavailable) is False
            with connection.cursor() as cursor:
                cursor.execute("SELECT last_status,last_error FROM reference_refresh_state WHERE source_name='anoik'")
                assert cursor.fetchone() == ("failed", "source unavailable")
                cursor.execute("SELECT count(*) FROM wormhole_system_reference")
                assert cursor.fetchone()[0] == original_count
        finally:
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM reference_refresh_state WHERE source_name='anoik'")
            connection.commit()


@pytest.mark.integration
def test_local_import_repairs_missing_ccp_provenance() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    with psycopg2.connect(url) as connection:
        try:
            import_bundled_reference(connection, commit=False)
            with connection.cursor() as cursor:
                cursor.execute("UPDATE wormhole_systems SET ccp_reference_import_id=NULL")
                cursor.execute("DELETE FROM reference_imports WHERE source_name='ccp_sde'")
            import_bundled_reference(connection, commit=False)
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM wormhole_systems WHERE ccp_reference_import_id IS NOT NULL")
                assert cursor.fetchone()[0] == 2604
        finally:
            connection.rollback()
