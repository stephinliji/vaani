# Vaani

Vaani is an AI phone receptionist for a recruitment agency. She talks in Malayalam, English and Hindi, and follows callers who mix languages. She looks up job requirements, asks permission before saving details, books interviews, writes a summary, and passes the call to a person when needed.

> **Demo project.** The jobs and requirements in `data/jobs.json` are made-up samples, not real vacancies or official rules. Real AI voices have not been tested yet.

Go one step at a time. Each step works by itself, so you always know which part has a problem.

## Before you start

Install these on Windows:

1. [Python 3.13](https://www.python.org/downloads/). Tick **Add python.exe to PATH** in the installer.
2. [VS Code](https://code.visualstudio.com/).

Then in VS Code choose **File > Open Folder** and pick this `vaani` folder. On a PC with OneDrive there can be two Documents folders. If you don't see `vaani`, look in `C:\Users\<your name>\Documents`. If VS Code asks whether you trust the folder, look through it, then choose yes. If it offers to install the recommended extensions, accept.

### Quickest first run: two clicks

This needs Microsoft's **Python** extension for VS Code.

1. Open `setup_project.py` and press the play button at the top right. Wait for `Ready`.
2. Open `run_demo.py` and press play again. It worked if the last line says `Everything works.`

That covers steps 1 and 2 below, plus the tests.

### Add the run buttons (optional, once)

The buttons live in a folder called `.vscode`. If you cannot see it in the file list, extract `vaani-vscode-buttons.zip` into this `vaani` folder, so that `.vscode` sits next to `README.md`.

After that, every step below is a **task**, which is a saved command. Choose **Terminal > Run Task** and pick its name. If VS Code asks about scanning the output, choose **Continue without scanning**.

### Or type the commands

Without the buttons, choose **Terminal > New Terminal** and type the command for the step. It does the same thing.

| Step | Command |
|---|---|
| 1. Set up | `py -3.13 setup_project.py` |
| 2. Sample call | `.venv\Scripts\python -m vaani.chat --demo` |
| 3. Type to Vaani | `.venv\Scripts\python -m vaani.chat` |
| 4. Microphone | `.venv\Scripts\python -m vaani.voice_agent console` |
| 5a. Website | `.venv\Scripts\python -m vaani.api` |
| 5b. Voice worker (second terminal) | `.venv\Scripts\python -m vaani.voice_agent dev` |
| Tests | `.venv\Scripts\python -m pytest` |
| Benchmarks | `.venv\Scripts\python -m vaani.bench` (lists them) |

## The steps

### 1. Set up Vaani
Run **1. Set up Vaani**. It takes a few minutes.

It worked if you see `Ready`, and the file list shows `.venv` (the libraries) and `.env` (your private keys).

### 2. Watch the sample call (free, no keys)
Run **2. Watch the sample call (no keys)**.

It worked if the last line says `Consent: yes. Interview: ... 10:00 AM IST`. Vaani's sentences here are pre-written. The job lookup, permission check, database and booking are real.

### 3. Type to Vaani (needs a Claude key, costs a little)
1. Create a key at [platform.claude.com](https://platform.claude.com/). An **API key** is a password that lets a program use a service and bills your account. Set a small spending limit there first.
2. Open `.env`, paste it after `ANTHROPIC_API_KEY=`, and save.
3. Run **3. Type to Vaani** and try: `എനിക്ക് കുവൈറ്റിൽ നഴ്സിംഗ് ജോലിക്ക് അപേക്ഷിക്കണം. എന്തൊക്കെ qualifications വേണം?`

It worked if she answers in Malayalam with the requirements in `data/jobs.json`. After each reply you see how long the first words took.

If Malayalam letters look broken in the terminal, change its font to **Nirmala UI** in VS Code settings (`terminal.integrated.fontFamily`). It affects only the display.

### 4. Talk to Vaani (needs an ElevenLabs key, uses credits)
1. Create a key at [elevenlabs.io](https://elevenlabs.io/app/settings/api-keys) with access to Text to Speech and Speech to Text. Paste it after `ELEVEN_API_KEY=`.
2. Paste a voice ID after `ELEVEN_VOICE_ID=`. To start, try `RecRbb3lLQqml8cViMtz` (Divi R, a Malayalam helpline voice). It is a Voice Library voice, and your ElevenLabs plan may not allow those through the API. If it is refused, use a voice from your own account.
3. Wear headphones, so Vaani does not hear herself. Run **4. Talk to Vaani with your microphone**. Press Ctrl+C to end.

Now interrupt her in the middle of a sentence. She should stop and listen. This is called **barge-in**.

### 5. Call from a web page, and hand over to a person (needs a LiveKit account)
1. Create a project at [cloud.livekit.io](https://cloud.livekit.io/). Copy its URL, API key and API secret into `.env`.
2. Make up a long password and put it after `STAFF_KEY=`.
3. Run **5. Website and voice worker**. Wait until the voice worker says `registered worker`.
4. Open <http://localhost:8000> and start a call.
5. Open <http://localhost:8000/staff> in another window and enter your staff password. Ask Vaani for a real person, then press **Join call**. Vaani goes quiet and you are talking to the caller.

### 6. Run everything in Docker (optional)
Docker runs each part in its own sealed box, the way a server would. This step swaps the simple `vaani.db` file for PostgreSQL and adds Redis. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/), stop the tasks from step 5, then type in the VS Code terminal:

```
docker compose up --build
```

## How it works

```
caller's voice
   | WebRTC (LiveKit)            carries live audio with little delay
   v
speech to text                   ElevenLabs Scribe v3 Live, or Sarvam
   v
brain (LangGraph + Claude) <---> tools: jobs, consent, details, booking, transfer
   v                               |
text to speech (ElevenLabs)        +--> PostgreSQL (permanent) and Redis (this call)
   v
caller hears the reply
```

| File | What it does |
|---|---|
| `vaani/brain.py` | The instructions for Claude and the think, act, reply loop. **Start reading here.** |
| `vaani/receptionist.py` | The tools, and the rules that a model cannot break |
| `vaani/voice_agent.py` | Live audio, interruptions, handoff |
| `vaani/language.py` | Detects Malayalam, English, Hindi and mixtures |
| `vaani/database.py`, `memory.py` | Permanent records, and memory for the live call |
| `vaani/api.py`, `web/` | Caller page and staff page |
| `vaani/bench.py`, `data/benchmark.jsonl` | The benchmark |
| `tests/` | Free checks. Run the **Tests** task after every change |

Four choices worth understanding:

- **Rules are in code, not only in the prompt.** A booking needs a caller reply after the time was offered. Claude cannot offer and confirm in one go. Claude still judges whether that reply meant yes, so test unclear answers.
- **Vaani waits until the caller has finished before thinking.** LiveKit can start earlier, which is faster, but a half-heard "yes" could then book an interview.
- **She detects the end of speech by silence.** LiveKit's smarter detector does not list Malayalam. If she cuts callers off, raise `min_delay` in `voice_agent.py`. If she feels slow, lower it.
- **The voice model must support Malayalam.** ElevenLabs Flash v2.5 does not. That is why the setting is `eleven_v4_turbo`.

## The benchmark

A benchmark is the same test repeated, so you can compare numbers instead of impressions.

1. **Read the 24 sentences** in `data/benchmark.jsonl` and correct any Malayalam or Hindi that does not sound natural.
2. Run **Benchmark: record sentences**. Better still, collect recordings from several people with their permission: different districts, ages and phones.
3. Run the two **speech recognition** benchmarks and compare the providers.
4. Run **Benchmark: Claude's decisions**.

How to read the numbers:

- **letter_errors** and **word_errors**: lower is better. Malayalam joins words together, so one wrong letter makes a whole long word count as wrong. Trust letter errors more.
- **keywords_kept**: higher is better. This matters most: did "Kuwait", "GNM" and "visa" survive? It accepts either script, such as nursing or നഴ്സിംഗ്.
- **delay_seconds**: the time from the end of speech to the final text.
- **right_action** and **right_language**: did Claude choose the expected tool and answer in the caller's language?

The language detection test scores 24 out of 24, but the word lists and the sentences were written together. That shows the code works. It does not show how it does with real callers.

## Before real callers use it

This is a working first version, not a finished service.

- **Replace the job data.** Everything in `data/jobs.json` is a sample. Check each requirement with the employer, then set `verified` to `true`.
- **Check whether your agency may recruit nurses for Kuwait.** [The Indian Embassy in Kuwait](https://indembkwt.gov.in/comprehensive-advisory.php) said in 2016 that nurses may be recruited only through listed state-run agencies such as NORKA Roots and ODEPC. Confirm the current rule with them.
- **Get advice on privacy law.** Vaani asks before saving, and staff can erase a person. You also need a privacy notice, a time limit for keeping records, and a check of what each voice and AI provider keeps. The default Claude model requires 30-day data retention.
- **Protect the website.** It opens only on your own computer. Before putting it online, add HTTPS, separate staff accounts, and a limit on calls, because every call costs you money.
- **Connect a phone number.** Calls currently come from the web page. LiveKit connects phone lines through a system called SIP.

## If something goes wrong

| What you see | What to do |
|---|---|
| `py` is not recognized | Install Python again and tick **Add python.exe to PATH**, then restart VS Code |
| `... is missing. Open the .env file` | Add that key and save the file |
| `401` or `authentication` | The key was copied wrongly, or lacks permission. Make a new one |
| "Vaani did not answer" on the web page | The voice worker is not running, or has not said `registered worker` yet |
| She stops when nobody interrupts | Use headphones. Background voices count as interruptions |
| Something else | Run **Tests**. If they pass, the problem is a key, the network or a provider |

Never share `.env` or paste your keys into a chat. If a key leaks, delete it on the provider's website and make a new one.
