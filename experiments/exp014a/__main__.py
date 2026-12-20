"""Compare CST restrictions with published aggregate observations, not service traces."""

import csv
import json
from math import ceil
from pathlib import Path
from statistics import mean

HERE = Path(__file__).parent
DAY = 48


def cost_drop(hit_ratio, before, after):
    """Input bill only. Miss price is the numeraire."""
    if not (0 < hit_ratio <= 1 and 0 <= before <= after <= 1):
        raise ValueError("invalid pricing")

    def price(h):
        return 1 - h + h * hit_ratio

    return 1 - price(after) / price(before)


def block_cost(kib, k, m):
    if not all(type(x) is int and x > 0 for x in (kib, k, m)):
        raise ValueError("invalid block")
    shard = ceil(kib * 1024 / k)
    return {
        "fragment_KiB": shard / 1024,
        "encoded_KiB": shard * (k + m) / 1024,
        "less_than_two_copies_pct": round(
            100 * (1 - shard * (k + m) / (2 * kib * 1024)), 4
        ),
    }


def repair(n, p, gain=1, write=3):
    """N eligible degraded reads. First successful repair benefits only later reads."""
    if not (type(n) is int and n >= 0 and 0 <= p <= 1 and gain >= 0 and write >= 0):
        raise ValueError("invalid scenario")
    probability = 1 - (1 - p) ** n
    degraded = probability / p if p else n
    return {
        "probability": round(probability, 6),
        "net": round(gain * (n - degraded) - write * probability, 6),
    }


def same_mean():
    """Identical mean eligible read count, distinct benefit of a gated repair."""
    out = {}
    for k, counts in {"uniform": [2] * 20, "skew": [1] * 19 + [21]}.items():
        out[k] = {
            "reads": sum(counts),
            "objects": len(counts),
            "net_total": {
                str(p): round(sum(repair(n, p)["net"] for n in counts), 5)
                for p in (0, 0.1, 1)
            },
        }
    return out


def fit(x, y):
    mx, my = mean(x), mean(y)
    denom = sum((a - mx) ** 2 for a in x)
    beta = sum((a - mx) * (b - my) for a, b in zip(x, y)) / denom if denom else 0
    return lambda v: my + beta * (v - mx)


def compare(y, t, split=5 * DAY):
    """Same-day floor is a diagnostic covariate. Lagged variants use past data only."""
    if len(y) != 7 * DAY or len(t) != len(y) or not DAY < split < len(y):
        raise ValueError("invalid aligned week")
    # Freeze all coefficients at the split. A previous-day value is revealed daily.
    by_floor = fit(t[:split], y[:split])
    by_previous_floor = fit(t[: split - DAY], y[DAY:split])
    adjust = fit(t[: split - DAY], [y[j] - y[j - DAY] for j in range(DAY, split)])
    base = mean(y[:split])
    models = {
        "training_mean": lambda i: base,
        "concurrent_floor_diagnostic": lambda i: by_floor(t[i]),
        "previous_day_floor_linear": lambda i: by_previous_floor(t[i - DAY]),
        "previous_day_same_time": lambda i: y[i - DAY],
        "previous_day_plus_floor_correction": lambda i: y[i - DAY] + adjust(t[i - DAY]),
    }
    return {
        name: round(mean(abs(fn(i) - y[i]) for i in range(split, len(y))), 4)
        for name, fn in models.items()
    }


def summarize(facts, rows):
    if [int(row["slot"]) for row in rows] != list(range(7 * DAY)):
        raise ValueError("incomplete or disordered week")
    p = facts["paper"]
    block = {k: block_cost(*v) for k, v in p["blocks"].items()}
    gaps = facts["table2_seconds_p50_p90_p95_p99_p999"]
    tail = {}
    for key, values in gaps.items():
        if len(values) != 5 or sorted(values) != values or values[0] <= 0:
            raise ValueError("bad quantile")
        floor = p["observed_floor_days"][key.split("_")[1]] * 24
        tail[key] = {
            "p999_h": round(values[-1] / 3600, 3),
            "floor_to_p999": round(floor * 3600 / values[-1], 3),
        }
    columns = {
        k: [float(r[k]) for r in rows]
        for k in rows[0]
        if k not in ("slot", "knots_chat_api_hit_then_floor")
    }
    stats = {}
    for k, values in columns.items():
        if not all(0 <= x <= (100 if k.endswith("_pct") else 400) for x in values):
            raise ValueError("invalid plot value")
        stats[k] = {
            "mean": round(mean(values), 3),
            "min": min(values),
            "max": max(values),
        }
    diagnostics = {}
    flags = [r["knots_chat_api_hit_then_floor"] for r in rows]
    if flags[0] != "1111" or any(
        len(row) != 4 or set(row) - {"0", "1"} for row in flags
    ):
        raise ValueError("invalid path flags")

    def carry(values, index):
        out = []
        for v, mask in zip(values, flags):
            out.append(v if mask[index] == "1" else out[-1])
        return out

    for col, group in enumerate(("flash_chat", "flash_api")):
        h = columns[group + "_pct"]
        t = columns[group + "_floor_h"]
        diagnostics[group] = {
            "last_two_days": compare(h, t),
            "carry_forward_only": compare(carry(h, col), carry(t, col + 2)),
            "sensitivity_last_three_days": compare(h, t, 4 * DAY),
            "sensitivity_last_day": compare(h, t, 6 * DAY),
        }
    daily = p["avg_write_GiB_s"] * 86400 / 1024**2
    return {
        "input_bill_drop_pct": round(
            cost_drop(p["pricing_hit_to_miss"], *p["hit_pair"]) * 100, 4
        ),
        "nominal_blocks": block,
        "observed_gap_comparison": tail,
        "uniform_unique_write_null": {
            "implied_days": round(p["capacity_PiB"] / daily, 4),
            "PiB_needed_at_api_floor": round(
                daily * p["observed_floor_days"]["api"], 3
            ),
        },
        "figure8": stats,
        "hit_error_percentage_points": diagnostics,
        "matched_total_reads_synthetic": same_mean(),
        "synthetic_repair_only": {
            str(n): {str(p): repair(n, p) for p in (0, 0.1, 1)} for n in (1, 4, 20)
        },
    }


def run():
    with (HERE / "figure8.csv").open(newline="") as f:
        return summarize(
            json.loads((HERE / "facts.json").read_text()), list(csv.DictReader(f))
        )


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
