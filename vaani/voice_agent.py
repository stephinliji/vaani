"""The live voice layer: hears the caller, runs the brain, speaks the reply.

    python -m vaani.voice_agent console   talk using your own microphone (no LiveKit account)
    python -m vaani.voice_agent dev       answer calls from the web page (needs LiveKit keys)

LiveKit carries the audio over WebRTC, the same technology video calls use.
"""

import asyncio
import logging
import sys
import uuid

from livekit import rtc
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, cli, room_io
from livekit.plugins import elevenlabs, langchain, sarvam, silero

from . import config
from .brain import build_graph, make_model, summarise
from .database import open_database
from .memory import Memory
from .receptionist import Receptionist

log = logging.getLogger("vaani")

GREETING = (
    f"നമസ്കാരം, {config.AGENCY}-ലേക്ക് സ്വാഗതം. ഞാൻ വാണി, ഒരു AI assistant ആണ്. "
    "മലയാളത്തിലോ English-ലോ हिंदी-യിലോ സംസാരിക്കാം. എങ്ങനെ സഹായിക്കാം?"
)
NOBODY_FREE = {
    "ml": "ക്ഷമിക്കണം, ഇപ്പോൾ ആരും free അല്ല. ഞങ്ങളുടെ team ഇത് നോക്കും. അതുവരെ ഞാൻ സഹായിക്കട്ടെ?",
    "hi": "माफ़ कीजिए, अभी कोई उपलब्ध नहीं है। हमारी टीम इसे देखेगी। तब तक मैं मदद करूँ?",
    "en": "Sorry, nobody is free right now. Our team will follow this up. Can I help with anything meanwhile?",
}
TIME_UP = {
    "ml": "ക്ഷമിക്കണം, ഈ call-ന്റെ സമയം കഴിഞ്ഞു. വിളിച്ചതിന് നന്ദി.",
    "hi": "माफ़ कीजिए, इस कॉल का समय पूरा हो गया है। कॉल करने के लिए धन्यवाद।",
    "en": "Sorry, this call has reached its time limit. Thank you for calling.",
}

# Allow a minute after hanging up to write the summary.
server = AgentServer(shutdown_process_timeout=60)


def make_ears(web=None):
    """Speech to text. Both choices stream, so words arrive while the caller is speaking."""
    if config.STT_PROVIDER == "sarvam":
        config.require("SARVAM_API_KEY")
        # codemix keeps English words in English letters inside a Malayalam sentence.
        return sarvam.STTRealtime(model="saaras:v4", language="auto", mode="codemix", http_session=web)
    # multilang_mode follows a switch of language in the middle of a sentence.
    return elevenlabs.STT(
        api_key=config.require("ELEVEN_API_KEY"), model="scribe_v3_live", multilang_mode=True, http_session=web
    )


def make_voice():
    """Text to speech. Check that a model supports Malayalam before changing it: Flash v2.5 does not."""
    return elevenlabs.TTS(
        api_key=config.require("ELEVEN_API_KEY"),
        voice_id=config.require("ELEVEN_VOICE_ID"),
        model=config.TTS_MODEL,
    )


def make_session(graph, **parts) -> AgentSession:
    return AgentSession(
        llm=langchain.LLMAdapter(graph, stream_mode="custom"),
        turn_handling={
            # LiveKit's smarter turn detector does not list Malayalam, so we listen for silence.
            "turn_detection": "vad",
            # Lower min_delay = faster replies, but Vaani may cut in when a caller pauses to think.
            "endpointing": {"min_delay": 0.6, "max_delay": 3.0},
            # Barge-in: half a second of caller speech stops Vaani. A cough does not:
            # if no words follow, she carries on where she stopped.
            "interruption": {"mode": "vad", "min_duration": 0.5, "resume_false_interruption": True},
            # Off on purpose. It would run the brain on half-finished sentences, and our
            # tools change real records, so a half-heard "yes" could book an interview.
            "preemptive_generation": {"enabled": False},
        },
        **parts,
    )


