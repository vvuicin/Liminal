"""Live publication time must not replace the combat event's UTC date."""
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path
from threading import Event
from uuid import uuid4

import psycopg2
import pytest
from alembic import command
from alembic.config import Config
from psycopg2 import sql
from sqlalchemy.engine import make_url

from app.activity.aggregates import aggregate_day
from app.cli import run_live_ingestion as live
from app.history.source_revisions import HISTORY_HANDOFF_LOCK_ID
from app.importers.everef import ingest, normalize
from app.importers.r2z2 import (
    R2Z2RateLimitError, mark_archive_completed, poll_once, reconcile_archive_coverage,
)
from app.importers.sde_types import TypeClassification, upsert_type_classifications


@pytest.fixture(scope="module")
def live_database_url():
    """Revision draining is global; keep these committed CLI tests in their own DB."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL required")
    database_name = f"liminal_live_test_{uuid4().hex}"
    isolated_url = make_url(url).set(database=database_name).render_as_string(hide_password=False)
    admin = psycopg2.connect(url)
    admin.autocommit = True
    try:
        with admin.cursor() as cursor:
            cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("DATABASE_URL", isolated_url)
            patch.setenv("TEST_DATABASE_URL", isolated_url)
            backend = Path(__file__).resolve().parents[1]
            config = Config(str(backend / "alembic.ini"))
            config.set_main_option("script_location", str(backend / "migrations"))
            config.set_main_option("path_separator", "os")
            command.upgrade(config, "head")
            yield isolated_url
    finally:
        with admin.cursor() as cursor:
            cursor.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database_name)))
        admin.close()


@pytest.fixture
def live_db(monkeypatch, live_database_url):
    url = live_database_url
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr(sys, "argv", ["run_live_ingestion", "live"])
    with psycopg2.connect(url) as db:
        with db.cursor() as cursor:
            cursor.execute("DELETE FROM ingestion_cursors WHERE source_name='r2z2'")
            cursor.execute("INSERT INTO ingestion_cursors(source_name,last_sequence) VALUES ('r2z2',0)")
            cursor.execute("""INSERT INTO wormhole_systems
                (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                 residency_inference_allowed,source_name,source_version,source_url)
                VALUES (31002599,'J999991',11000001,true,false,true,'test','test','test')
                ON CONFLICT DO NOTHING""")
        db.commit()
        yield db
        with db.cursor() as cursor:
            cursor.execute("DELETE FROM character_system_daily WHERE character_id=219100001")
            cursor.execute("DELETE FROM corp_system_daily WHERE corporation_id=299100001")
            cursor.execute("DELETE FROM data_coverage_daily WHERE solar_system_id=31002599")
            cursor.execute("DELETE FROM killmail_participants WHERE killmail_id BETWEEN 986410001 AND 986410002")
            cursor.execute("DELETE FROM killmails WHERE killmail_id BETWEEN 986410001 AND 986410002")
            cursor.execute("DELETE FROM ingestion_cursors WHERE source_name='r2z2'")
            cursor.execute("DELETE FROM characters WHERE character_id=219100001")
            cursor.execute("DELETE FROM corporations WHERE corporation_id=299100001")
            cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=31002599 AND source_name='test'")


def _feed(monkeypatch, occurred_at, *, sequence=1, rate_limit_after=False):
    def get_json(url):
        if url.endswith("sequence.json"):
            return {"sequence": sequence + int(rate_limit_after)}
        if rate_limit_after and url.endswith(f"/{sequence + 1}.json"):
            raise R2Z2RateLimitError(url)
        return {
            "hash": "late-live-test",
            "esi": {
                "killmail_id": 986410001,
                "killmail_time": occurred_at,
                "solar_system_id": 31002599,
                "victim": {"character_id": 219100001, "corporation_id": 299100001,
                           "ship_type_id": 587},
                "attackers": [],
            },
        }

    monkeypatch.setattr(live, "poll_once", lambda db, ids: poll_once(db, ids, get_json=get_json))


def _daily_revision(db, day):
    with db.cursor() as cursor:
        cursor.execute("SELECT revision FROM source_fact_revisions WHERE day=%s AND kind='daily_aggregates'", (day,))
        row = cursor.fetchone()
        return row[0] if row else None


@pytest.mark.integration
@pytest.mark.parametrize("day", [date(2026, 11, 15), date(2026, 8, 6), datetime.now(UTC).date()])
def test_live_refreshes_the_event_day_and_duplicate_does_not_reaggregate(live_db, monkeypatch, day):
    # An already computed daily snapshot must incorporate subsequently published combat.
    aggregate_day(live_db, day)
    _feed(monkeypatch, f"{day}T23:59:59Z")
    live.main()
    with live_db.cursor() as cursor:
        cursor.execute("""SELECT last_sequence,target_sequence,pass_start_sequence,
                              target_checked_at IS NOT NULL
                       FROM ingestion_cursors WHERE source_name='r2z2'""")
        assert cursor.fetchone() == (1, 1, 0, True)
        cursor.execute("SELECT day,losses FROM corp_system_daily WHERE corporation_id=299100001")
        assert cursor.fetchall() == [(day, 1)]
        cursor.execute("SELECT day,losses FROM character_system_daily WHERE character_id=219100001")
        assert cursor.fetchall() == [(day, 1)]
        cursor.execute("SELECT everef_imported FROM data_coverage_daily WHERE solar_system_id=31002599 AND day=%s", (day,))
        assert cursor.fetchone() == (False,)
    first = _daily_revision(live_db, day)
    _feed(monkeypatch, f"{day}T23:59:59Z", sequence=2)
    live.main()
    assert _daily_revision(live_db, day) == first


@pytest.mark.integration
def test_live_repairs_a_committed_event_after_partial_poll_rate_limit(live_db, monkeypatch):
    day = date(2026, 8, 7)
    aggregate_day(live_db, day)
    _feed(monkeypatch, "2026-08-07T12:00:00Z", rate_limit_after=True)
    live.main()
    with live_db.cursor() as cursor:
        cursor.execute("SELECT losses FROM corp_system_daily WHERE corporation_id=299100001 AND day=%s", (day,))
        assert cursor.fetchone() == (1,)


@pytest.mark.integration
def test_live_keeps_combat_arriving_during_aggregation_pending(live_db, monkeypatch):
    day = date(2026, 8, 9)
    aggregate_day(live_db, day)
    _feed(monkeypatch, "2026-08-09T12:00:00Z")
    writer_ready = Event()
    writer_pid = []
    second = normalize({
        "killmail_id": 986410002, "killmail_hash": "concurrent-live-test",
        "killmail_time": "2026-08-09T13:00:00Z", "solar_system_id": 31002599,
        "victim": {"character_id": 219100001, "corporation_id": 299100001,
                   "ship_type_id": 587}, "attackers": [],
    }, {31002599})

    def insert_concurrently():
        with psycopg2.connect(os.environ["TEST_DATABASE_URL"]) as writer:
            writer_pid.append(writer.get_backend_pid())
            writer_ready.set()
            ingest(writer, [second], "test", source_name="r2z2")

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = None

        def aggregate_while_ingesting(db, target_day, *, commit=True):
            nonlocal future
            if target_day == day:
                future = executor.submit(insert_concurrently)
                assert writer_ready.wait(timeout=3)
                # Observe the real writer waiting for the aggregate transaction;
                # do not rely on thread timing to establish the interleaving.
                deadline = time.monotonic() + 3
                with db.cursor() as cursor:
                    while True:
                        cursor.execute("SELECT %s = ANY(pg_blocking_pids(%s))", (db.get_backend_pid(), writer_pid[0]))
                        if cursor.fetchone()[0]:
                            break
                        assert time.monotonic() < deadline, "source writer did not wait for aggregate"
                        time.sleep(0.01)
            return aggregate_day(db, target_day, commit=commit)

        monkeypatch.setattr(live, "aggregate_day", aggregate_while_ingesting)
        live.main()
        future.result(timeout=3)

    with live_db.cursor() as cursor:
        cursor.execute("SELECT losses FROM corp_system_daily WHERE corporation_id=299100001 AND day=%s", (day,))
        assert cursor.fetchone() == (1,)
    monkeypatch.setattr(live, "aggregate_day", aggregate_day)
    # The feed has no new sequence, but its previously committed source change remains pending.
    live.main()
    with live_db.cursor() as cursor:
        cursor.execute("SELECT losses FROM corp_system_daily WHERE corporation_id=299100001 AND day=%s", (day,))
        assert cursor.fetchone() == (2,)


@pytest.mark.integration
def test_daily_aggregate_waits_for_handoff_before_locking_daily_rows(live_db, monkeypatch):
    day = date(2026, 8, 10)
    _feed(monkeypatch, "2026-08-10T12:00:00Z")
    live.main()
    writer_ready = Event()
    writer_pid = []

    def competing_aggregate():
        with psycopg2.connect(os.environ["TEST_DATABASE_URL"]) as writer:
            writer_pid.append(writer.get_backend_pid())
            writer_ready.set()
            aggregate_day(writer, day)

    with psycopg2.connect(os.environ["TEST_DATABASE_URL"]) as blocker:
        with blocker.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", (HISTORY_HANDOFF_LOCK_ID,))
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(competing_aggregate)
            try:
                assert writer_ready.wait(timeout=3)
                deadline = time.monotonic() + 3
                with live_db.cursor() as cursor:
                    while True:
                        cursor.execute("SELECT %s = ANY(pg_blocking_pids(%s))", (blocker.get_backend_pid(), writer_pid[0]))
                        if cursor.fetchone()[0]:
                            break
                        assert time.monotonic() < deadline, "aggregate did not wait for handoff"
                        time.sleep(0.01)
                    # Holding the handoff lock must prevent another aggregator from
                    # first taking a daily row lock and reversing the lock order.
                    cursor.execute("""SELECT losses FROM corp_system_daily
                        WHERE corporation_id=299100001 AND day=%s FOR UPDATE NOWAIT""", (day,))
                    assert cursor.fetchone() == (1,)
                live_db.commit()
            finally:
                live_db.rollback()
                blocker.rollback()
                future.result(timeout=3)


@pytest.mark.integration
def test_live_does_not_restore_daily_facts_before_the_retained_archive_window(live_db, monkeypatch):
    with live_db.cursor() as cursor:
        cursor.execute("""INSERT INTO archive_import_runs(day,source_url,status,completed_at)
            VALUES ('2026-09-01','test','completed',now()) ON CONFLICT DO NOTHING""")
    live_db.commit()
    try:
        _feed(monkeypatch, "2026-08-08T12:00:00Z")
        live.main()
        with live_db.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM corp_system_daily WHERE corporation_id=299100001")
            assert cursor.fetchone() == (0,)
    finally:
        with live_db.cursor() as cursor:
            cursor.execute("DELETE FROM archive_import_runs WHERE day='2026-09-01' AND source_url='test'")
        live_db.commit()


def _assert_writer_waits_before_rows(db, write, probe_sql, probe_params, *, probe_returns_row=True):
    ready = Event()
    writer_pid = []

    def writer_work():
        with psycopg2.connect(os.environ["TEST_DATABASE_URL"]) as writer:
            writer_pid.append(writer.get_backend_pid())
            ready.set()
            write(writer)

    with psycopg2.connect(os.environ["TEST_DATABASE_URL"]) as blocker:
        with blocker.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", (HISTORY_HANDOFF_LOCK_ID,))
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(writer_work)
            try:
                assert ready.wait(timeout=3)
                deadline = time.monotonic() + 3
                with db.cursor() as cursor:
                    while True:
                        cursor.execute("SELECT %s = ANY(pg_blocking_pids(%s))", (blocker.get_backend_pid(), writer_pid[0]))
                        if cursor.fetchone()[0]:
                            break
                        assert not future.done(), "writer finished without waiting for handoff"
                        assert time.monotonic() < deadline, "writer did not wait for handoff"
                        time.sleep(0.01)
                    cursor.execute(probe_sql, probe_params)
                    if probe_returns_row:
                        assert cursor.fetchone() is not None
                db.commit()
            finally:
                db.rollback()
                blocker.rollback()
                future.result(timeout=3)


@pytest.mark.integration
@pytest.mark.parametrize("standalone_coverage", [False, True])
def test_archive_writers_wait_for_handoff_before_locking_rows(live_db, standalone_coverage):
    day = date(2035, 4, 1)
    with live_db.cursor() as cursor:
        cursor.execute("""INSERT INTO archive_import_runs(day,source_url,status)
            VALUES (%s,'late-live-test',%s)""", (day, 'completed' if standalone_coverage else 'failed'))
        cursor.execute("""INSERT INTO data_coverage_daily(solar_system_id,day,everef_imported)
            VALUES (31002599,%s,false)""", (day,))
    live_db.commit()
    try:
        if standalone_coverage:
            work = lambda writer: reconcile_archive_coverage(writer, days=(day,))
            probe = "SELECT everef_imported FROM data_coverage_daily WHERE solar_system_id=31002599 AND day=%s FOR UPDATE NOWAIT"
        else:
            work = lambda writer: mark_archive_completed(writer, day, "late-live-test")
            probe = "SELECT status FROM archive_import_runs WHERE day=%s FOR UPDATE NOWAIT"
        _assert_writer_waits_before_rows(live_db, work, probe, (day,))
        with live_db.cursor() as cursor:
            cursor.execute("SELECT everef_imported FROM data_coverage_daily WHERE solar_system_id=31002599 AND day=%s", (day,))
            assert cursor.fetchone() == (True,)
    finally:
        with live_db.cursor() as cursor:
            cursor.execute("DELETE FROM data_coverage_daily WHERE day=%s", (day,))
            cursor.execute("DELETE FROM archive_import_runs WHERE day=%s", (day,))
        live_db.commit()


@pytest.mark.integration
def test_ingest_waits_for_handoff_before_creating_missing_month_partitions(live_db):
    event = normalize({
        "killmail_id": 986410004, "killmail_hash": "missing-month-lock-test",
        "killmail_time": "2041-04-01T12:00:00Z", "solar_system_id": 31002599,
        "victim": {"ship_type_id": 587}, "attackers": [],
    }, {31002599})
    with live_db.cursor() as cursor:
        cursor.execute("SELECT to_regclass('killmails_2041_04')")
        assert cursor.fetchone() == (None,)
    live_db.commit()
    try:
        _assert_writer_waits_before_rows(
            live_db,
            lambda writer: ingest(writer, [event], "test", source_name="r2z2"),
            "LOCK TABLE killmails IN ACCESS SHARE MODE NOWAIT",
            None,
            probe_returns_row=False,
        )
        with live_db.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM killmails WHERE killmail_id=986410004")
            assert cursor.fetchone() == (1,)
    finally:
        with live_db.cursor() as cursor:
            for table in ("killmail_participants_2041_04", "killmails_2041_04",
                          "character_system_daily_2041_04", "corp_system_daily_2041_04"):
                cursor.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(sql.Identifier(table)))
        live_db.commit()


@pytest.mark.integration
def test_classification_writer_waits_for_handoff_before_locking_structure_rows(live_db):
    with live_db.cursor() as cursor:
        cursor.execute("""INSERT INTO eve_type_classifications
            (type_id,group_id,category_id,type_name,group_name,is_home_utility_signal,
             is_pod,is_ratting_ship,structure_tier,source_version)
            VALUES (987610001,1657,65,'Test Citadel','Citadel',false,false,false,
                    'medium_utility','late-live-test')""")
        cursor.execute("""INSERT INTO structure_loss_events
            (killmail_id,occurred_at,solar_system_id,owner_corporation_id,
             structure_type_id,structure_tier)
            VALUES (986410003,'2035-04-02T12:00:00Z',31002599,299100001,
                    987610001,'medium_utility')""")
    live_db.commit()
    classification = TypeClassification(987610001, 1657, 65, "Test Citadel", "Citadel",
                                        False, False, False, "high_residency")
    try:
        _assert_writer_waits_before_rows(
            live_db,
            lambda writer: upsert_type_classifications(writer, iter([classification]), source_version="late-live-test"),
            "SELECT structure_tier FROM structure_loss_events WHERE killmail_id=986410003 FOR UPDATE NOWAIT",
            None,
        )
        with live_db.cursor() as cursor:
            cursor.execute("SELECT structure_tier FROM structure_loss_events WHERE killmail_id=986410003")
            assert cursor.fetchone() == ("high_residency",)
    finally:
        with live_db.cursor() as cursor:
            cursor.execute("DELETE FROM structure_loss_events WHERE killmail_id=986410003")
            cursor.execute("DELETE FROM eve_type_classifications WHERE type_id=987610001")
        live_db.commit()
