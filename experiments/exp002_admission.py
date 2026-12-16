"""Matched synthetic ablation of admission and eviction. No hardware metrics."""
import json
import math
import statistics

if __package__:
    from .exp002 import MODES, run, workload
else:
    from exp002 import MODES, run, workload

AGE = 250


def simulate(trace, sizes, costs, capacity, eviction, admission):
    if eviction not in ("gdsf", "cst") or admission not in ("always", "shared_gate"):
        raise ValueError("unknown policy")
    cache, freq, aged, last = {}, {}, {}, {}
    used, inflation, bypassed = 0, 0, 0
    total = [0, 0]

    def value(key, now):
        return aged[key] * math.exp(-(now - last[key]) / AGE) * (costs[key] - 1)

    for t, key in enumerate(trace):
        phase = int(t >= len(trace) // 2)
        gap = t - last.get(key, t)
        aged[key] = aged.get(key, 0) * math.exp(-gap / AGE) + 1
        freq[key] = freq.get(key, 0) + 1
        last[key] = t

        def gdsf_priority():
            return inflation + freq[key] * (costs[key] - 1) / sizes[key]

        if key in cache:
            total[phase] += 1
            if eviction == "gdsf":
                cache[key] = gdsf_priority()
            continue
        total[phase] += costs[key]
        if sizes[key] > capacity:
            continue

        # Choose the entire prospective victim set without mutating the cache.
        if eviction == "gdsf":
            def rank(v):
                return cache[v], last[v]
        else:
            def rank(v):
                return value(v, t) / sizes[v], last[v]

        victims = []
        need = used + sizes[key] - capacity
        if need > 0:
            for v in sorted(cache, key=rank):
                victims.append(v)
                need -= sizes[v]
                if need <= 0:
                    break
        # Same admission score in both eviction strategies, comparing aggregate
        # saved work (not summed densities). A tie keeps resident states.
        if (victims and admission == "shared_gate"
                and value(key, t) <= sum(value(v, t) for v in victims)):
            bypassed += 1
            continue

        for v in victims:
            if eviction == "gdsf":
                inflation = cache[v]
            used -= sizes[v]
            del cache[v]
        cache[key] = gdsf_priority() if eviction == "gdsf" else 0
        used += sizes[key]
    return total, bypassed


def experiment():
    out = {}
    for mode in MODES:
        rows = {}
        for seed in range(20):
            trace, sizes, costs = workload(mode, seed)
            lru = run(trace, sizes, costs, 50, "lru")
            for eviction in ("gdsf", "cst"):
                for admission in ("always", "shared_gate"):
                    costs_by_phase, bypassed = simulate(
                        trace, sizes, costs, 50, eviction, admission
                    )
                    rows.setdefault(eviction + "_" + admission, []).append((
                        1 - sum(costs_by_phase) / sum(lru),
                        1 - costs_by_phase[1] / lru[1],
                        bypassed,
                    ))
        out[mode] = {
            name: dict(zip(("mean_saving", "phase2_saving", "mean_bypassed"),
                           map(statistics.mean, zip(*values))))
            for name, values in rows.items()
        }
    return out


if __name__ == "__main__":
    print(json.dumps(experiment(), indent=2, allow_nan=False))