class LiveCall:
    """Everything around the conversation: greeting, human handoff, time limit, saving."""

    def __init__(self, receptionist: Receptionist, session: AgentSession, model):
        self.receptionist = receptionist
        self.session = session
        self.model = model
        self.reply_seconds: list[float] = []
        self.human_joined = asyncio.Event()
        self._handoff: asyncio.Task | None = None
        self._handled_turn = 0
        session.on("conversation_item_added", self._on_message)
        session.on("agent_state_changed", self._on_agent_state)

    def _say(self, words: dict) -> None:
        self.session.say(words[(self.receptionist.state.language or "en").split("-")[0]])

    def _on_message(self, event) -> None:
        seconds = (getattr(event.item, "metrics", None) or {}).get("e2e_latency")
        if seconds:
            self.reply_seconds.append(round(seconds, 2))
            log.info("Vaani replied after %.2f seconds", seconds)

    def _on_agent_state(self, event) -> None:
        """Once Vaani has finished saying "connecting you", start waiting for a person."""
        turn = self.receptionist.state.handoff_turn
        if event.new_state == "listening" and turn > self._handled_turn and not self.human_joined.is_set():
            self._handled_turn = turn
            self._handoff = asyncio.create_task(self._wait_for_human())

    async def _wait_for_human(self) -> None:
        self.session.input.set_audio_enabled(False)
        try:
            await asyncio.wait_for(self.human_joined.wait(), config.HANDOFF_WAIT_SECONDS)
        except TimeoutError:
            self.receptionist.set_status("callback_needed")
            self.session.input.set_audio_enabled(True)
            self._say(NOBODY_FREE)

    async def human_took_over(self) -> None:
        """A recruiter is in the call. Vaani stops listening and speaking."""
        self.human_joined.set()
        self.receptionist.set_status("with_human")
        self.session.input.set_audio_enabled(False)
        await self.session.interrupt()
        self.session.output.set_audio_enabled(False)

    async def time_limit(self) -> None:
        await asyncio.sleep(config.MAX_CALL_MINUTES * 60)
        if not self.human_joined.is_set():
            self._say(TIME_UP)
            self.session.shutdown(drain=True)

    async def save(self) -> None:
        if self._handoff:
            self._handoff.cancel()
        transcript = [
            {"who": "Caller" if m.role == "user" else "Vaani", "text": m.raw_text_content}
            for m in self.session.history.messages()
            if m.role in ("user", "assistant") and m.raw_text_content
        ]
        agreed = self.receptionist.state.consent == "yes"
        summary = await summarise(self.model, transcript) if agreed else None
        await asyncio.to_thread(self.receptionist.finish, transcript, summary, self.reply_seconds)
        log.info("Call saved")


@server.rtc_session(agent_name="vaani")
async def answer_call(ctx: JobContext) -> None:
    room = ctx.room.name
    call_id = room.removeprefix("call-") if room.startswith("call-") else uuid.uuid4().hex[:12]
    receptionist = await asyncio.to_thread(lambda: Receptionist(call_id, open_database(), Memory()))
    model = make_model()
    session = make_session(build_graph(receptionist, model), stt=make_ears(), tts=make_voice(), vad=silero.VAD.load())
    call = LiveCall(receptionist, session, model)
    ctx.add_shutdown_callback(call.save)

    @ctx.room.on("participant_connected")
    def someone_joined(person: rtc.RemoteParticipant) -> None:
        if person.identity.startswith("staff-"):
            call.takeover = asyncio.create_task(call.human_took_over())

    await ctx.connect()
    # Listen to the caller only, never to a recruiter who joins later.
    await session.start(
        Agent(instructions=""),
        room=ctx.room,
        room_options=room_io.RoomOptions(participant_identity=f"caller-{call_id}", delete_room_on_close=True),
    )
    session.say(GREETING)
    call.timer = asyncio.create_task(call.time_limit())


if __name__ == "__main__":
    # Check the keys now, so a missing one gives a clear message instead of a long error.
    make_model(), make_ears(), make_voice()
    if "console" not in sys.argv:
        [config.require(f"LIVEKIT_{name}") for name in ("URL", "API_KEY", "API_SECRET")]
    cli.run_app(server)
