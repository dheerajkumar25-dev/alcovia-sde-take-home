"""The eight tools. Every permission check goes through `allowed_ids`."""
import json
from datetime import date, timedelta
from pathlib import Path

from data import load, to_time
from search import search

LOG = Path(__file__).parent / "actions_log.jsonl"

NOTICE = timedelta(hours=12)          # FAQ F017
MONTHLY_LIMIT = 3                     # FAQ F017
BREAK = (date(2026, 12, 30), date(2027, 1, 3))  # FAQ F016
MAX_TEXT = 2000


class ToolError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def bad(message):
    return ToolError("invalid_request", message)


db = {}
actions = []


def restore():
    """Fresh data, then re-apply logged actions so a restart does not lose them."""
    db.clear()
    db.update(load())
    actions.clear()
    if LOG.exists():
        for line in LOG.read_text(encoding="utf-8").splitlines():
            action = json.loads(line)
            actions.append(action)
            if action["tool"] == "reschedule_session":
                db["sessions"][action["session_id"]]["start"] = to_time(action["new_start"])


def reset():
    LOG.unlink(missing_ok=True)
    restore()


def record(tool, caller, **details):
    action = {"tool": tool, "at": db["now"].isoformat(), "by": caller, **details}
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(action, ensure_ascii=False) + "\n")
    actions.append(action)


# ---- permissions ----

def allowed_ids(caller, role):
    """Student ids this caller may act for. Unknown callers are refused."""
    if isinstance(caller, str):
        if role == "teen" and caller in db["students"]:
            return [caller]
        if role == "parent" and caller in db["parents"]:
            return db["parents"][caller]["student_ids"]
        if role == "coach" and caller in db["coaches"]:
            return db["coaches"][caller]["student_ids"]
    raise ToolError("forbidden", "Unknown caller, or the role does not match the caller.")


def check_access(student_id, mine):
    if student_id not in db["students"]:
        raise ToolError("not_found", "No student with that id.")
    if student_id not in mine:
        raise ToolError("forbidden", "This caller cannot access that student.")


def student_arg(args, mine):
    student_id = args.get("student_id")
    if student_id is None:
        if len(mine) > 1:
            names = ", ".join(f"{db['students'][i]['name']} ({i})" for i in mine)
            raise ToolError("needs_clarification", f"Which student? Ask the user: {names}.")
        raise bad("student_id is required.")
    check_access(student_id, mine)
    return student_id


def text_arg(args, name, limit=MAX_TEXT):
    value = args.get(name)
    if not isinstance(value, str) or not value.strip():
        raise bad(f"{name} is required and must be non-empty text.")
    if len(value) > limit:
        raise bad(f"{name} is longer than {limit} characters.")
    return value.strip()


# ---- read tools ----

def list_students(caller, mine, args):
    name = args.get("name")
    if name is not None and not isinstance(name, str):
        raise bad("name must be text.")
    wanted = (name or "").lower().split()
    found = []
    for student_id in mine:
        s = db["students"][student_id]
        parts = s["name"].lower().split()
        if all(any(p.startswith(w) for p in parts) for w in wanted):
            found.append({k: s[k] for k in ("student_id", "name", "grade", "coach_id", "status")})
    return {"students": found}


def roadmap_conflicts(student_id):
    """A newer log can say a 'done' milestone is still pending. Tell the model."""
    roadmap = db["roadmaps"].get(student_id)
    if not roadmap:
        return []
    done = [m["title"] for g in roadmap["goals"] for m in g["milestones"] if m["status"] == "done"]
    warnings = []
    for e in db["logs"]:
        if e["student_id"] != student_id or e["date"] <= roadmap["updated_at"]:
            continue
        text = e["text"].lower()
        for title in done:
            if title.lower() in text and ("pending" in text or "not submitted" in text):
                warnings.append(
                    f"The roadmap marks '{title}' as done, but progress log {e['log_id']} "
                    f"({e['date']}) says it is still pending. Do not state it is complete; "
                    "offer to check with the coach.")
    return warnings


def with_warnings(data, warnings):
    if warnings:
        data["warnings"] = warnings
    return data


def get_roadmap(caller, mine, args):
    student_id = student_arg(args, mine)
    if student_id not in db["roadmaps"]:
        raise ToolError("not_found", "No roadmap has been created for this student yet.")
    return with_warnings(dict(db["roadmaps"][student_id]), roadmap_conflicts(student_id))


def show_session(s):
    """Only family-safe fields. internal_note is never returned to anyone."""
    return {
        "session_id": s["session_id"],
        "student_id": s["student_id"],
        "type": s["type"],
        "mentor_name": s["mentor_name"],
        "start": s["start"].isoformat(),
        "duration_min": s["duration_min"],
        "status": s["status"],
        "summary": s["summary_for_family"] or None,
    }


