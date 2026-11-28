"""Actual ingest/completion effects, with only source HTTP replaced."""

import io
import json
import os
from datetime import date
from pathlib import Path
from urllib.error import HTTPError, URLError
from uuid import uuid4

import psycopg2
import pytest
from alembic import command
from alembic.config import Config
from psycopg2 import sql
from sqlalchemy.engine import make_url

from app.cli import run_live_ingestion as live
from app.importers import zkill_history

DAY = date(2026, 7, 13)
INDEX = {"919300001": "a" * 40, "919300002": "b" * 40}


@pytest.fixture(scope="module")
def reconciliation_url():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL required")
    name = "liminal_reconcile_test_" + uuid4().hex
    isolated = make_url(url).set(database=name).render_as_string(hide_password=False)
    admin = psycopg2.connect(url)
    admin.autocommit = True
    try:
        with admin.cursor() as q:
            q.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("DATABASE_URL", isolated)
            cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            cfg.set_main_option("path_separator", "os")
            cfg.set_main_option(
                "script_location",
                str(Path(__file__).resolve().parents[1] / "migrations"),
            )
            command.upgrade(cfg, "head")
        yield isolated
    finally:
        with admin.cursor() as q:
            q.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
            )
        admin.close()


@pytest.fixture
def db(reconciliation_url):
    with psycopg2.connect(reconciliation_url) as c, c.cursor() as q:
        q.execute("""INSERT INTO wormhole_systems
            (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
             residency_inference_allowed,source_name,source_version,source_url)
            VALUES (31000005,'Thera',11000001,false,true,true,'test','test','test'),
                   (31000006,'J900006',11000001,true,false,true,'test','test','test')
            ON CONFLICT DO NOTHING""")
        c.commit()
        yield c
        q.execute("DELETE FROM data_coverage_daily")
        q.execute("DELETE FROM archive_import_runs")
        q.execute("DELETE FROM character_system_daily")
        q.execute("DELETE FROM corp_system_daily")
        q.execute("DELETE FROM killmail_participants")
        q.execute("DELETE FROM killmails")
        q.execute("DELETE FROM source_fact_revisions")
        q.execute(
            "UPDATE daily_reconciliation_state SET completed_through=NULL,last_success_at=NULL,retry_required=FALSE,source_totals='{}'"
        )
        c.commit()


class Response(io.BytesIO):
    headers = {}


def source(monkeypatch, *, broken=False):
    raw = {
        key: {
            "killmail_id": int(key),
            "killmail_time": "2026-07-13T00:00:00Z",
            "solar_system_id": 31000005 if key == "919300001" else 30000142,
            "victim": {
                "ship_type_id": 587,
                "corporation_id": 299300001,
                "character_id": 219300001,
            },
            "attackers": [],
        }
        for key in INDEX
    }
    if broken:
        raw.pop("919300002")

    def open_source(url, **kwargs):
        if "data.everef.net" in url:
            raise HTTPError(url, 404, "Not Found", {}, None)
        return Response(json.dumps(raw).encode())

    monkeypatch.setattr(live, "open_archive_with_rate_limit_retry", open_source)
    monkeypatch.setattr(
        zkill_history,
        "_get_json",
        lambda url: {"20260713": 2} if url.endswith("totals.json") else INDEX,
    )


def test_missing_everef_day_reconstructed_and_deduplicated(db, monkeypatch):
    source(monkeypatch)
    assert live.import_day(db, {31000005, 31000006}, DAY) == 1
    # Retry of an unchanged verified fallback reuses its completed raw import.
    assert live.import_day(db, {31000005, 31000006}, DAY) == 0
    with db.cursor() as q:
        q.execute("SELECT count(*) FROM killmails")
        assert q.fetchone()[0] == 1
        q.execute(
            "SELECT count(*) FROM data_coverage_daily WHERE day=%s AND zkill_reconciled AND NOT everef_imported",
            (DAY,),
        )
        assert q.fetchone()[0] == 2
        q.execute(
            "SELECT status,coverage_source,source_total FROM archive_import_runs WHERE day=%s",
            (DAY,),
        )
        assert q.fetchone() == ("completed", "zkill_history", 2)


