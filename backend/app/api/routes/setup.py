from dataclasses import asdict
from fastapi import APIRouter, Response

from app.api.routes.systems import connect_database
from app.setup.catchup_status import load_database_catchup_status
from app.setup.status import load_setup_status

router = APIRouter()


@router.get("/setup-status")
def setup_status() -> dict:
    with connect_database() as connection:
        return asdict(load_setup_status(connection))


@router.get("/database-status")
def database_status(response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    with connect_database() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        return asdict(load_database_catchup_status(connection))
