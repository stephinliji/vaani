"""Free, offline checks. Run them after every change: python -m pytest"""

import asyncio
import threading

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import func, select

from vaani import config
from vaani.brain import build_graph
from vaani.chat import DEMO_CALLER, demo_script
from vaani.database import Appointment, Call, Candidate, Slot, open_database
from vaani.language import detect
from vaani.memory import Memory
from vaani.receptionist import NotAllowed, Receptionist, erase_candidate
from vaani.scripted import ScriptedModel, last_tool_result


@pytest.fixture
def sessions(tmp_path):
    return open_database(f"sqlite:///{tmp_path / 'test.db'}")


@pytest.fixture
def desk(sessions):
    return Receptionist("call-1", sessions, Memory(""))


def count(sessions, table):
    with sessions() as db:
        return db.scalar(select(func.count()).select_from(table))


def agree(desk, turn=1):
    desk.caller_spoke(turn, "I want to apply")
    desk.ask_consent()
    desk.caller_spoke(turn + 1, "Yes, I agree")
    desk.record_consent(True)


def ready_to_book(desk):
    agree(desk)
    desk.save_details(name="Anu", phone="9847000000")
    desk.find_interview_times()
    slot = int(next(iter(desk.state.offered_slots)))
    desk.propose_interview(slot)
    return slot


async def play(desk, steps, caller_lines):
    model = ScriptedModel(steps)
    graph = build_graph(desk, model)
    messages, replies = [AIMessage("greeting")], []
    for line in caller_lines:
        messages.append(HumanMessage(line))
        spoken = "".join([p async for p in graph.astream({"messages": messages}, stream_mode="custom")])
        messages.append(AIMessage(spoken))
        replies.append(spoken)
    return model, replies


@pytest.mark.parametrize(
    "text, expected",
    [
        ("എനിക്ക് ജോലി വേണം", "ml"),
        ("എന്തൊക്കെ qualifications വേണം?", "ml-en"),
        ("I want to apply for a nursing job", "en"),
        ("मुझे नौकरी चाहिए", "hi"),
        ("मुझे interview book करना है", "hi-en"),
        ("enikku nursing joli venam", "ml-en"),
        ("What is the main requirement?", "en"),
        ("98470 00000", None),
    ],
)
def test_language(text, expected):
    assert detect(text) == expected


def test_whole_sample_call(desk, sessions):
    asyncio.run(play(desk, demo_script(desk), DEMO_CALLER))
    with sessions() as db:
        person = db.scalar(select(Candidate))
        assert (person.name, person.phone, person.experience_years) == ("Anu Thomas", "+919847000000", 3)
        assert person.consent_words == DEMO_CALLER[2]
    assert count(sessions, Appointment) == 1


def test_details_need_consent(desk, sessions):
    with pytest.raises(NotAllowed):
        desk.save_details(name="Anu")
    assert count(sessions, Candidate) == 0


def test_model_cannot_answer_its_own_consent_question(desk):
    desk.caller_spoke(1, "hello")
    desk.ask_consent()
    with pytest.raises(NotAllowed):
        desk.record_consent(True)


def test_booking_needs_a_yes_in_a_later_turn(desk, sessions):
    slot = ready_to_book(desk)
    with pytest.raises(NotAllowed):
        desk.confirm_interview(slot)
    desk.caller_spoke(3, "Yes")
    assert "Booked" in desk.confirm_interview(slot)
    assert "Already booked" in desk.confirm_interview(slot)
    assert count(sessions, Appointment) == 1


def test_two_callers_cannot_get_the_same_time(sessions):
    desks = [Receptionist(f"call-{n}", sessions, Memory("")) for n in range(2)]
    slots = [ready_to_book(d) for d in desks]
    assert slots[0] == slots[1]
    answers = []
    for d in desks:
        d.caller_spoke(3, "Yes")
    threads = [
        threading.Thread(target=lambda d=d, s=s: answers.append(d.confirm_interview(s))) for d, s in zip(desks, slots)
    ]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(a.split()[0] for a in answers) == ["Booked:", "Someone"]
    assert count(sessions, Appointment) == 1


def test_changing_your_mind_erases_everything(desk, sessions):
    slot = ready_to_book(desk)
    desk.caller_spoke(3, "Yes")
    desk.confirm_interview(slot)
    desk.record_consent(False)
    desk.finish([{"who": "Caller", "text": "secret"}], "secret", [])
    assert count(sessions, Candidate) == count(sessions, Appointment) == 0
    with sessions() as db:
        assert not db.get(Slot, slot).is_booked
        call = db.get(Call, "call-1")
        assert call.transcript is None and "secret" not in call.summary


def test_bad_phone_number(desk):
    agree(desk)
    with pytest.raises(NotAllowed):
        desk.save_details(phone="12345")


def test_blocked_tool_tells_the_model_why(desk):
    model, replies = asyncio.run(play(desk, [("save_details", {"name": "Anu"}), "Sorry."], ["hi"]))
    result = last_tool_result(model)
    assert result.status == "error" and "ask_consent" in result.content
    assert replies == ["Sorry. "]  # the tool result itself is never spoken


def test_transfer(desk, sessions):
    desk.caller_spoke(1, "I want a person")
    desk.transfer_to_human("asked for a person")
    desk.finish([], None, [])
    with sessions() as db:
        assert db.get(Call, "call-1").status == "callback_needed"


def test_staff_pages_need_the_password(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", f"sqlite:///{tmp_path / 'web.db'}")
    monkeypatch.setenv("STAFF_KEY", "right")
    from vaani.api import app

    with TestClient(app) as web:
        assert web.get("/").status_code == 200
        assert web.get("/api/staff/calls").status_code == 401
        assert web.delete("/api/staff/candidates/1", headers={"X-Staff-Key": "wrong"}).status_code == 401
        assert web.get("/api/staff/calls", headers={"X-Staff-Key": "right"}).json() == []


def test_voice_layer_runs_the_same_brain(desk):
    """LiveKit's own session, without audio: checks what would actually be spoken."""
    from livekit.agents import Agent

    from vaani.voice_agent import make_session

    model = ScriptedModel([("search_jobs", {"role": "nurse", "country": "Kuwait"}), "BSc Nursing or GNM."])

    async def call():
        async with make_session(build_graph(desk, model), vad=None) as session:
            await session.start(Agent(instructions=""))
            await session.run(user_input="What do I need for nursing in Kuwait?")
            return [m.raw_text_content for m in session.history.messages()]

    spoken = asyncio.run(call())
    assert spoken[-1].strip() == "One moment, let me check. BSc Nursing or GNM."
    assert desk.state.job_id == "KW-NURSE"


def test_erase_unknown_candidate(sessions):
    assert erase_candidate(sessions, 99) is False