def test_failed_refresh_preserves_verified_day_and_coverage(db, monkeypatch):
    source(monkeypatch)
    live.import_day(db, {31000005, 31000006}, DAY)
    source(monkeypatch, broken=True)
    monkeypatch.setattr(
        zkill_history,
        "_get_json",
        lambda url: (
            {"20260713": 3}
            if url.endswith("totals.json")
            else {**INDEX, "919300003": "c" * 40}
        ),
    )
    with pytest.raises(ValueError):
        live.import_day(db, {31000005, 31000006}, DAY)
    with db.cursor() as q:
        q.execute(
            "SELECT status,source_total,error IS NOT NULL FROM archive_import_runs WHERE day=%s", (DAY,)
        )
        assert q.fetchone() == ("completed", 2, True)
        q.execute(
            "SELECT count(*) FROM data_coverage_daily WHERE day=%s AND zkill_reconciled",
            (DAY,),
        )
        assert q.fetchone()[0] == 2


def test_partial_fallback_never_creates_coverage(db, monkeypatch):
    source(monkeypatch, broken=True)
    with pytest.raises(ValueError):
        live.import_day(db, {31000005, 31000006}, DAY)
    with db.cursor() as q:
        q.execute("SELECT count(*) FROM archive_import_runs WHERE status='completed'")
        assert q.fetchone()[0] == 0
        q.execute("SELECT count(*) FROM data_coverage_daily WHERE zkill_reconciled")
        assert q.fetchone()[0] == 0
        q.execute("SELECT count(*) FROM killmails")
        assert q.fetchone()[0] == 0


def test_one_everef_event_does_not_establish_completed_day(db):
    from app.activity.aggregates import aggregate_day
    from app.importers.everef import ingest, normalize

    event = normalize(
        {
            "killmail_id": 919300001,
            "killmail_hash": "a" * 40,
            "killmail_time": "2026-07-13T00:00:00Z",
            "solar_system_id": 31000005,
            "victim": {"ship_type_id": 587, "corporation_id": 299300001},
            "attackers": [],
        },
        {31000005},
    )
    ingest(db, [event], "test", source_name="everef")
    aggregate_day(db, DAY)
    with db.cursor() as q:
        q.execute(
            "SELECT everef_imported,zkill_reconciled FROM data_coverage_daily WHERE day=%s AND solar_system_id=31000005",
            (DAY,),
        )
        assert q.fetchone() == (False, False)


@pytest.mark.parametrize("totals_available", [True, False])
def test_catchup_advances_past_unavailable_old_day_and_persists_success(
    db, monkeypatch, totals_available
):
    import tarfile
    from app.history import daily_coverage

    missing = date(2026, 7, 13)
    available = date(2026, 7, 14)
    payload = {
        "killmail_id": 919300001,
        "killmail_hash": "a" * 40,
        "killmail_time": "2026-07-14T00:00:00Z",
        "solar_system_id": 31000005,
        "victim": {"ship_type_id": 587, "corporation_id": 299300001},
        "attackers": [],
    }
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:bz2") as tar:
        data = json.dumps(payload).encode()
        member = tarfile.TarInfo("killmail.json")
        member.size = len(data)
        tar.addfile(member, io.BytesIO(data))

    def transport(url, **kwargs):
        if "2026-07-14" in url:
            return Response(archive.getvalue())
        raise HTTPError(url, 404, "Not Found", {}, None)

    monkeypatch.setattr(live, "open_archive_with_rate_limit_retry", transport)

    def totals():
        if not totals_available:
            raise URLError("zKillboard temporarily unavailable")
        return {"20260714": 1}

    monkeypatch.setattr(daily_coverage, "history_totals", totals)
    refreshed = []
    monkeypatch.setattr(
        live,
        "refresh_history_after_archive_catchup",
        lambda db, as_of: refreshed.append(as_of),
    )
    assert (
        daily_coverage.reconcile_completed_days(
            db, {31000005, 31000006}, today=date(2026, 7, 15), lookback_days=2
        )
        == totals_available
    )
    assert refreshed == [date(2026, 7, 15)]
    with db.cursor() as q:
        q.execute("""SELECT catchup_started_at,catchup_processed,catchup_total
                     FROM daily_reconciliation_state WHERE singleton""")
        assert q.fetchone() == (None, 2, 2)
        q.execute(
            "SELECT completed_through,source_totals FROM daily_reconciliation_state WHERE singleton"
        )
        assert q.fetchone() == (available, {"20260714": 1} if totals_available else {})
        q.execute(
            "SELECT everef_imported,zkill_reconciled FROM data_coverage_daily WHERE day=%s AND solar_system_id=31000006",
            (available,),
        )
        assert q.fetchone() == (True, False)
        q.execute("SELECT status FROM archive_import_runs WHERE day=%s", (missing,))
        assert q.fetchone() == ("failed",)


