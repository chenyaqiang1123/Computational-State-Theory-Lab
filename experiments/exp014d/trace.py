"""Verify pinned Bailian traces and convert 16-token hashes into prefix IDs."""

import json
from hashlib import sha256
from itertools import groupby
from struct import Struct

from experiments.exp014b.replay import BLOCK

REVISION = "5f7439c51ec248a0c585f7d90a41a6f57773b912"
FILES = {
    "traceA": (
        43058,
        42919,
        "07cedc9ed8aff301994ac68ed4aede8123b7603673575eeba9dd677de663db17",
    ),
    "traceB": (
        172800,
        170573,
        "68e3f98e2d601d60d0abf4b89bc8a3654372abab7b1cde6373a13d0054379d59",
    ),
    "thinking": (
        10812,
        10769,
        "41ac36d9d1b54d084eeb6b05e9d142ba9d02f8bf79cfc9fff418d8ab7cdee906",
    ),
    "coder": (
        43011,
        42884,
        "3d74974cebb7bccb69b1ca6ea210a44d9a3033443c0271ed015327284dea1aff",
    ),
}
WIDTH = BLOCK // 16
PACK = Struct(f">{WIDTH}I")


def batches(records):
    index = {}
    previous = -1
    for ts, group in groupby(records, key=lambda r: r["timestamp"]):
        if not ts > previous:
            raise ValueError("out-of-order timestamp")
        previous = ts
        rows = []
        for row in group:
            n, ids = row["input_length"], row["hash_ids"]
            if type(n) is not int or n < 0 or len(ids) != (n + 15) // 16:
                raise ValueError("invalid token count")
            if any(type(k) is not int or not 0 <= k < 2**32 for k in ids):
                raise ValueError("invalid block identifier")
            path = []
            parent = -1
            for start in range(0, (n // BLOCK) * WIDTH, WIDTH):
                key = (parent, PACK.pack(*ids[start : start + WIDTH]))
                parent = index.setdefault(key, len(index))
                path.append(parent)
            rows.append((n, tuple(path)))
        yield ts, rows


def load(root, name):
    count, ticks, expected = FILES[name]
    path = root / f"qwen_{name}_blksz_16.jsonl"
    with path.open("rb") as f:
        digest = sha256()
        for chunk in iter(lambda: f.read(2**20), b""):
            digest.update(chunk)
        if digest.hexdigest() != expected:
            raise ValueError(f"wrong file digest for {name}")
        f.seek(0)
        series = list(batches(map(json.loads, f)))
    if len(series) != ticks or sum(len(rows) for _, rows in series) != count:
        raise ValueError(f"wrong trace shape for {name}")
    return series
