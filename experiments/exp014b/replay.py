"""Build a policy-independent stream of eligible degraded reads from a prefix cache."""

import json
from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from itertools import groupby
from pathlib import Path
from random import Random

REVISION = "250852ef483f08e80e26610ca5cf0bcff9287b87"
TRACES = {
    "conversation": (
        12031,
        "b8cbb061a85206d729d91cdc2981f43c9e0d99209dce588d3af5f7934408b9df",
    ),
    "toolagent": (
        23608,
        "48a2db1a13d3bc05e6330140c64f604ba366df20d3c9e128b5c35a01c1fa5f71",
    ),
}
BLOCK = 512
GROUPS = 8
WARM = 180
WINDOW = 200
CAPACITIES = (4096, 16384, 65536)


def read_trace(root: Path, name: str):
    count, digest = TRACES[name]
    data = (root / f"{name}_trace.jsonl").read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected input revision: {name}")
    requests = [json.loads(line) for line in data.splitlines()]
    if len(requests) != count:
        raise ValueError("request count mismatch")
    batches = list(parse(requests))
    if len(batches) != WARM + 5 * WINDOW:
        raise ValueError("time grid mismatch")
    return batches


def parse(requests):
    previous = -1
    parents = {}
    for timestamp, group in groupby(requests, key=lambda r: r["timestamp"]):
        if timestamp <= previous:
            raise ValueError("timestamps must be ordered")
        previous = timestamp
        rows = []
        for request in group:
            length, ids = request["input_length"], request["hash_ids"]
            if length < 0 or (length + BLOCK - 1) // BLOCK != len(ids):
                raise ValueError("invalid input block count")
            ids = tuple(ids[: length // BLOCK])
            parent = None
            for key in ids:
                if (
                    type(key) is not int
                    or key < 0
                    or parents.setdefault(key, parent) != parent
                ):
                    raise ValueError("ambiguous prefix identity")
                parent = key
            rows.append((length, ids))
        yield timestamp, rows


@dataclass
class Read:
    """One distinct resident block in a batch. All requests see the pre-batch state."""

    tick: int
    key: int
    prior: int
    exposures: int
    frequency: int
    requests: list[int]

    def bucket(self):
        # 0, 1, 2–3, 4–7, >=8. The current exposure is included.
        return (
            min(4, self.prior.bit_length()),
            min(4, self.exposures.bit_length()),
            self.tick >= WINDOW // 2,
        )


@dataclass
class Epoch:
    groups: list[list[Read]]
    requests: int
    hits: int
    resident: int


class PrefixLRU:
    """Flat capacity with contiguous-prefix semantics and one admission pass per batch."""

    def __init__(self, capacity):
        if capacity <= 0:
            raise ValueError("nonpositive capacity")
        self.capacity = capacity
        self.cache = OrderedDict()
        self.hit_blocks = self.inputs = self.requests = self.present = self.full = 0

    def epoch(self, batches, placement):
        # Every group is one independent fault scenario using exactly the same cache.
        prior = dict(self.cache)
        exposures = defaultdict(int)
        groups = [[] for _ in range(GROUPS)]
        before = self.hit_blocks
        rid = 0
        resident = len(self.cache)
        for tick, (_, rows) in enumerate(batches):
            reads = defaultdict(list)
            for length, path in rows:
                self.inputs += length
                self.full += len(path)
                open_prefix = True
                for key in path:
                    if key not in self.cache:
                        open_prefix = False
                        continue
                    self.present += 1
                    if open_prefix:
                        self.hit_blocks += 1
                        self.cache[key] += 1
                        if key in prior:
                            reads[key].append(rid)
                rid += 1
            for key, users in reads.items():
                exposures[key] += 1
                groups[placement[key]].append(
                    Read(tick, key, prior[key], exposures[key], self.cache[key], users)
                )
            for _, path in rows:
                for key in reversed(path):
                    if key in self.cache:
                        self.cache.move_to_end(key)
                    else:
                        self.cache[key] = 0
                        if len(self.cache) > self.capacity:
                            old, _ = self.cache.popitem(last=False)
                            # An evicted and recreated key is a fresh healthy incarnation.
                            prior.pop(old, None)
        self.requests += rid
        return Epoch(groups, rid, self.hit_blocks - before, resident)


def replay(batches, capacity, placement_seed=14002):
    # Sequential pseudorandom mapping indexed by public integer ID. Appending
    # new IDs cannot change any previously assigned group.
    max_id = max(key for _, rows in batches for _, ids in rows for key in ids)
    rng = Random(placement_seed)
    placement = [rng.randrange(GROUPS) for _ in range(max_id + 1)]
    cache = PrefixLRU(capacity)
    cache.epoch(batches[:WARM], placement)
    epochs = [
        cache.epoch(batches[t : t + WINDOW], placement)
        for t in range(WARM, len(batches), WINDOW)
    ]
    stats = {
        "requests": cache.requests,
        "batches": len(batches),
        "last_ms": batches[-1][0],
        "input_tokens": cache.inputs,
        "full_blocks": cache.full,
        "usable_hit_tokens": cache.hit_blocks * BLOCK,
        "unusable_resident_tokens": (cache.present - cache.hit_blocks) * BLOCK,
        "hit_percent": round(100 * BLOCK * cache.hit_blocks / cache.inputs, 4),
        "epochs": [
            {
                "requests": e.requests,
                "resident": e.resident,
                "hit_tokens": e.hits * BLOCK,
            }
            for e in epochs
        ],
    }
    return stats, epochs
