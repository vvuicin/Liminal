from app.bootstrap.first_run import parse_ccp_build_number


def test_parse_ccp_build_number_reads_sde_record():
    assert parse_ccp_build_number('{"_key":"sde","_value":3698585}\n') == "3698585"


def test_parse_ccp_build_number_reads_live_ccp_metadata_shape():
    assert parse_ccp_build_number('{"_key":"sde","buildNumber":3698585}\n') == "3698585"
