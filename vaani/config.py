"""All settings in one place. Values come from the .env file."""

import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def setting(name: str, default: str = "") -> str:
    """Read a setting. An empty line in .env counts as 'not set'."""
    return os.getenv(name, "").strip() or default


def require(name: str) -> str:
    value = setting(name)
    if not value:
        raise SystemExit(f"{name} is missing. Open the .env file, add it, save, and run this again.")
    return value


MODEL = setting("VAANI_MODEL", "claude-opus-5-6")
EFFORT = setting("VAANI_EFFORT", "low")
STT_PROVIDER = setting("VAANI_STT", "elevenlabs").lower()
TTS_MODEL = setting("VAANI_TTS_MODEL", "eleven_v4_turbo")
AGENCY = setting("AGENCY_NAME", "Demo Recruitment")
DATABASE_URL = setting("DATABASE_URL", f"sqlite:///{(ROOT / 'vaani.db').as_posix()}")
REDIS_URL = setting("REDIS_URL")
HANDOFF_WAIT_SECONDS = int(setting("HANDOFF_WAIT_SECONDS", "45"))
MAX_CALL_MINUTES = int(setting("MAX_CALL_MINUTES", "10"))
TIMEZONE = ZoneInfo("Asia/Kolkata")
