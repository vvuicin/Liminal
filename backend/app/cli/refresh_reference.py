"""Check external wormhole reference sources without blocking the application."""
from __future__ import annotations

import logging

import psycopg2

from app.bootstrap.first_run import BootstrapSettings
from app.reference_data.refresh import refresh_anoik, refresh_ccp


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = BootstrapSettings.from_environment()
    with psycopg2.connect(settings.database_url) as connection:
        anoik_ok = refresh_anoik(connection, settings)
        ccp_ok = refresh_ccp(connection, settings)
    if not (anoik_ok and ccp_ok):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
