import os
from datetime import date

import psycopg2
import pytest


@pytest.mark.integration
def test_zkill_completion_covers_quiet_systems_without_claiming_everef():
    from app.history.materialize import _everef_coverage
    from app.importers.r2z2 import mark_archive_completed, reconcile_archive_coverage

    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL required")
    day = date(2026, 7, 13)
    with psycopg2.connect(url) as db, db.cursor() as q:
        q.execute("SELECT solar_system_id FROM wormhole_systems LIMIT 1")
        row = q.fetchone()
        if row is None:
            q.execute("""INSERT INTO wormhole_systems
                (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
                VALUES (31000005,'Thera',11000001,false,true,true,'test','test','test')""")
            sid = 31000005
        else:
            sid = row[0]
        db.commit()
        mark_archive_completed(
            db,
            day,
            "https://r2z2.zkillboard.com/history/raw/20260713.json",
            coverage_source="zkill_history",
            source_total=0,
            index_digest="a" * 64,
        )
        reconcile_archive_coverage(db)
        q.execute(
            "SELECT everef_imported,zkill_reconciled FROM data_coverage_daily WHERE day=%s AND solar_system_id=%s",
            (day, sid),
        )
        assert q.fetchone() == (False, True)
        assert _everef_coverage(q, day, day)[sid] == 1
        q.execute(
            "SELECT coverage_source,source_total FROM archive_import_runs WHERE day=%s",
            (day,),
        )
        assert q.fetchone() == ("zkill_history", 0)
        q.execute("DELETE FROM data_coverage_daily WHERE day=%s", (day,))
        q.execute("DELETE FROM archive_import_runs WHERE day=%s", (day,))
        db.commit()