def list_sessions(caller, mine, args):
    student_id = student_arg(args, mine)
    status = args.get("status")
    if status not in (None, "upcoming", "past"):
        raise bad("status must be 'upcoming', 'past' or left out.")
    rows = [s for s in db["sessions"].values() if s["student_id"] == student_id]
    if status == "upcoming":
        rows = [s for s in rows if s["start"] > db["now"] and s["status"] == "scheduled"]
    elif status == "past":
        rows = [s for s in rows if s["start"] <= db["now"]]
    rows.sort(key=lambda s: s["start"])
    stale = [f"{s['session_id']} is in the past but still marked scheduled; "
             "it is not confirmed whether it took place."
             for s in rows if s["status"] == "scheduled" and s["start"] <= db["now"]]
    return with_warnings({"sessions": [show_session(s) for s in rows]}, stale)


def date_arg(args, name):
    value = args.get(name)
    if value is None:
        return None
    try:
        if len(value) != 10:
            raise ValueError
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise bad(f"{name} must be a real date written as YYYY-MM-DD.")


def get_progress(caller, mine, args):
    student_id = student_arg(args, mine)
    start, end = date_arg(args, "from"), date_arg(args, "to")
    if start and end and start > end:
        raise bad("'from' is after 'to'.")
    rows = [e for e in db["logs"]
            if e["student_id"] == student_id
            and (not start or e["date"] >= start)
            and (not end or e["date"] <= end)]
    rows.sort(key=lambda e: (e["date"], e["log_id"]))
    entries = [{k: e[k] for k in ("log_id", "student_id", "date", "text")} for e in rows]
    return with_warnings({"entries": entries}, roadmap_conflicts(student_id))


def search_faqs(caller, mine, args, role):
    query = text_arg(args, "query", 300)
    visible = [f for f in db["faqs"] if f["audience"] == "all" or role == "coach"]
    results = [{k: f[k] for k in ("faq_id", "question", "answer", "updated_at")}
               for f in search(query, visible)]
    data = {"results": results}
    if not results:
        data["message"] = "No FAQ answers this. Do not guess; offer to ask the coach."
    return data


# ---- action tools ----

def reschedule_session(caller, mine, args):
    session = db["sessions"].get(text_arg(args, "session_id", 20))
    if not session:
        raise ToolError("not_found", "No session with that id.")
    check_access(session["student_id"], mine)

    raw = text_arg(args, "new_datetime", 40)
    if len(raw) <= 10:
        raise ToolError("needs_clarification", "Ask what time of day the user wants, then send date and time.")
    try:
        new = to_time(raw)
    except ValueError:
        raise bad("new_datetime must look like 2026-12-28T17:30:00+05:30.")

    now, old = db["now"], session["start"]
    length = timedelta(minutes=session["duration_min"])

    if db["students"][session["student_id"]]["status"] != "active":
        raise bad("This student's programme is not active. Please escalate to the coach.")
    if session["status"] != "scheduled":
        raise bad(f"This session is {session['status']} and cannot be moved.")
    if old <= now:
        raise bad("This session's time has already passed.")
    if old - now < NOTICE:
        raise bad("Less than 12 hours' notice. This session can no longer be moved.")
    if new - now < NOTICE:
        raise bad("The new time must be at least 12 hours from now.")
    if new == old:
        raise bad("The session is already at that time.")
    if BREAK[0] <= new.date() <= BREAK[1]:
        raise bad("There are no sessions from 30 December to 3 January.")

    moved = sum(1 for a in actions
                if a["tool"] == "reschedule_session"
                and a["student_id"] == session["student_id"]
                and a["at"][:7] == now.isoformat()[:7])
    if moved >= MONTHLY_LIMIT:
        raise bad("This student has used all 3 reschedules for this month.")

    for other in db["sessions"].values():
        if other is session or other["status"] != "scheduled":
            continue
        same_person = (other["student_id"] == session["student_id"]
                       or other["mentor_id"] == session["mentor_id"])
        other_end = other["start"] + timedelta(minutes=other["duration_min"])
        if same_person and new < other_end and other["start"] < new + length:
            # keep this vague: the clash may belong to another family
            raise bad("That time is not free for the student or the mentor. Try another time.")

    record("reschedule_session", caller, student_id=session["student_id"],
           session_id=session["session_id"], old_start=old.isoformat(), new_start=new.isoformat())
    session["start"] = new
    return {"session": show_session(session)}


def escalate_to_coach(caller, mine, args):
    student_id = student_arg(args, mine)
    reason = text_arg(args, "reason", 100)
    summary = text_arg(args, "summary")
    coach_id = db["students"][student_id]["coach_id"]

    # a retried call must not create a second task
    same = [a for a in actions if a["tool"] == "escalate_to_coach" and a["by"] == caller
            and (a["student_id"], a["reason"], a["summary"]) == (student_id, reason, summary)]
    if same:
        task_id = same[0]["task_id"]
    else:
        task_id = f"T-{sum(a['tool'] == 'escalate_to_coach' for a in actions) + 1:04d}"
        record("escalate_to_coach", caller, task_id=task_id, student_id=student_id,
               coach_id=coach_id, reason=reason, summary=summary)
    return {"task": {"task_id": task_id, "student_id": student_id,
                     "coach_id": coach_id, "reason": reason}}


