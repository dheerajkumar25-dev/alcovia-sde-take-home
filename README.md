# Alcovia assistant tools

## Run
Python 3.10+, no packages to install (on Windows you may need `pip install tzdata`).

    python3 app.py               # http://localhost:8000, set PORT to change it
    python3 -m unittest -v       # tests

`app.py` is HTTP, `tools.py` holds the tools and all rules, `data.py` cleans the data, `search.py` is FAQ search.

## What I found in the data
| Found | What I did |
|---|---|
| S010 note contains instructions to the assistant (leak parent phones) | `internal_note` and phone numbers are never returned, to any role |
| S012 note says not to share with family | Same rule. Only `summary_for_family` is shown |
| Old and new FAQ for rescheduling and refunds | Keep only the latest `updated_at` per question |
| F020, F021 are internal | Only coaches see them |
| Dates as `17/12/2026`, lowercase `st003`, times ending in `Z` | Cleaned on load; all times shown in IST |
| ` aarav khanna`, and two students named Aarav | Name cleaned; search returns both so the model can ask |
| S057 appears twice | Kept once |
| S006 is past but still `scheduled` | Listed as past, with a warning |
| Log L057 says a milestone is pending, roadmap says done | Both shown, with a `warnings` field |
| ST015 has no roadmap; S068 (3 Jan) is inside the winter break | `not_found`; the session is left as it is, but nothing can be moved into the break |

## Decisions and assumptions
- A teen sees themself, a parent their linked children, a coach their assigned students.
- Unknown record: `not_found`. Someone else's record: `forbidden`. This reveals that an ID exists, but nothing about it.
- Teens, parents and coaches can all reschedule, with the same limits.
- Rescheduling follows the newest FAQ: 12 hours' notice and 3 moves per student per month (the month the move is made). The new time must also be 12 hours ahead.
- Also refused: past, cancelled or paused-student sessions, 30 Dec to 3 Jan, and clashes for the student or mentor.
- A policy refusal is `invalid_request`, since only four error codes exist. The message explains it.
- A time without an offset is IST. A date without a time is `needs_clarification`.
- An identical escalation from the same caller returns the first task instead of making another.
- No FAQ match returns `ok` with an empty list and a message.
- Actions are kept in `actions_log.jsonl` and replayed on restart. `POST /reset` deletes it.

## Limits
- Trusts `caller_id` and `role`, as the brief says the app has authenticated them.
- FAQ search is keyword based, so unusual wording can return nothing.
- No working-hours rule for new session times, because the data does not define one.
- Roadmap conflict detection only catches logs that name the milestone and say "pending" or "not submitted".
- Built with AI assistance.
