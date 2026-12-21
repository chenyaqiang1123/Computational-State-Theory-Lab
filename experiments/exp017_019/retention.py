"""EXP-018 and EXP-019. Local capacity accounting and exact receipt queries."""

from bisect import bisect_right
from collections import Counter
from random import Random
from struct import Struct

from .source import MISSING, PAGE

RECEIPT = Struct(">32sQqQQ")
PAGES = (4, 16, 64)
PLANS = ("prefix", "fixed", "conditional")
BUDGETS = (4, 8, 32)
RULES = ("tail", "ends", "reservoir", "nonzero", "transition")


def encode(session):
    origin = bytes.fromhex(session.digest)
    return [
        RECEIPT.pack(
            origin, i, MISSING if t.status is None else t.status, t.start, t.end
        )
        for i, t in enumerate(session.turns)
    ]


def layout(ends, i, pages, plan):
    """Only ends through i are visible. Return complete turns, bytes and receipt slots."""
    if plan not in PLANS or pages < 1:
        raise ValueError("bad plan")
    limit = pages * PAGE
    full = bisect_right(ends, limit, 0, i + 1)
    reduced = bisect_right(ends, limit - PAGE, 0, i + 1)
    reserve = plan == "fixed" or (
        plan == "conditional" and full == reduced and reduced < i + 1
    )
    length = min(ends[i], limit - PAGE * int(reserve))
    through = reduced if reserve else full
    slots = min(i + 1 - through, PAGE // RECEIPT.size) if reserve else 0
    if ((length + PAGE - 1) // PAGE) * PAGE + slots * RECEIPT.size > limit:
        raise AssertionError("capacity exceeded")
    return through, length, slots


def compete(session, pages, plan):
    turns = session.turns
    ends = [t.end for t in turns]
    if not turns:
        return Counter()
    row = Counter()
    for i, t in enumerate(turns):
        through, length, slots = layout(ends, i, pages, plan)
        row["interruptions"] += 1
        row["restore_exact"] += through == i + 1
        row["redo"] += i + 1 - through
        if i + 1 < len(turns):
            row["available"] += t.end // PAGE
            row["reusable"] += length // PAGE
    # Give the raw prefix credit for all fully stored records, including failures.
    valid = {j for j, t in enumerate(turns) if t.status is not None}
    row["known"] = len(valid)
    row["raw_answered"] = sum(j < through for j in valid)
    row["index_answered"] = sum(j >= len(turns) - slots for j in valid)
    row["answered"] = row["raw_answered"] + row["index_answered"]
    if row["answered"] > len(valid):
        raise AssertionError("double credit")
    return row


def transition(a, b):
    return a is not None and a != 0 and b == 0


def choose(codes, budget, rule, rng):
    if budget <= 0 or rule not in RULES:
        raise ValueError("bad retention policy")
    n = len(codes)
    if n <= budget:
        return set(range(n))
    if rule == "ends":
        return set(range(budget // 2)) | set(range(n - (budget - budget // 2), n))
    if rule == "reservoir":
        sample = list(range(budget))
        for i in range(budget, n):
            j = rng.randrange(i + 1)
            if j < budget:
                sample[j] = i
        return set(sample)
    chosen = set()
    if rule == "transition":
        for i in range(n - 1, 0, -1):
            if len(chosen) + 2 > budget:
                break
            if transition(codes[i - 1], codes[i]):
                chosen.update((i - 1, i))
    if rule == "nonzero":
        for i in reversed(range(n)):
            if len(chosen) == budget:
                break
            if codes[i] not in (0, None):
                chosen.add(i)
    for i in reversed(range(n)):
        if len(chosen) == budget:
            break
        chosen.add(i)
    return chosen


def verify(record, digest, step, start, end):
    if record is None:
        return "unknown", None
    if len(record) != RECEIPT.size:
        return "mismatch", None
    origin, i, code, left, right = RECEIPT.unpack(record)
    if (origin.hex(), i, left, right) != (digest, step, start, end):
        return "mismatch", None
    if code == MISSING:
        return "unknown", None
    return "present", code


def audit(session, store):
    # Reference values are used only by this offline scorer, never for admission.
    known = set()
    answered = set()
    row = Counter(wrong=0)
    codes = [t.status for t in session.turns]
    for i, t in enumerate(session.turns):
        state, code = verify(store.get(i), session.digest, i, t.start, t.end)
        row["mismatches"] += state == "mismatch"
        if t.status is not None:
            known.add(i)
        if state == "present":
            if code == t.status:
                answered.add(i)
            else:
                row["wrong"] += 1
    row["unknown_input"] = len(codes) - len(known)
    row["single"] = len(known)
    row["single_ok"] = len(answered)
    for i in range(1, len(codes)):
        if i in known and i - 1 in known:
            ok = i in answered and i - 1 in answered
            row["pairs"] += 1
            row["pairs_ok"] += ok
            if transition(codes[i - 1], codes[i]):
                row["changes"] += 1
                row["changes_ok"] += ok
    return row


def run(sessions):
    shared = {f"{p * 2}/{a}": Counter() for p in PAGES for a in PLANS}
    retention = {f"{b}/{a}": Counter() for b in BUDGETS for a in RULES}
    rng = {b: Random(19019) for b in BUDGETS}
    raw = []
    for s in sessions:
        records = encode(s)
        codes = [t.status for t in s.turns]
        row = {}
        for pages in PAGES:
            for plan in PLANS:
                counts = compete(s, pages, plan)
                shared[f"{pages * 2}/{plan}"].update(counts)
                if pages == 16:
                    for field in ("reusable", "redo", "answered"):
                        row[plan + "_" + field] = counts[field]
                    row["available"] = counts["available"]
        for budget in BUDGETS:
            for rule in RULES:
                keep = choose(codes, budget, rule, rng[budget])
                store = {i: records[i] for i in keep}
                if sum(map(len, store.values())) > budget * RECEIPT.size:
                    raise AssertionError("index budget")
                counts = audit(s, store)
                retention[f"{budget}/{rule}"].update(counts)
                if budget == 8:
                    for field in ("single_ok", "pairs_ok", "changes_ok"):
                        row[rule + "_" + field] = counts[field]
                    for field in ("single", "pairs", "changes", "unknown_input"):
                        row[field] = counts[field]
        raw.append(row)
    return shared, retention, raw


def verdict(shared, retention):
    x, y = shared["32/conditional"], shared["32/prefix"]
    h18 = (
        None
        if not y["reusable"] or not y["known"]
        else (
            x["answered"] > y["answered"]
            and x["redo"] <= y["redo"]
            and 100 * x["reusable"] >= 98 * y["reusable"]
        )
    )
    z = retention["8/transition"]
    others = [retention[f"8/{a}"] for a in RULES[:-1]]
    h19 = (
        None
        if not z["changes"]
        else (
            all(z["changes_ok"] > r["changes_ok"] for r in others)
            and 100 * (max(r["pairs_ok"] for r in others) - z["pairs_ok"])
            <= 2 * z["pairs"]
            and z["wrong"] == 0
        )
    )
    return {"H18": h18, "H19": h19}