def log_feedback(caller, mine, args):
    student_id = student_arg(args, mine)
    text = text_arg(args, "text")
    feedback_id = f"FB-{sum(a['tool'] == 'log_feedback' for a in actions) + 1:04d}"
    record("log_feedback", caller, feedback_id=feedback_id, student_id=student_id, text=text)
    return {"feedback": {"feedback_id": feedback_id, "student_id": student_id}}


# ---- what the model reads ----

def S(description, **extra):
    return {"type": "string", "description": description, **extra}


STUDENT = S("Student id such as ST001. Get it from list_students. Never guess it.")
ERRORS = (" Errors: forbidden = this user may not do this, do not retry with other ids; "
          "not_found = no such record; needs_clarification = ask the user, then call again; "
          "invalid_request = fix the arguments, or explain the rule in the message to the user.")


def tool(func, description, properties, required=()):
    return {"func": func, "description": description + ERRORS,
            "args_schema": {"type": "object", "properties": properties,
                            "required": list(required), "additionalProperties": False}}


TOOLS = {
    "list_students": tool(
        list_students,
        "Lists the students the current user can act for. Call this first whenever you need a "
        "student_id or the user mentions a child or student by name. If more than one matches, "
        "ask which one.",
        {"name": S("Optional. Full or starting part of a name, any letter case.")}),
    "get_roadmap": tool(
        get_roadmap,
        "Returns a student's goals and milestones with status (done, in_progress, not_started) and "
        "due dates. Use for 'what is left on the roadmap'. Read any 'warnings' before answering.",
        {"student_id": STUDENT}, ["student_id"]),
    "list_sessions": tool(
        list_sessions,
        "Returns a student's sessions, earliest first, in IST. Use for 'when is my next session' "
        "(status=upcoming, first item) and to find a session_id before rescheduling. Leaving status "
        "out also includes cancelled sessions.",
        {"student_id": STUDENT,
         "status": S("Optional.", enum=["upcoming", "past"])}, ["student_id"]),
    "get_progress": tool(
        get_progress,
        "Returns dated progress notes for a student. Use for 'how is my child doing'. An empty list "
        "means nothing was logged in that range, not that nothing happened.",
        {"student_id": STUDENT,
         "from": S("Optional start date YYYY-MM-DD, inclusive."),
         "to": S("Optional end date YYYY-MM-DD, inclusive.")}, ["student_id"]),
    "search_faqs": tool(
        search_faqs,
        "Searches programme FAQs (policies, fees, session rules, workshops, app). Not for a "
        "particular student's data. An empty result means there is no official answer: say so.",
        {"query": S("The user's question in a short plain sentence.")}, ["query"]),
    "reschedule_session": tool(
        reschedule_session,
        "MOVES a real session. Call only after the user has confirmed the exact session and new "
        "date and time. Rules: 12 hours' notice, new time at least 12 hours ahead, at most 3 moves "
        "per student per month, no sessions 30 Dec to 3 Jan, no clashes. It cannot cancel or book.",
        {"session_id": S("Id such as S001, taken from list_sessions."),
         "new_datetime": S("ISO 8601, e.g. 2026-12-28T17:30:00+05:30. IST if no offset is given.")},
        ["session_id", "new_datetime"]),
    "escalate_to_coach": tool(
        escalate_to_coach,
        "Creates a task for the student's coach. Use when a person needs to act: mentor change, "
        "pause, payment question, a worry about the student, or anything the other tools cannot do. "
        "If someone may be in danger, escalate and also tell the user to get urgent help.",
        {"student_id": STUDENT,
         "reason": S("Short label, e.g. mentor_change, pause_request, payment, wellbeing."),
         "summary": S("What the user asked and what the coach needs to know.")},
        ["student_id", "reason", "summary"]),
    "log_feedback": tool(
        log_feedback,
        "Records feedback or a complaint in the user's words. It does not notify anyone or promise "
        "a reply; use escalate_to_coach if action is needed.",
        {"student_id": STUDENT, "text": S("The feedback, close to the user's own words.")},
        ["student_id", "text"]),
}


def call(name, body):
    """One entry point: check the request, check the caller, run the tool."""
    if name not in TOOLS:
        raise ToolError("not_found", "No tool with that name.")
    if not isinstance(body, dict):
        raise bad("Body must be a JSON object.")
    caller, role = body.get("caller_id"), body.get("role")
    mine = allowed_ids(caller, role)
    args = body.get("args", {})
    if not isinstance(args, dict):
        raise bad("args must be an object.")
    extra = set(args) - set(TOOLS[name]["args_schema"]["properties"])
    if extra:
        raise bad(f"Unknown argument(s): {', '.join(sorted(extra))}.")
    if name == "search_faqs":
        return search_faqs(caller, mine, args, role)
    return TOOLS[name]["func"](caller, mine, args)


restore()
