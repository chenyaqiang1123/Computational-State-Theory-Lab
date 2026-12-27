"""LMCache Agentic Traces. Only the optional raw extractor requires PyArrow."""

import csv
import heapq
import json
import sys
from hashlib import sha256
from itertools import groupby
from pathlib import Path

REVISION = "565e5655d2e4b6cba0865a0e1d60b09ed2dfcdf0"
DIGESTS = (
    "7d8fde279e899c0cd97e1b4b73dd2a0d76132c533e77ac1cdd310494710d7447",
    "594c934498c9d099e75f9d3332feaaed3587b8b0b8eeb5063e79514cc2aedc8f",
    "476b661879f28732bf5c56af4887666194b4f489a1128af59e58bdbfdf6d1ccc",
    "ca61176d73e4de62e273983a44531ceeacb251405f8db3b92a791d9343e2c66f",
    "a59fe71cf84ae0beb460cabb4edfd3e04f7da945c5d6777ae5df18716eceab71",
)
BLOCK = 2048
HEADER = ("session", "shared", "blocks", "wait_ms", "output_tokens")


def extract(root):
    import pyarrow.parquet as pq

    for i, digest in enumerate(DIGESTS):
        path = root / f"part{i}"
        check = sha256()
        with path.open("rb") as f:
            for buf in iter(lambda: f.read(2**20), b""):
                check.update(buf)
        if check.hexdigest() != digest:
            raise ValueError(f"unexpected partition {i}")
        for batch in pq.ParquetFile(path).iter_batches(batch_size=32):
            yield from batch.to_pylist()


def derive(records):
    seen, previous = {}, {}
    for row in records:
        sid = seen.setdefault(row["session_id"], len(seen))
        payload = b"".join(
            json.dumps(
                msg, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode()
            + b"\n"
            for msg in row["input"]
        )
        prior = previous.get(sid, b"")
        n = len(payload) // BLOCK
        common = min(n, len(prior) // BLOCK)
        if not payload.startswith(prior[: common * BLOCK]):
            for j in range(common):
                s = slice(j * BLOCK, (j + 1) * BLOCK)
                if prior[s] != payload[s]:
                    common = j
                    break
        previous[sid] = payload
        yield sid, common, n, round(1000 * row["pre_gap"]), row["output_length"]


def read(path):
    with path.open() as stream:
        rows = csv.reader(stream)
        if tuple(next(rows)) != HEADER:
            raise ValueError("incorrect header")
        sessions = []
        for row in rows:
            sid, same, n, wait, output = map(int, row)
            if sid < 0 or sid > len(sessions) or min(same, n, wait, output) < 0:
                raise ValueError("invalid session field")
            if sid == len(sessions):
                sessions.append([])
            turns = sessions[sid]
            if same > min(n, turns[-1][1] if turns else 0):
                raise ValueError("invalid prefix")
            turns.append((same, n, wait, output))
    return sessions


def schedule(sessions, slots):
    if slots <= 0:
        raise ValueError("invalid slot count")
    idle = [0] * slots
    calls = []
    for sid, turns in enumerate(sessions):
        now = heapq.heappop(idle)
        for i, (same, n, wait, output) in enumerate(turns):
            now += wait
            calls.append((now, sid, i, same, n))
            now += 100 + 20 * output
        heapq.heappush(idle, now)
    # Assign IDs in time order. The legacy cache never uses length for decisions.
    previous, cursor = {}, 0
    for time, group in groupby(sorted(calls), key=lambda x: x[0]):
        rows = []
        for _, sid, _, same, n in group:
            path = previous.get(sid, ())[:same] + tuple(
                range(cursor, cursor + n - same)
            )
            previous[sid] = path
            cursor += n - same
            rows.append((n * BLOCK, path))
        yield time, rows


if __name__ == "__main__":
    root, out = map(Path, sys.argv[1:])
    with out.open("x", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows(derive(extract(root)))
    sessions = read(out)
    print(len(sessions), sum(map(len, sessions)), sha256(out.read_bytes()).hexdigest())
