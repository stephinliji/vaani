"""Short-term memory for a live call.

The database keeps permanent records. This keeps what is true right now: was consent
given, which time was offered. Redis holds it when REDIS_URL is set, so a restarted
program can still see the call. Otherwise it lives in this program's memory.
"""

import json
from dataclasses import asdict, dataclass, field

import redis

from . import config

ONE_HOUR = 3600


@dataclass
class CallState:
    call_id: str
    turn: int = 0  # how many times the caller has spoken
    last_words: str = ""
    language: str | None = None
    consent: str = "not_asked"  # not_asked, asked, yes, no
    consent_asked_turn: int = 0
    details: dict = field(default_factory=dict)
    job_id: str | None = None
    offered_slots: dict = field(default_factory=dict)  # slot id -> time in words
    proposed_slot: int | None = None
    proposed_turn: int = 0
    appointment: str | None = None
    candidate_id: int | None = None
    handoff_reason: str | None = None
    handoff_turn: int = 0


class Memory:
    def __init__(self, url: str | None = None):
        url = config.REDIS_URL if url is None else url
        self._redis = redis.Redis.from_url(url, decode_responses=True) if url else None
        self._local: dict[str, str] = {}

    def save(self, state: CallState) -> None:
        text = json.dumps(asdict(state), ensure_ascii=False)
        if self._redis:
            self._redis.set(f"vaani:call:{state.call_id}", text, ex=ONE_HOUR)
        else:
            self._local[state.call_id] = text

    def load(self, call_id: str) -> CallState:
        text = self._redis.get(f"vaani:call:{call_id}") if self._redis else self._local.get(call_id)
        return CallState(**json.loads(text)) if text else CallState(call_id)

    def forget(self, call_id: str) -> None:
        if self._redis:
            self._redis.delete(f"vaani:call:{call_id}")
        self._local.pop(call_id, None)
