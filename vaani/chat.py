"""Talk to Vaani by typing.

    python -m vaani.chat          type to the real AI (needs ANTHROPIC_API_KEY)
    python -m vaani.chat --demo   watch a scripted sample call (needs no keys)
"""

import asyncio
import sys
import time
import uuid

from langchain_core.messages import AIMessage, HumanMessage

from .brain import build_graph, make_model, summarise
from .database import open_database
from .memory import Memory
from .receptionist import Receptionist
from .scripted import ScriptedModel

GREETING = "നമസ്കാരം! ഞാൻ വാണി, ഒരു AI assistant ആണ്. എങ്ങനെ സഹായിക്കാം?"

DEMO_CALLER = [
    "എനിക്ക് കുവൈറ്റിൽ നഴ്സിംഗ് ജോലിക്ക് അപേക്ഷിക്കണം. എന്തൊക്കെ qualifications വേണം?",
    "അതെ, എനിക്ക് apply ചെയ്യണം.",
    "അതെ, സമ്മതമാണ്.",
    "BSc Nursing ആണ്, മൂന്ന് വർഷം experience ഉണ്ട്.",
    "എന്റെ പേര് അനു തോമസ്. നമ്പർ 98470 00000.",
    "ആദ്യത്തെ സമയം മതി.",
    "അതെ, confirm ചെയ്തോളൂ.",
]


def demo_script(receptionist: Receptionist) -> list:
    def first_slot() -> dict:
        return {"slot_id": int(next(iter(receptionist.state.offered_slots)))}

    return [
        ("search_jobs", {"role": "nurse", "country": "Kuwait"}),
        "BSc Nursing അല്ലെങ്കിൽ GNM, പിന്നെ രണ്ട് വർഷത്തെ hospital experience വേണം. Final requirements "
        "recruiter confirm ചെയ്യും. നിങ്ങൾക്ക് apply ചെയ്യണോ?",
        ("ask_consent", {}),
        "നിങ്ങളുടെ പേര്, ഫോൺ നമ്പർ, യോഗ്യത എന്നിവയും ഈ സംഭാഷണത്തിന്റെ എഴുത്തുരൂപവും റിക്രൂട്ട്മെന്റ് "
        "ആവശ്യത്തിന് സൂക്ഷിക്കട്ടെ? സമ്മതമാണോ?",
        ("record_consent", {"agreed": True}),
        "നന്ദി. നിങ്ങളുടെ qualification എന്താണ്? എത്ര വർഷം experience ഉണ്ട്?",
        ("save_details", {"qualification": "BSc Nursing", "experience_years": 3, "job_id": "KW-NURSE"}),
        "നല്ലത്. നിങ്ങളുടെ പേരും ഫോൺ നമ്പറും പറയാമോ?",
        ("save_details", {"name": "Anu Thomas", "phone": "98470 00000"}),
        ("find_interview_times", {}),
        "Interview-ന് രാവിലെ പത്ത് മണിയോ പതിനൊന്നരയോ സൗകര്യമാണോ?",
        ("propose_interview", first_slot),
        "രാവിലെ പത്ത് മണിക്ക് interview book ചെയ്യട്ടെ?",
        ("confirm_interview", first_slot),
        "Interview book ചെയ്തു. Recruiter നിങ്ങളെ വിളിക്കും. വേറെ എന്തെങ്കിലും അറിയണോ?",
    ]


async def main(demo: bool) -> None:
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdin.reconfigure(encoding="utf-8")
    # The demo uses a throwaway database, so it never fills your real one.
    sessions = open_database("sqlite:///file:demo?mode=memory&cache=shared&uri=true" if demo else None)
    keep_open = sessions()
    keep_open.connection()
    receptionist = Receptionist(uuid.uuid4().hex[:12], sessions, Memory("" if demo else None))
    model = ScriptedModel(demo_script(receptionist)) if demo else make_model()
    graph = build_graph(receptionist, model)

    if demo:
        print("SCRIPTED DEMO: the replies are pre-written. The tools, rules and database are real.\n")
    else:
        print("Type to Vaani in Malayalam, English or Hindi. Press Enter on an empty line to end.\n")
    print(f"Vaani:  {GREETING}")
    messages = [AIMessage(GREETING)]
    transcript = [{"who": "Vaani", "text": GREETING}]
    waits = []
    caller_lines = iter(DEMO_CALLER)

    while True:
        if demo:
            words = next(caller_lines, "")
            print(f"Caller: {words}" if words else "")
        else:
            words = (await asyncio.to_thread(input, "You:    ")).strip()
        if not words:
            break
        messages.append(HumanMessage(words))
        transcript.append({"who": "Caller", "text": words})
        started, first_words_after, reply = time.perf_counter(), None, ""
        print("Vaani:  ", end="", flush=True)
        async for piece in graph.astream({"messages": messages}, stream_mode="custom"):
            first_words_after = first_words_after or time.perf_counter() - started
            reply += piece
            print(piece, end="", flush=True)
        print("" if demo else f"\n        [first words after {first_words_after:.1f} seconds]")
        waits.append(round(first_words_after, 2))
        messages.append(AIMessage(reply))
        transcript.append({"who": "Vaani", "text": reply.strip()})

    summary = None if demo else await summarise(model, transcript)
    print("Saved call summary:")
    print(receptionist.finish(transcript, summary, waits))
    keep_open.close()


if __name__ == "__main__":
    asyncio.run(main(demo="--demo" in sys.argv))
