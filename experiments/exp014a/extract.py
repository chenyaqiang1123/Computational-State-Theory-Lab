"""Rebuild small numeric fixtures from the pinned 3FS paper, without copying the PDF."""

import argparse
import csv
import json
import re
from bisect import bisect_right
from hashlib import sha256
from pathlib import Path
from statistics import mean, median

SOURCE = "1ef19c8e60e3f6f5efdaa95c640c5ca7969bfc03"
PDF_SHA256 = "cb4eac527ab41f347bb55f63a93ed1ae3ee6718418e6ade718c9438fedd477f1"


def interpolate(points, n):
    """Reconstruct a uniform plot grid from simplified vector paths."""
    if len(points) < 2 or n < 2:
        raise ValueError("missing plot")
    # Simplified Fig.7 paths can draw a local extremum out of time order.
    points = sorted(points)
    x0 = points[0][0]
    span = points[-1][0] - x0
    if span <= 0:
        raise ValueError("reversed time axis")
    xs = []
    for x, y in points:
        t = (x - x0) * (n - 1) / span
        i = round(t)
        if abs(t - i) > 0.005:
            raise ValueError("unrecognized grid")
        if xs and i <= xs[-1]:
            raise ValueError("duplicate time")
        xs.append(i)
    out = []
    for i in range(n):
        j = min(bisect_right(xs, i) - 1, len(xs) - 2)
        a, b = points[j][1], points[j + 1][1]
        out.append(a + (b - a) * (i - xs[j]) / (xs[j + 1] - xs[j]))
    return out


def series(drawings, index, n, zero, upper, scale, offset=0):
    # Path indices, tick marks and legend checked on p.11, PyMuPDF 1.26.6.
    path = drawings[index]["items"]
    if not all(item[0] == "l" for item in path):
        raise ValueError("expected polyline")
    xy = [path[0][1]] + [item[2] for item in path]
    return interpolate(
        [(x, offset + (zero - y) * scale / (zero - upper)) for x, y in xy], n
    )


def extract(path, out):
    data = path.read_bytes()
    if sha256(data).hexdigest() != PDF_SHA256:
        raise ValueError("wrong 3FS PDF revision")
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        pages = [" ".join(p.get_text().split()) for p in pdf]
        drawings = pdf[10].get_drawings()
    gaps = {}
    for model, channel, values in re.findall(
        r"V4([FP]) \((API|Chat)\) ((?:[\d,]+ ){4}[\d,]+)", pages[2]
    ):
        # The last row may end at a table label, independent of whitespace layout.
        gaps[model + "_" + channel.lower()] = [
            int(v.replace(",", "")) for v in values.split()
        ]
    if len(gaps) != 4:
        raise ValueError("table 2 parse")
    for page, anchors in (
        (2, ["2% for DeepSeek-V4.1"]),
        (3, ["95% to 99%", "57%"]),
        (10, ["440 KiB", "630 KiB", "112 KiB", "10+2 EC", "4+2 EC"]),
        (11, ["2.7 days", "7.7 days", "14.7 ms", "530 GiB/s", "858 GiB/s"]),
    ):
        if not all(a in pages[page - 1] for a in anchors):
            raise ValueError(f"page {page} mismatch")
    read, write = [series(drawings, i, 8640, 150.36008, 86.62086, 10) for i in (42, 43)]
    latency = series(drawings, 133, 1440, 235.01120, 183.80618, 100)
    hits = [
        series(drawings, i, 336, 152.86511, 77.55731, 10, 90) for i in (234, 235, 236)
    ]
    ttls = [series(drawings, i, 336, 238.716, 165.83749, 300) for i in (330, 331, 332)]
    # Flags retain original vector knots for a no-lookahead carry-forward run.
    knots = []
    for index in (234, 235, 330, 331):
        items = drawings[index]["items"]
        x0 = items[0][1][0]
        width = items[-1][2][0] - x0
        knots.append({0} | {round((it[2][0] - x0) * 335 / width) for it in items})
    facts = {
        "source_commit": SOURCE,
        "pdf_sha256": PDF_SHA256,
        "table2_seconds_p50_p90_p95_p99_p999": gaps,
        "figure7_approx": {
            "read_mean_TiB_s": round(mean(read), 4),
            "read_peak_TiB_s": round(max(read), 4),
            "write_mean_GiB_s": round(mean(write) * 1024, 3),
            "write_peak_GiB_s": round(max(write) * 1024, 3),
            "median_of_read_p50_ms": round(median(latency), 4),
        },
        "paper": {
            "pricing_hit_to_miss": 0.02,
            "hit_pair": [0.95, 0.99],
            "observed_floor_days": {"api": 2.7, "chat": 7.7},
            "capacity_PiB": 100,
            "avg_write_GiB_s": 530,
            # Nominal logical CSA/HCA block KiB, data shards, parity shards.
            "blocks": {
                "V4-Flash": [440, 10, 2],
                "V4-Pro": [630, 10, 2],
                "V4.1-Flash": [112, 4, 2],
            },
        },
    }
    out.mkdir(parents=True, exist_ok=True)
    with (out / "figure8.csv").open("x", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            [
                "slot",
                "flash_chat_pct",
                "flash_api_pct",
                "pro_pct",
                "flash_chat_floor_h",
                "flash_api_floor_h",
                "pro_chat_floor_h",
                "knots_chat_api_hit_then_floor",
            ]
        )
        for i, row in enumerate(zip(*hits, *ttls)):
            flags = "".join("1" if i in points else "0" for points in knots)
            writer.writerow([i] + [f"{v:.3f}" for v in row] + [flags])
    with (out / "facts.json").open("x") as f:
        json.dump(facts, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    extract(args.pdf, args.out)
