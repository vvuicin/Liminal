from dataclasses import asdict
from fastapi import APIRouter

from app.api.routes.systems import connect_database
from app.setup.status import load_setup_status

router = APIRouter()


@router.get("/setup-status")
def setup_status() -> dict:
    with connect_database() as connection:
        return asdict(load_setup_status(connection))
