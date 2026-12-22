"""Measure Vaani on Malayalam, English, Hindi and mixed speech.

    python -m vaani.bench language            free: does language detection work?
    python -m vaani.bench record              read the test sentences into your microphone
    python -m vaani.bench stt elevenlabs      speech recognition accuracy and delay (uses credits)
    python -m vaani.bench stt sarvam          the same test with another provider
    python -m vaani.bench brain               does Claude pick the right action and language? (uses credits)

The sentences are in data/benchmark.jsonl. Each one has:
    lang      the language mix
    keywords  things that must survive speech recognition. Spellings split by | all count
    tool      the action Vaani should take first. Empty means she should just reply
"""

import asyncio
import json
import re
import statistics
import sys
import time
import unicodedata
import uuid
import wave
from collections import defaultdict

from . import config
from .language import detect

RECORDINGS = config.ROOT / "data" / "recordings"
RESULTS = config.ROOT / "data" / "results"


def load() -> list[dict]:
    text = (config.ROOT / "data" / "benchmark.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def tidy(text: str) -> str:
    """Ignore punctuation and capital letters. Keep Malayalam and Hindi vowel signs."""
    text = unicodedata.normalize("NFC", text).lower().replace("\u200d", "").replace("\u200c", "")
    return " ".join(re.sub(r"[^\w\s\u0900-\u097F\u0D00-\u0D7F]", " ", text).split())


def error_rate(expected, heard) -> float:
    """Edits needed to turn what was heard into what was said, divided by its length."""
    row = list(range(len(heard) + 1))
    for i, want in enumerate(expected, 1):
        previous, row[0] = row[0], i
        for j, got in enumerate(heard, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (want != got))
    return row[-1] / max(len(expected), 1)


def keyword_score(keywords: list[str], heard: str) -> float:
    heard = tidy(heard)
    found = [any(tidy(spelling) in heard for spelling in word.split("|")) for word in keywords]
    return sum(found) / len(found) if found else 1.0


def report(name: str, rows: list[dict], measures: list[str]) -> None:
    groups = defaultdict(list)
    for row in rows:
        groups[row["lang"]].append(row)
    print(f"\n{'language':<10}{'count':>6}" + "".join(f"{m:>18}" for m in measures))
    for lang, items in sorted(groups.items()) + [("all", rows)]:
        cells = []
        for measure in measures:
            values = [item[measure] for item in items if item[measure] is not None]
            cells.append(f"{statistics.mean(values):>18.2f}" if values else f"{'-':>18}")
        print(f"{lang:<10}{len(items):>6}" + "".join(cells))
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nEvery row is saved in {path.relative_to(config.ROOT)}")


def bench_language() -> None:
    rows = []
    for item in load():
        got = detect(item["text"])
        rows.append({**item, "got": got, "correct": float(got == item["lang"])})
        if got != item["lang"]:
            print(f"Wrong: {item['id']} expected {item['lang']}, got {got}: {item['text']}")
    report("language", rows, ["correct"])


def record() -> None:
    import sounddevice

    RECORDINGS.mkdir(exist_ok=True)
    print("Speak naturally, the way you would on the phone. Press Ctrl+C to stop. You can continue later.")
    for item in load():
        path = RECORDINGS / f"{item['id']}.wav"
        if path.exists():
            continue
        input(f"\n{item['text']}\nPress Enter, then speak.")
        frames = []
        with sounddevice.InputStream(
            samplerate=16000, channels=1, dtype="int16", callback=lambda data, *_: frames.append(bytes(data))
        ):
            input("Recording. Press Enter when you finish.")
        with wave.open(str(path), "wb") as file:
            file.setnchannels(1)
            file.setsampwidth(2)
            file.setframerate(16000)
            file.writeframes(b"".join(frames))


async def bench_stt(provider: str) -> None:
    import aiohttp
    from livekit import rtc
    from livekit.agents import stt as speech

    from .voice_agent import make_ears

    items = [i for i in load() if (RECORDINGS / f"{i['id']}.wav").exists()]
    if not items:
        raise SystemExit("No recordings yet. Run: python -m vaani.bench record")
    config.STT_PROVIDER = provider
    rows = []
    async with aiohttp.ClientSession() as web:
        for item in items:
            stream = make_ears(web).stream()
            with wave.open(str(RECORDINGS / f"{item['id']}.wav")) as file:
                rate, audio = file.getframerate(), file.readframes(file.getnframes())
            finished_speaking = 0.0

            async def speak():
                nonlocal finished_speaking
                step = rate // 10  # samples in a tenth of a second
                for start in range(0, len(audio) // 2, step):
                    chunk = audio[start * 2 : (start + step) * 2]
                    stream.push_frame(rtc.AudioFrame(chunk, rate, 1, len(chunk) // 2))
                    await asyncio.sleep(0.1)  # real speed, like a live call
                finished_speaking = time.perf_counter()
                stream.end_input()

            sending = asyncio.create_task(speak())
            heard, delay = [], None
            try:
                async with asyncio.timeout(len(audio) / 2 / rate + 15):
                    async for event in stream:
                        if event.type == speech.SpeechEventType.FINAL_TRANSCRIPT and event.alternatives[0].text:
                            heard.append(event.alternatives[0].text)
                            if finished_speaking:
                                delay = time.perf_counter() - finished_speaking
            except TimeoutError:
                print(f"{item['id']}: no answer in time")
            sending.cancel()
            await stream.aclose()
            text = " ".join(heard)
            said, got = tidy(item["text"]), tidy(text)
            rows.append(
                {
                    **item,
                    "heard": text,
                    "letter_errors": error_rate(said, got),
                    "word_errors": error_rate(said.split(), got.split()),
                    "keywords_kept": keyword_score(item["keywords"], text),
                    "delay_seconds": delay,
                }
            )
            print(f"{item['id']}: {text}")
    report(f"stt-{provider}", rows, ["letter_errors", "word_errors", "keywords_kept", "delay_seconds"])


async def bench_brain() -> None:
    from langchain_core.messages import AIMessage, HumanMessage

    from .brain import build_graph, make_model
    from .chat import GREETING
    from .database import open_database
    from .memory import Memory
    from .receptionist import Receptionist

    model, rows = make_model(), []
    (config.ROOT / "bench.db").unlink(missing_ok=True)
    sessions = open_database(f"sqlite:///{(config.ROOT / 'bench.db').as_posix()}")
    for item in load():
        graph = build_graph(Receptionist(uuid.uuid4().hex[:12], sessions, Memory("")), model)
        turn = {"messages": [AIMessage(GREETING), HumanMessage(item["text"])]}
        started, first, reply, tools = time.perf_counter(), None, "", []
        async for kind, data in graph.astream(turn, stream_mode=["custom", "updates"]):
            if kind == "custom":
                first = first or time.perf_counter() - started
                reply += data
            elif "think" in data:
                tools += [call["name"] for call in data["think"]["messages"][0].tool_calls]
        # A Malayalam caller should get Malayalam back, with or without English words in it.
        answered_in = (detect(reply) or "").split("-")[0]
        rows.append(
            {
                **item,
                "reply": reply,
                "tools": tools,
                "right_action": float((tools[0] if tools else "") == item["tool"]),
                "right_language": float(answered_in == item["lang"].split("-")[0]),
                "first_words_s": first,
            }
        )
        print(f"{item['id']}: {tools or 'reply only'} | {reply}")
    report("brain", rows, ["right_action", "right_language", "first_words_s"])


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    match sys.argv[1:]:
        case ["language"]:
            bench_language()
        case ["record"]:
            record()
        case ["stt", ("elevenlabs" | "sarvam") as provider]:
            asyncio.run(bench_stt(provider))
        case ["brain"]:
            asyncio.run(bench_brain())
        case _:
            print(__doc__)
