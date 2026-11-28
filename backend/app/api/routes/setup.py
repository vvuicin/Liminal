from dataclasses import asdict
from fastapi import APIRouter

from app.api.routes.systems import connect_database
from app.setup.catchup_status import load_database_catchup_status
from app.setup.status import load_setup_status

router = APIRouter()


@router.get("/setup-status")
def setup_status() -> dict:
    with connect_database() as connection:
        return asdict(load_setup_status(connection))


@router.get("/database-status")
def database_status() -> dict:
    with connect_database() as connection:
        return asdict(load_database_catchup_status(connection))
