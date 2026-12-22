"""Permanent records: jobs, interview times, candidates, appointments and calls.

This is Vaani's small CRM (the system where an agency keeps its contacts).
SQLite (one file) is used on your computer. Docker uses PostgreSQL. The code is the same.
"""

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import JSON, ForeignKey, create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from . import config


def now() -> datetime:
    """Current time in UTC. Everything is stored in UTC and shown in India time."""
    return datetime.now(UTC).replace(tzinfo=None)


def to_india_time(value: datetime) -> str:
    return value.replace(tzinfo=UTC).astimezone(config.TIMEZONE).strftime("%A %d %B %Y, %I:%M %p IST")


class Base(DeclarativeBase):
    pass


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(primary_key=True)
    title: Mapped[str]
    country: Mapped[str]
    search_words: Mapped[list] = mapped_column(JSON)
    requirements: Mapped[dict] = mapped_column(JSON)
    verified: Mapped[bool] = mapped_column(default=False)


class Slot(Base):
    __tablename__ = "slots"
    id: Mapped[int] = mapped_column(primary_key=True)
    starts_at: Mapped[datetime] = mapped_column(unique=True)
    is_booked: Mapped[bool] = mapped_column(default=False)


class Candidate(Base):
    __tablename__ = "candidates"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str | None]
    phone: Mapped[str | None] = mapped_column(index=True)
    qualification: Mapped[str | None]
    experience_years: Mapped[float | None]
    nursing_registration: Mapped[str | None]
    job_id: Mapped[str | None]
    language: Mapped[str | None]
    consent_at: Mapped[datetime]
    consent_words: Mapped[str]


class Appointment(Base):
    __tablename__ = "appointments"
    id: Mapped[int] = mapped_column(primary_key=True)
    slot_id: Mapped[int] = mapped_column(ForeignKey("slots.id"), unique=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidates.id"))
    job_id: Mapped[str | None]


class Call(Base):
    __tablename__ = "calls"
    id: Mapped[str] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(default=now)
    ended_at: Mapped[datetime | None]
    language: Mapped[str | None]
    # in_progress, waiting_for_human, with_human, callback_needed, finished
    status: Mapped[str] = mapped_column(default="in_progress")
    handoff_reason: Mapped[str | None]
    candidate_id: Mapped[int | None]
    summary: Mapped[str | None]
    transcript: Mapped[list | None] = mapped_column(JSON)
    reply_seconds: Mapped[list | None] = mapped_column(JSON)


def open_database(url: str | None = None) -> sessionmaker:
    """Connect, create missing tables, and add the sample jobs and interview times."""
    engine = create_engine(url or config.DATABASE_URL, pool_pre_ping=True)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    for prepare in (load_jobs, add_interview_times):
        try:
            prepare(sessions)
        except IntegrityError:
            pass  # another call added the same rows a moment ago
    return sessions


def load_jobs(sessions: sessionmaker) -> None:
    """Copy data/jobs.json into the database, so editing that file updates Vaani."""
    jobs = json.loads((config.ROOT / "data" / "jobs.json").read_text(encoding="utf-8"))
    with sessions.begin() as db:
        for job in jobs:
            db.merge(Job(**job))


def add_interview_times(sessions: sessionmaker, days: int = 5) -> None:
    """Offer 10:00, 11:30 and 15:00 India time on the next few working days."""
    day = datetime.now(config.TIMEZONE).replace(second=0, microsecond=0)
    with sessions.begin() as db:
        known = set(db.scalars(select(Slot.starts_at)))
        while days:
            day += timedelta(days=1)
            if day.weekday() >= 5:
                continue
            days -= 1
            for hour, minute in ((10, 0), (11, 30), (15, 0)):
                start = day.replace(hour=hour, minute=minute).astimezone(UTC).replace(tzinfo=None)
                if start not in known:
                    db.add(Slot(starts_at=start))
