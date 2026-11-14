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

    assert not initial_intelligence_ready(Connection(), 90)
