from app.bootstrap import first_run
from app.bootstrap.first_run import initial_intelligence_ready, parse_ccp_build_number


def test_parse_ccp_build_number_reads_sde_record():
    assert parse_ccp_build_number('{"_key":"sde","_value":3698585}\n') == "3698585"


def test_parse_ccp_build_number_reads_live_ccp_metadata_shape():
    assert parse_ccp_build_number('{"_key":"sde","buildNumber":3698585}\n') == "3698585"


def test_initial_intelligence_ready_rejects_missing_completion_record():
    class Cursor:
        def execute(self, *_args):
            pass

        def fetchone(self):
            return (False,)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    class Connection:
        def cursor(self):
            return Cursor()

        def commit(self):
            pass

    assert not initial_intelligence_ready(Connection(), 90)


def test_reference_bootstrap_uses_bundled_data_without_network(monkeypatch) -> None:
    class Cursor:
        def execute(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    class Connection:
        def cursor(self):
            return Cursor()

        def commit(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    imported = []
    monkeypatch.setattr(first_run.psycopg2, "connect", lambda *_args: Connection())
    monkeypatch.setattr(first_run, "ccp_foundation_ready", lambda *_args: False)
    monkeypatch.setattr(first_run, "_anoik_ready", lambda *_args: bool(imported))
    monkeypatch.setattr(first_run, "import_bundled_reference", lambda *_args: imported.append(True), raising=False)
    monkeypatch.setattr(first_run, "fetch_ccp_sde", lambda *_args: (_ for _ in ()).throw(AssertionError("network used")))
    monkeypatch.setattr(first_run, "fetch_anoik", lambda *_args: (_ for _ in ()).throw(AssertionError("network used")))
    result = first_run.bootstrap_database(first_run.BootstrapSettings("test"), reference_only=True)
    assert imported == [True]
    assert result.ccp_ready is True
    assert result.anoik_status == "available"


def test_reference_readiness_rejects_partial_type_catalog() -> None:
    answers = iter([(2604,), (True,), (1,)])

    class Cursor:
        def execute(self, *_args):
            pass

        def fetchone(self):
            return next(answers)

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    class Connection:
        def cursor(self):
            return Cursor()

    assert first_run.ccp_foundation_ready(Connection()) is False
