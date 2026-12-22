"""The website: a page for callers and a page for staff.

    python -m vaani.api    then open http://localhost:8000
"""

import secrets
import uuid
from contextlib import asynccontextmanager
from datetime import timedelta

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from livekit import api as livekit
from sqlalchemy import select

from . import config
from .database import Appointment, Call, Candidate, Slot, open_database, to_india_time
from .receptionist import erase_candidate

WEB = config.ROOT / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.sessions = open_database()
    yield


app = FastAPI(title="Vaani", lifespan=lifespan)


def staff_only(x_staff_key: str = Header("")) -> None:
    """Staff routes show personal details, so they need the password from .env."""
    expected = config.setting("STAFF_KEY")
    if not expected:
        raise HTTPException(503, "Set STAFF_KEY in the .env file first.")
    if not secrets.compare_digest(x_staff_key.encode(), expected.encode()):
        raise HTTPException(401, "Wrong staff password.")


def room_pass(room: str, identity: str, with_vaani: bool) -> dict:
    """Make a short-lived pass that lets one person into one call. The secret stays on the server."""
    url, key, secret = (config.setting(f"LIVEKIT_{name}") for name in ("URL", "API_KEY", "API_SECRET"))
    if not (url and key and secret):
        raise HTTPException(503, "Add the three LIVEKIT settings to the .env file first.")
    token = (
        livekit.AccessToken(key, secret)
        .with_identity(identity)
        .with_ttl(timedelta(minutes=config.MAX_CALL_MINUTES + 5))
        .with_grants(livekit.VideoGrants(room_join=True, room=room))
    )
    if with_vaani:
        # Tells LiveKit to bring Vaani into the room as soon as it opens.
        token = token.with_room_config(
            livekit.RoomConfiguration(agents=[livekit.RoomAgentDispatch(agent_name="vaani")])
        )
    return {"url": url, "token": token.to_jwt()}


@app.post("/api/calls")
def start_call() -> dict:
    call_id = uuid.uuid4().hex[:12]
    return room_pass(f"call-{call_id}", f"caller-{call_id}", with_vaani=True)


@app.get("/api/staff/calls", dependencies=[Depends(staff_only)])
def list_calls(request: Request) -> list[dict]:
    with request.app.state.sessions() as db:
        rows = db.execute(
            select(Call, Candidate, Slot)
            .outerjoin(Candidate, Call.candidate_id == Candidate.id)
            .outerjoin(Appointment, Appointment.candidate_id == Candidate.id)
            .outerjoin(Slot, Slot.id == Appointment.slot_id)
            .order_by(Call.started_at.desc())
            .limit(50)
        ).all()
    return [
        {
            "id": call.id,
            "started": to_india_time(call.started_at),
            "status": call.status,
            "language": call.language,
            "handoff_reason": call.handoff_reason,
            "summary": call.summary,
            "candidate": person
            and {
                "id": person.id,
                "name": person.name,
                "phone": person.phone,
                "qualification": person.qualification,
                "experience_years": person.experience_years,
                "job_id": person.job_id,
            },
            "interview": slot and to_india_time(slot.starts_at),
        }
        for call, person, slot in rows
    ]


@app.post("/api/staff/calls/{call_id}/join", dependencies=[Depends(staff_only)])
def join_call(call_id: str, request: Request) -> dict:
    with request.app.state.sessions() as db:
        call = db.get(Call, call_id)
    if not call or call.ended_at:
        raise HTTPException(404, "That call has ended.")
    return room_pass(f"call-{call_id}", f"staff-{uuid.uuid4().hex[:6]}", with_vaani=False)


@app.delete("/api/staff/candidates/{candidate_id}", dependencies=[Depends(staff_only)])
def forget_candidate(candidate_id: int, request: Request) -> dict:
    if not erase_candidate(request.app.state.sessions, candidate_id):
        raise HTTPException(404, "No such candidate.")
    return {"erased": True}


@app.get("/")
def caller_page() -> FileResponse:
    return FileResponse(WEB / "caller.html")


@app.get("/staff")
def staff_page() -> FileResponse:
    return FileResponse(WEB / "staff.html")


app.mount("/web", StaticFiles(directory=WEB), name="web")


if __name__ == "__main__":
    # 127.0.0.1 means only this computer can open the page. Docker sets WEB_HOST itself.
    uvicorn.run(app, host=config.setting("WEB_HOST", "127.0.0.1"), port=8000)