def test_bad_old_file_does_not_block_newer_day_and_remains_retryable(db, monkeypatch):
    from app.history import daily_coverage
    from app.importers.r2z2 import mark_archive_completed

    monkeypatch.setattr(
        daily_coverage, "history_totals", lambda: {"20260713": 2, "20260714": 0}
    )

    def import_day(c, systems, day, **kwargs):
        if day == DAY:
            raise ValueError("truncated old raw history")
        mark_archive_completed(c, day, "test", source_total=0)
        return 0

    monkeypatch.setattr(live, "import_day", import_day)
    monkeypatch.setattr(
        live, "refresh_history_after_archive_catchup", lambda *args, **kwargs: None
    )
    assert not daily_coverage.reconcile_completed_days(
        db, {31000005, 31000006}, today=date(2026, 7, 15), lookback_days=2
    )
    with db.cursor() as q:
        q.execute(
            "SELECT completed_through,retry_required FROM daily_reconciliation_state WHERE singleton"
        )
        assert q.fetchone() == (date(2026, 7, 14), True)


def test_recent_scope_skips_prior_corrections_and_preserves_totals_baseline(db, monkeypatch):
    from app.history import daily_coverage
    from app.importers.r2z2 import mark_archive_completed

    old, yesterday = date(2026, 9, 1), date(2026, 11, 27)
    with db.cursor() as q:
        q.execute("""INSERT INTO archive_import_runs(day,source_url,status)
                     VALUES (%s,'test','completed'),(%s,'test','completed')""",
                  (old, date(2026, 11, 26)))
        q.execute("""UPDATE daily_reconciliation_state SET completed_through=%s,
                     source_totals=%s::jsonb WHERE singleton""",
                  (date(2026, 11, 25), json.dumps({"20260901": 100})))
    db.commit()
    monkeypatch.setattr(daily_coverage, "public_history_cutoff", lambda db: old)
    monkeypatch.setattr(daily_coverage, "history_totals", lambda: {"20260901": 101})
    monkeypatch.setattr(daily_coverage, "reconcile_archive_coverage", lambda db: None)
    monkeypatch.setattr(daily_coverage, "aggregate_day", lambda db, day: None)
    monkeypatch.setattr(live, "refresh_history_after_archive_catchup", lambda *a, **kw: None)
    imported = []

    def import_day(connection, systems, day, **kwargs):
        imported.append(day)
        mark_archive_completed(connection, day, "test", source_total=0)
        return 0

    monkeypatch.setattr(live, "import_day", import_day)
    assert daily_coverage.reconcile_completed_days(
        db, {31000005}, today=date(2026, 11, 28), scope="recent")
    assert imported == [yesterday]
    with db.cursor() as q:
        q.execute("""SELECT completed_through,source_totals,retry_required
                     FROM daily_reconciliation_state WHERE singleton""")
        assert q.fetchone() == (yesterday, {"20260901": 100}, False)


