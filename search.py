"""Small keyword search for the FAQs. It returns nothing rather than a weak guess."""
import math
import re

STOP = set("""a an the is are am be do does did i my me we our you your it its to of for in on at
and or can could will would should how what when where which who there this that with from if
get have has any about please back tell much many often know want need student child kid teen see""".split())

# different words people use for the same thing
SAME = {
    "money": "refund", "reimbursement": "refund", "cancel": "refund",
    "move": "reschedule", "postpone": "reschedule", "shift": "reschedule",
    "pay": "payment", "paid": "payment", "upi": "payment", "fees": "fee", "cost": "fee",
    "instalments": "instalment", "installment": "instalment", "installments": "instalment",
    "program": "programme", "sibling": "sibling", "brother": "sibling", "sister": "sibling",
    "length": "long", "duration": "long", "holiday": "break", "vacation": "break",
    "college": "university", "missed": "miss", "misses": "miss", "paused": "pause",
    "reports": "report", "sessions": "session", "workshops": "workshop", "coaches": "coach",
    "discounts": "discount", "payments": "payment", "parents": "parent", "students": "student",
    "applications": "application", "hours": "hour", "methods": "method",
    "timings": "hour", "timing": "hour",
}


# "my next session" is about the caller's own records, which no FAQ can answer
PERSONAL = re.compile(r"\b(my|our) (next|last|upcoming)\b")


def words(text):
    found = re.findall(r"[a-z]+", text.lower())
    return {SAME.get(w, w) for w in found if w not in STOP}


def search(query, faqs, limit=3):
    asked = words(query)
    if not asked or PERSONAL.search(query.lower()):
        return []
    docs = [(f, words(f["question"]), words(f["answer"])) for f in faqs]

    def weight(word):
        # rare words say more about what the person is asking
        count = sum(word in q | a for _, q, a in docs)
        return math.log((len(docs) + 1) / (count + 1)) + 0.1

    total = sum(weight(w) for w in asked)
    hits = []
    for faq, q, a in docs:
        covered = sum(weight(w) for w in asked & (q | a)) / total
        in_question = sum(weight(w) for w in asked & q) / total
        # matching only words buried in an answer is not enough
        if covered >= 0.6 and in_question >= 0.2:
            hits.append((covered + in_question, faq))
    hits.sort(key=lambda h: h[0], reverse=True)
    return [faq for score, faq in hits[:limit] if score >= hits[0][0] * 0.7]
