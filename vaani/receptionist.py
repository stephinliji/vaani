"""The actions Vaani can take during a call. The AI model calls these as tools.

The safety rules live here in ordinary code, not only in the prompt. A model can
misread a prompt, but it cannot get past an "if" statement:
  * no personal details are saved before the caller agrees
  * no interview is booked until the caller has answered a specific offered time
"""

import json
import re

from sqlalchemy import delete, select, update
from sqlalchemy.orm import sessionmaker

from .database import Appointment, Call, Candidate, Job, Slot, now, to_india_time
from .language import detect
from .memory import CallState, Memory

CONSENT_QUESTION = {
    "ml": "നിങ്ങളുടെ പേര്, ഫോൺ നമ്പർ, യോഗ്യത എന്നിവയും ഈ സംഭാഷണത്തിന്റെ എഴുത്തുരൂപവും റിക്രൂട്ട്മെന്റ് ആവശ്യത്തിന് "
    "സൂക്ഷിക്കട്ടെ? സമ്മതമാണോ?",
    "hi": "क्या मैं भर्ती के लिए आपका नाम, फ़ोन नंबर, योग्यता और इस बातचीत का लिखित रिकॉर्ड रख सकती हूँ? "
    "क्या आप सहमत हैं?",
    "en": "May I save your name, phone number, qualifications and a written record of this call, for recruitment? "
    "Do you agree?",
}


class NotAllowed(Exception):
    """A rule stopped the action. The message tells the model what to do instead."""


