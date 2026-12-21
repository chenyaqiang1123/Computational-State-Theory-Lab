"""Recompute public numerical examples. Inputs and source anchors in evidence.md."""

import json
from pathlib import Path

ROOT = Path(__file__).parent
PATTERN = "011110111110111110111110111110111110111110111110"


def prefix_price_saving(base, expanded, share, discount):
    """Saving on input only, using token-weighted share and price discount."""
    return round(100 * (1 - expanded * (1 - share * discount) / base), 4)


def request_mix(cached):
    """Four synthetic requests from OpenAI Cookbook #3557, at half price.

    A missing count permits any cached prefix from zero to the request length.
    Bounds are input-only savings relative to four uncached 900-token prompts.
    """
    lengths = (1792, 1024, 896, 688)
    base, expanded = 4 * 900, sum(lengths)
    pairs = list(zip(lengths, cached, strict=True))
    if any(
        h is not None and (type(h) is not int or not 0 <= h <= n)
        for n, h in pairs
    ):
        raise ValueError("invalid cached token count")
    lower = sum(h for _, h in pairs if h is not None)
    upper = lower + sum(n for n, h in pairs if h is None)
    return {
        "break_even_cached_tokens": 2 * (expanded - base),
        "hits_if_complete": (
            sum(h > 0 for _, h in pairs) if lower == upper else None
        ),
        "cached_tokens": [lower, upper],
        "input_saving_pct": [
            prefix_price_saving(base, expanded, h / expanded, 0.5)
            for h in (lower, upper)
        ],
    }


def flash_chunk(logical_bytes):
    """3FS #507. One 4+2 EC object, 4 KiB direct I/O per-fragment alignment."""
    if type(logical_bytes) is not int or logical_bytes <= 0:
        raise ValueError("expected positive integer bytes")
    fragment = (logical_bytes + 3) // 4
    chunk = (fragment + 4095) // 4096 * 4096
    return {
        "logical_B": logical_bytes,
        "fragment_B": fragment,
        "chunk_B": chunk,
        "six_chunks_B": 6 * chunk,
    }


def mimic_config(pattern, context):
    """Logical KV elements in a single sequence, assuming a bounded SWA ring."""
    global_layers = [i for i, value in enumerate(pattern) if value == "0"]
    local = pattern.count("1")
    if local + len(global_layers) != 48 or len(pattern) != 48 or context <= 0:
        raise ValueError("invalid layer layout or context")
    kv = (192 + 128) * (
        4 * len(global_layers) * context + 8 * local * min(128, context)
    )
    return {"global_layers": global_layers, "local_count": local, "kv_elements": kv}


def clocks(typing, warm, foreground):
    return {"call": foreground, "submission": max(0, warm - typing) + foreground}


def compute():
    summaries = json.loads((ROOT / "results/summary.json").read_text())
    nominal = json.loads((ROOT.parent / "exp014a/results.json").read_text())[
        "nominal_blocks"
    ]
    measured = {
        "deepseek": {
            "smallpond_TiB_min": round(110.5 * 60 / (30 * 60 + 14), 4),
            "replicated_peak_GiB_s": 230.05 * 2,
            "one_job_logical_checkpoint_MiB_s_at_5_and_20_min": [
                round(10 * 1024**2 / (60 * m), 2) for m in (5, 20)
            ],
            "stored_window_B": 20 * 134 * 528,
            "bounded_over_exact_decoder_replay_positions": 128 / 2560,
            "v41_nominal_fragment_KiB": nominal["V4.1-Flash"]["fragment_KiB"],
            "v41_alignment_boundary_examples_not_measured": [
                flash_chunk(112 * 1024 + delta) for delta in (0, 1)
            ],
        },
        "minimax": {
            "worst_layer_miss_drop_pct": round(
                100 * (1 - (100 - 89.3) / (100 - 85.2)), 3
            ),
            "chained_submit_speedup": round(55.26 / 16.22, 3),
            "batch_latency_drop_pct": round(100 * (1 - 110.11 / 151.39), 3),
            "extrapolated_ms_at_66_layers": [
                round(us * 66 / 1000, 4) for us in (16, 75.2)
            ],
        },
        "kimi": {},
        "qwen": {
            "main_compress_and_mock_pct": [
                round(100 * cached / total, 3)
                for cached, total in [(18944, 19627), (18944, 20409), (28032, 29034)]
            ],
            "uncached_difference": (20409 - 18944) - (19627 - 18944),
        },
        "glm": {
            "context_k": [10, 60, 120, 200],
            "prefill_speedup": [
                round(a / b, 3)
                for a, b in zip([0.57, 3.38, 8.57, 19.5], [0.45, 2.59, 5.66, 10.7])
            ],
            "decode_single_speedup_200k": round(86 / 58, 3),
            "decode_full_speedup_200k": round(297 / 197, 3),
        },
        "xiaomi": {},
        "google": {
            "new_input": 322707 - 322698,
            "prompt_plus_candidates": 322707 + 215,
            "if_cached_excluded": 322707 - 322698 + 215,
            "printed_total": 322922,
        },
        "openai": {
            str(d): {
                "break_even_token_share": round((1 - 900 / 1100) / d, 5),
                "input_saving_pct_at_50_70": [
                    prefix_price_saving(900, 1100, h, d) for h in (0.5, 0.7)
                ],
            }
            for d in (0.5, 0.9)
        },
        "anthropic": {
            "api_call_reduction_pct": round(100 * (1 - 1.94 / 20.87), 2),
            "residual_wait_break_even_seconds_if_other_delays_equal": round(
                20.87 - 1.94, 2
            ),
            "synthetic_clock_example_s": clocks(3, 5, 1),
        },
    }
    measured["openai"]["request_mix"] = {
        "hit_1024": request_mix((0, 1024, 0, 0)),
        "hit_1792": request_mix((1792, 0, 0, 0)),
        "unknown_longest": request_mix((None, 0, 0, 0)),
    }
    for name in ("conversation", "toolagent"):
        d = summaries[name]["visibility"]
        measured["kimi"][name] = {
            "duplicate_references": d["complete_blocks"] - d["distinct_within_batches"],
            "duplicate_pct": round(
                100 * (1 - d["distinct_within_batches"] / d["complete_blocks"]), 3
            ),
            "batch_minus_serial_hit_tokens": d["batch_hit_tokens"]
            - d["serial_hit_tokens"],
        }
    for length in [128, 4096, 262144]:
        given = mimic_config(PATTERN, length)
        ideal = mimic_config("111110" * 8, length)
        measured["xiaomi"][str(length)] = {
            "released": given,
            "schematic": ideal,
            "relative_delta_pct": round(
                100 * (given["kv_elements"] / ideal["kv_elements"] - 1), 4
            ),
        }
    return measured


if __name__ == "__main__":
    print(json.dumps(compute(), indent=2))
