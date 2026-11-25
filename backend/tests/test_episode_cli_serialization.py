"""Private dated checkpoint state must not break public JSON diagnostics."""
import json
from datetime import date

import pytest


@pytest.mark.parametrize("command", ["evaluate_residency", "verify_residency"])
def test_episode_cli_serializes_assessment_with_private_dated_state(monkeypatch,capsys,command):
    from importlib import import_module

    import psycopg2

    from app.history import ruleset_pointer
    from app.residency import episode_store
    from app.residency.episodes import CorporationAssessment

    class Connection:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def cursor(self): return self
        def execute(self,*args): pass
        def fetchone(self): return (31000001,)
        def set_session(self,**kwargs): pass

    result = CorporationAssessment(21000001,status="likely_moved_out",
        accepted_support={date(2026,1,23):"activity"},
        boundary_provenance={date(2026,1,23):("2025-11-20","2026-01-25",1)})
    monkeypatch.setattr(psycopg2,"connect",lambda *_:Connection())
    monkeypatch.setattr(episode_store,"load_assessments",lambda *a,**k:{31000001:{21000001:result}})
    monkeypatch.setattr(episode_store,"has_episode_projection",lambda *a:True)
    monkeypatch.setattr(ruleset_pointer,"resolve_ruleset_id",lambda *a:"test")
    monkeypatch.setenv("DATABASE_URL","test")
    monkeypatch.setattr("sys.argv",[command,"--system","J211908","--as-of","2026-11-25"])
    import_module("app.cli."+command).main()
    output=json.loads(capsys.readouterr().out)
    assert output["corporations"][0]["status"] == "likely_moved_out"