class Receptionist:
    def __init__(self, call_id: str, sessions: sessionmaker, memory: Memory):
        self.sessions = sessions
        self.memory = memory
        self.state: CallState = memory.load(call_id)
        with sessions.begin() as db:
            if not db.get(Call, call_id):
                db.add(Call(id=call_id))

    # ---- called by our code, not by the model ----

    def caller_spoke(self, turn: int, words: str) -> None:
        self.state.turn = turn
        self.state.last_words = words
        self.state.language = detect(words) or self.state.language
        self.memory.save(self.state)

    def tools(self) -> list:
        return [
            self.search_jobs,
            self.ask_consent,
            self.record_consent,
            self.save_details,
            self.find_interview_times,
            self.propose_interview,
            self.confirm_interview,
            self.transfer_to_human,
        ]

    def set_status(self, status: str) -> None:
        with self.sessions.begin() as db:
            db.get(Call, self.state.call_id).status = status

    def finish(self, transcript: list[dict], summary: str | None, reply_seconds: list[float]) -> str:
        """Close the call record. Words are kept only if the caller agreed."""
        agreed = self.state.consent == "yes"
        text = "\n".join(filter(None, [summary if agreed else None, self.facts()]))
        with self.sessions.begin() as db:
            call = db.get(Call, self.state.call_id)
            call.ended_at = now()
            call.language = self.state.language
            call.summary = text
            call.transcript = transcript if agreed else None
            call.reply_seconds = reply_seconds
            if call.status == "waiting_for_human":
                call.status = "callback_needed"
            elif call.status != "callback_needed":
                call.status = "finished"
        self.memory.forget(self.state.call_id)
        return text

    def facts(self) -> str:
        """The part of the summary that must be right, so code writes it, not the model."""
        s = self.state
        return (
            f"Job: {s.job_id or 'none'}. Consent: {s.consent}. "
            f"Interview: {s.appointment or 'not booked'}. Human needed: {s.handoff_reason or 'no'}."
        )

    # ---- tools: the model reads these descriptions to decide what to call ----

    def search_jobs(self, role: str, country: str = "") -> str:
        """Look up open jobs and their requirements. Always use this before stating any requirement.

        Args:
            role: Job type in English, for example "nurse".
            country: Country in English, for example "Kuwait". Leave empty if the caller has not said.
        """
        words = set(re.findall(r"[a-z]+", role.lower()))
        words |= {word[:-1] for word in words if word.endswith("s")}
        with self.sessions() as db:
            jobs = db.scalars(select(Job)).all()
        by_country = [j for j in jobs if not country or j.country.lower() == country.strip().lower()]
        found = [j for j in by_country if words & set(" ".join([j.title, *j.search_words]).lower().split())]
        if not found:
            return "No matching open job. Say so honestly. You may mention: " + ", ".join(
                f"{j.title} in {j.country}" for j in jobs
            )
        if len(found) == 1:
            self.state.job_id = found[0].id
        return json.dumps(
            [
                {
                    "job_id": j.id,
                    "title": j.title,
                    "country": j.country,
                    "requirements": j.requirements,
                    "verified": j.verified,
                }
                for j in found
            ]
        )

    def ask_consent(self) -> str:
        """Get the exact question that asks permission to save personal details.

        Use this before asking for the caller's name, phone number or background.
        """
        if self.state.consent == "yes":
            return "Already agreed. Do not ask again."
        self.state.consent = "asked"
        self.state.consent_asked_turn = self.state.turn
        base = (self.state.language or "en").split("-")[0]
        return "Ask exactly this, then stop and wait for the answer: " + CONSENT_QUESTION[base]

    def record_consent(self, agreed: bool) -> str:
        """Record the caller's answer to the permission question, or a later change of mind.

        Args:
            agreed: True only for a clear yes. An unclear answer is not a yes, so ask again instead.
        """
        if not agreed:
            self._erase_candidate()
            self.state.consent = "no"
            return "Nothing will be saved. You can still answer questions or transfer to a human."
        if self.state.consent == "yes":
            return "Already agreed."
        if self.state.consent != "asked" or self.state.turn <= self.state.consent_asked_turn:
            raise NotAllowed("The caller has not answered the permission question. Use ask_consent and wait.")
        self.state.consent = "yes"
        with self.sessions.begin() as db:
            person = Candidate(
                consent_at=now(), consent_words=self.state.last_words, language=self.state.language
            )
            db.add(person)
            db.flush()
            self.state.candidate_id = person.id
            db.get(Call, self.state.call_id).candidate_id = person.id
        return "Consent saved. Now collect the details, one question at a time."

    def save_details(
        self,
        name: str | None = None,
        phone: str | None = None,
        qualification: str | None = None,
        experience_years: float | None = None,
        nursing_registration: str | None = None,
        job_id: str | None = None,
    ) -> str:
        """Save details the caller has just given. Send only the ones you heard. Never guess.

        Args:
            name: Full name in English letters.
            phone: Phone number in digits. Read it back to the caller to check it.
            qualification: For example "BSc Nursing" or "GNM".
            experience_years: Years of work experience as a number.
            nursing_registration: Which nursing council they are registered with, or "none".
            job_id: The job_id from search_jobs that they want.
        """
        if self.state.consent != "yes":
            raise NotAllowed("The caller has not agreed to save details. Use ask_consent first.")
        new = {
            "name": name,
            "phone": clean_phone(phone) if phone else None,
            "qualification": qualification,
            "experience_years": experience_years,
            "nursing_registration": nursing_registration,
            "job_id": job_id,
        }
        new = {key: value for key, value in new.items() if value is not None}
        with self.sessions.begin() as db:
            if job_id and not db.get(Job, job_id):
                raise NotAllowed("Unknown job_id. Use one from search_jobs.")
            person = db.get(Candidate, self.state.candidate_id)
            for key, value in new.items():
                setattr(person, key, value)
        self.state.details |= new
        self.state.job_id = job_id or self.state.job_id
        missing = [k for k in ("name", "phone", "qualification", "experience_years") if k not in self.state.details]
        return f"Saved {', '.join(new) or 'nothing'}. Still missing: {', '.join(missing) or 'nothing'}."

    def find_interview_times(self) -> str:
        """Get free interview times. Offer the caller two of them, not the whole list."""
        with self.sessions() as db:
            slots = db.scalars(
                select(Slot).where(Slot.is_booked.is_(False), Slot.starts_at > now()).order_by(Slot.starts_at).limit(6)
            ).all()
        self.state.offered_slots = {str(s.id): to_india_time(s.starts_at) for s in slots}
        return json.dumps(self.state.offered_slots) if slots else "No free times. Offer a callback by a human."

    def propose_interview(self, slot_id: int) -> str:
        """Choose one time and get ready to ask the caller for a clear yes. This does not book it.

        Args:
            slot_id: A slot number from find_interview_times.
        """
        if self.state.appointment:
            raise NotAllowed("They already have an interview. Transfer to a human to change it.")
        time = self.state.offered_slots.get(str(slot_id))
        if not time:
            raise NotAllowed("Unknown slot. Use find_interview_times first.")
        missing = [k for k in ("name", "phone") if k not in self.state.details]
        if missing:
            raise NotAllowed(f"Collect these first: {', '.join(missing)}.")
        self.state.proposed_slot = slot_id
        self.state.proposed_turn = self.state.turn
        return f"Not booked yet. Read this time back and ask for a clear yes: {time}"

    def confirm_interview(self, slot_id: int) -> str:
        """Book the proposed time. Use only after the caller clearly says yes to that exact time.

        Args:
            slot_id: The same slot number used in propose_interview.
        """
        s = self.state
        if s.consent != "yes" or s.proposed_slot != slot_id or s.turn <= s.proposed_turn:
            raise NotAllowed("The caller has not confirmed this time. Use propose_interview, ask, and wait.")
        if s.appointment:
            return f"Already booked: {s.appointment}"
        with self.sessions.begin() as db:
            # One database step both checks and books, so two callers cannot get the same time.
            booked = db.execute(
                update(Slot).where(Slot.id == slot_id, Slot.is_booked.is_(False)).values(is_booked=True)
            ).rowcount
            if booked:
                db.add(Appointment(slot_id=slot_id, candidate_id=s.candidate_id, job_id=s.job_id))
        if not booked:
            s.proposed_slot = None
            return "Someone just took that time. Apologise and use find_interview_times again."
        s.appointment = s.offered_slots[str(slot_id)]
        return f"Booked: {s.appointment}"

    def transfer_to_human(self, reason: str) -> str:
        """Pass the call to a human recruiter.

        Use when the caller asks for a person, is upset, has a complaint, asks about fees, visas,
        contracts or legal matters, or when you have failed to understand them twice.

        Args:
            reason: A short reason in English for the recruiter, without personal details.
        """
        self.state.handoff_reason = reason
        self.state.handoff_turn = self.state.turn
        with self.sessions.begin() as db:
            call = db.get(Call, self.state.call_id)
            call.status = "waiting_for_human"
            call.handoff_reason = reason
        return "Transfer started. Tell the caller you are connecting them, in one short sentence."

    # ---- helpers ----

    def _erase_candidate(self) -> None:
        if self.state.candidate_id:
            erase_candidate(self.sessions, self.state.candidate_id)
        self.state.candidate_id = None
        self.state.details = {}
        self.state.appointment = None
        self.state.proposed_slot = None


def erase_candidate(sessions: sessionmaker, candidate_id: int) -> bool:
    """Delete everything that identifies a person, and free their interview time."""
    with sessions.begin() as db:
        person = db.get(Candidate, candidate_id)
        if not person:
            return False
        slots = db.scalars(select(Appointment.slot_id).where(Appointment.candidate_id == candidate_id)).all()
        db.execute(delete(Appointment).where(Appointment.candidate_id == candidate_id))
        db.execute(update(Slot).where(Slot.id.in_(slots)).values(is_booked=False))
        db.execute(
            update(Call)
            .where(Call.candidate_id == candidate_id)
            .values(candidate_id=None, transcript=None, summary="Erased at the caller's request.")
        )
        db.delete(person)
    return True


def clean_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        digits = "91" + digits
    if not 11 <= len(digits) <= 15:
        raise NotAllowed("That phone number has the wrong number of digits. Ask for it again, slowly.")
    return "+" + digits
