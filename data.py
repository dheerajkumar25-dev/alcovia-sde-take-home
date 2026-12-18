"""Loads the JSON files and cleans the messy parts once, at load time."""
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

FOLDER = Path(__file__).parent / "data"
IST = ZoneInfo("Asia/Kolkata")


def read(name):
    return json.loads((FOLDER / f"{name}.json").read_text(encoding="utf-8"))


def to_time(text):
    """ISO datetime to IST. A time without an offset is taken as IST."""
    t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return t.replace(tzinfo=IST) if t.tzinfo is None else t.astimezone(IST)


def to_date(text):
    """Logs use both 2026-12-17 and 17/12/2026."""
    fmt = "%d/%m/%Y" if "/" in text else "%Y-%m-%d"
    return datetime.strptime(text, fmt).date().isoformat()


def clean_name(name):
    name = " ".join(name.split())
    return name.title() if name.islower() else name


def load():
    students = {s["student_id"]: s for s in read("students")}
    for s in students.values():
        s["name"] = clean_name(s["name"])

    # keyed by id, so the repeated S057 row is kept only once
    sessions = {s["session_id"]: s for s in read("sessions")}
    for s in sessions.values():
        s["start"] = to_time(s["start"])

    logs = read("progress_logs")
    for entry in logs:
        entry["student_id"] = entry["student_id"].upper()
        entry["date"] = to_date(entry["date"])

    # same question twice means the older answer is out of date
    faqs = {}
    for f in sorted(read("faqs"), key=lambda f: f["updated_at"]):
        faqs[f["question"].lower()] = f

    return {
        "now": to_time(read("meta")["now"]),
        "students": students,
        "parents": {p["parent_id"]: p for p in read("parents")},
        "coaches": {c["coach_id"]: c for c in read("coaches")},
        "roadmaps": {r["student_id"]: r for r in read("roadmaps")},
        "sessions": sessions,
        "logs": logs,
        "faqs": list(faqs.values()),
    }
