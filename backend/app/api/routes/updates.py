"""User-accepted update approvals consumed by the resident updater agent."""

import re

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from app.api.routes.systems import connect_database

router = APIRouter()
TAG_PATTERN = re.compile(r"^v\d+\.\d+\.\d+(?:-[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*)?$")
ACTIVE_STATUSES = ("queued", "downloading", "applying")


class ApprovalRequest(BaseModel):
    tag: str


def _serialize(row: tuple) -> dict:
    return {
        "id": row[0],
        "tag": row[1],
        "status": row[2],
        "message": row[3],
        "requested_at": row[4].isoformat(),
        "updated_at": row[5].isoformat(),
    }


@router.post("/updates/approve", status_code=201)
def approve(approval: ApprovalRequest, response: Response) -> dict:
    """Record the tag the user accepted; the updater agent consumes it."""
    response.headers["Cache-Control"] = "no-store"
    if not TAG_PATTERN.fullmatch(approval.tag):
        raise HTTPException(status_code=422, detail="A semantic version tag such as v2.1.0 is required")
    with connect_database() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT status FROM update_requests ORDER BY id DESC LIMIT 1")
            latest = cursor.fetchone()
            if latest is not None and latest[0] in ACTIVE_STATUSES:
                raise HTTPException(status_code=409, detail="An update is already in progress")
            cursor.execute(
                """INSERT INTO update_requests (approved_tag, status)
                   VALUES (%s, 'queued')
                   RETURNING id, approved_tag, status, message, requested_at, updated_at""",
                (approval.tag,),
            )
            row = cursor.fetchone()
        connection.commit()
    return {"id": row[0], "tag": row[1], "status": row[2]}


@router.get("/updates/status")
def update_status(response: Response) -> dict:
    """The newest update request, or null when none was ever recorded."""
    response.headers["Cache-Control"] = "no-store"
    with connect_database() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT id, approved_tag, status, message, requested_at, updated_at
                   FROM update_requests ORDER BY id DESC LIMIT 1""")
            row = cursor.fetchone()
    return {"request": None if row is None else _serialize(row)}