def test_historical_error_does_not_trigger_recent_retry(db, monkeypatch):
    from app.history import daily_coverage

    old, yesterday = date(2026, 9, 1), date(2026, 11, 27)
    with db.cursor() as q:
        q.execute("""INSERT INTO archive_import_runs(day,source_url,status)
                     VALUES (%s,'test','completed'),(%s,'test','completed')""",
                  (old, yesterday))
        q.execute("""UPDATE daily_reconciliation_state SET completed_through=%s,
                     source_totals=%s::jsonb WHERE singleton""",
                  (yesterday, json.dumps({"20260901": 100})))
    db.commit()
    monkeypatch.setattr(daily_coverage, "public_history_cutoff", lambda db: old)
    monkeypatch.setattr(daily_coverage, "history_totals", lambda: {"20260901": 101})
    monkeypatch.setattr(daily_coverage, "reconcile_archive_coverage", lambda db: None)
    monkeypatch.setattr(live, "refresh_history_after_archive_catchup", lambda *a, **kw: None)
    monkeypatch.setattr(daily_coverage, "aggregate_day", lambda db, day: None)

    def fail_old(connection, systems, day, **kwargs):
        if day == old:
            raise ValueError("damaged old archive")
        return 0

    monkeypatch.setattr(live, "import_day", fail_old)
    assert not daily_coverage.reconcile_completed_days(
        db, {31000005}, today=date(2026, 11, 28), scope="historical")
    with db.cursor() as q:
        q.execute("""SELECT completed_through,retry_required,historical_checked_on,
                            historical_finished_on
                     FROM daily_reconciliation_state WHERE singleton""")
        assert q.fetchone() == (yesterday, False, date(2026, 11, 28), None)


def test_unpublished_recent_day_does_not_refresh_history(db, monkeypatch):
    from app.history import daily_coverage

    monkeypatch.setattr(daily_coverage, "public_history_cutoff",
                        lambda db: date(2026, 7, 13))
    monkeypatch.setattr(daily_coverage, "history_totals", lambda: {})
    monkeypatch.setattr(daily_coverage, "reconcile_archive_coverage", lambda db: None)
    monkeypatch.setattr(live, "import_day", lambda *a, **kw: (_ for _ in ()).throw(
        HTTPError("test", 404, "unpublished", {}, None)))
    refreshed = []
    monkeypatch.setattr(live, "refresh_history_after_archive_catchup",
                        lambda *a, **kw: refreshed.append(True))
    assert not daily_coverage.reconcile_completed_days(
        db, {31000005}, today=date(2026, 7, 15),
        lookback_days=2, scope="recent")
    assert refreshed == []


def test_projection_writer_waits_before_loading_its_snapshot(
    db, reconciliation_url, monkeypatch
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from app.residency import episode_store

    entered = Event()

    def load(*args, **kwargs):
        entered.set()
        return {}

    monkeypatch.setattr(episode_store, "load_assessments", load)
    with db.cursor() as q:
        q.execute("SELECT pg_advisory_xact_lock(673913109,hashtext('lock-test'))")

    def refresh():
        with psycopg2.connect(reconciliation_url) as writer:
            episode_store.refresh_episode_projection(
                writer, as_of=DAY, ruleset_id="lock-test"
            )

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(refresh)
        try:
            assert not entered.wait(0.15), (
                "Writer read its snapshot before acquiring the projection lock"
            )
        finally:
            db.commit()
        pending.result(timeout=5)
    assert entered.is_set()


def test_real_post_catchup_refresh_prunes_the_active_projection(db):
    from app.importers.r2z2 import reconcile_archive_coverage
    with db.cursor() as q:
        q.execute("""INSERT INTO archive_import_runs(day,source_url,status)
          SELECT d::date,'test','completed' FROM generate_series(
            '2025-07-14'::date,'2026-07-13'::date,interval '1 day') d""")
    reconcile_archive_coverage(db)
    db.commit()
    live.refresh_history_after_archive_catchup(db,as_of=DAY)
    with db.cursor() as q:
        q.execute('SELECT count(*) FROM archive_import_runs WHERE status=\'completed\'')
        assert q.fetchone()[0]==365
