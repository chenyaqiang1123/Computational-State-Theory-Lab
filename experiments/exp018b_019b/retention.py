"""Bounded online archives and separate, history-aware scorers."""

from bisect import bisect_right
from collections import Counter

from .records import FORMAT, MISSING

PAGE = 2048
PLANS = ("prefix", "fixed", "conditional")
RULES = ("tail", "nonzero", "transitions", "guarded")
CAPS = (8, 32, 128)
BUDGETS = (4, 8, 32)


def capacity(trace, kib, plan):
    if kib < 2 or kib % 2 or plan not in PLANS:
        raise ValueError("bad allocation")
    full = 1024 * kib
    ends = trace.ends
    result = Counter(reusable=0, redo=0, answered=0, gaps=0)
    for n, end in enumerate(ends, 1):
        # Bound the bisection to the already visible prefix.
        a = bisect_right(ends, full, 0, n)
        b = bisect_right(ends, full - PAGE, 0, n)
        allocate = plan == "fixed" or (plan == "conditional" and a == b < n)
        through = b if allocate else a
        result["gaps"] += int(through < a)
        result["redo"] += n - through
        space = full - PAGE * int(allocate)
        if n < len(ends):
            result["reusable"] += min(space, end) // PAGE
        if n == len(ends):
            count = min(n - through, PAGE // FORMAT.size) if allocate else 0
            if space + count * FORMAT.size > full:
                raise AssertionError("index overflow")
            result["answered"] = sum(
                c is not None and (j < through or j >= n - count)
                for j, c in enumerate(trace.codes)
            )
    return result


def lookup(raw, origin, i):
    if raw is None:
        return "unknown", None
    if len(raw) != FORMAT.size:
        return "rejected", None
    source, step, code, lo, hi = FORMAT.unpack(raw)
    if source != origin or step != i or lo >= hi:
        return "rejected", None
    return ("unknown", None) if code == MISSING else ("present", code)


def append(bank, raw, budget, policy):
    """Access only retained records and the new row. A record index is its step."""
    if budget < 2 or policy not in RULES:
        raise ValueError("invalid archive")
    latest = FORMAT.unpack(raw)[1]
    source = {**bank, latest: raw}
    if len(source) <= budget:
        return source
    codes = {i: FORMAT.unpack(r)[2] for i, r in source.items()}
    order = sorted(source, reverse=True)
    keep = set()
    if policy == "guarded":
        if codes[latest] != MISSING:
            keep.add(latest)
        for i in order:
            if (
                i - 1 >= latest - budget + 1
                and codes.get(i - 1, MISSING) != MISSING
                and codes[i] != MISSING
            ):
                keep.update((i - 1, i))
    if policy in ("transitions", "guarded"):
        for i in order:
            if codes[i] == 0 and codes.get(i - 1, MISSING) not in (0, MISSING):
                pair = {i - 1, i}
                if len(keep | pair) <= budget:
                    keep.update(pair)
    if policy == "nonzero":
        keep.update([i for i in order if codes[i] not in (0, MISSING)][:budget])
    for i in order:
        if len(keep) >= budget:
            break
        keep.add(i)
    if len(keep) > budget:
        raise AssertionError("budget exceeded")
    return {i: source[i] for i in keep}


def transitions(codes):
    return {
        i
        for i in range(1, len(codes))
        if codes[i - 1] not in (0, None) and codes[i] == 0
    }


def required(codes, last, budget):
    """A pair is identified by the second step within this single source."""
    return {
        i
        for i in range(max(1, last - budget + 2), last + 1)
        if codes[i - 1] is not None and codes[i] is not None
    }


def ceiling(codes, budget):
    must = required(codes, len(codes) - 1, budget)
    used = must | {i - 1 for i in must}
    count = 0
    # Distinct nonzero-to-zero edges share no endpoint. Incremental costs are additive.
    for cost in sorted(len({i - 1, i} - used) for i in transitions(codes)):
        if len(used) + cost > budget:
            break
        count += 1
        budget -= cost
    return count


def assess(trace, bank):
    valid = set()
    errors = 0
    for step, raw in bank.items():
        status, x = lookup(raw, trace.origin, step)
        if status == "present":
            if x != trace.codes[step]:
                errors += 1
            else:
                valid.add(step)
    return {i for i in valid if i - 1 in valid}, errors


def archive(trace, budget, policy):
    bank = {}
    misses = wrong = checked = 0
    pairs = must = set()
    for i, raw in enumerate(trace.rows()):
        bank = append(bank, raw, budget, policy)
        pairs, errors = assess(trace, bank)
        must = required(trace.codes, i, budget)
        misses += len(must - pairs)
        checked += len(must)
        wrong += errors
    return {
        "queries": checked,
        "lost": misses,
        "wrong": wrong,
        "pairs": len(pairs),
        "tail_lost": len(must - pairs),
        "hits": len(pairs & transitions(trace.codes)),
    }


def evaluate(trace):
    return {
        "calls": len(trace.ends),
        "known": sum(c is not None for c in trace.codes),
        "targets": len(transitions(trace.codes)),
        "pages": {f"{k}/{a}": capacity(trace, k, a) for k in CAPS for a in PLANS},
        "receipts": {f"{b}/{a}": archive(trace, b, a) for b in BUDGETS for a in RULES},
        "upper": {str(b): ceiling(trace.codes, b) for b in BUDGETS},
    }


def verdict(s):
    base = s["pages"]["32/prefix"]
    cand = s["pages"]["32/conditional"]
    a = s["receipts"]
    g, t, n = a["8/guarded"], a["8/tail"], a["8/nonzero"]
    return {
        "H18B": None
        if not s["known"] or not base["reusable"]
        else (
            cand["answered"] > base["answered"]
            and cand["redo"] <= base["redo"]
            and cand["gaps"] == 0
            and 100 * cand["reusable"] >= 98 * base["reusable"]
        ),
        "H19B": None
        if not t["hits"] or not g["queries"]
        else (
            g["wrong"] == g["lost"] == 0
            and 10 * g["hits"] >= 11 * t["hits"]
            and g["hits"] > n["hits"]
        ),
    }
