"""EXP-018T. Tiny CPU training loop and a single in-flight file checkpoint."""

import json
import os
import platform
import statistics
import struct
import subprocess
import sys
import tempfile
from array import array
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from random import Random
from time import perf_counter_ns as clock

WIDTHS = (16384, 262144)
SEEDS = range(1800, 1811)
MODES = ("sync", "async")
OMIT = ("momentum", "cursor", "rng", "weights_only")


class Model:
    """Online linear regression with momentum on active features and random masking."""

    def __init__(self, n, seed):
        self.n = n
        self.seed = seed
        self.w = array("d", [0.0]) * n
        self.v = array("d", [0.0]) * n
        self.rng = Random(seed)
        self.cursor = 0
        self.step = 0

    def advance(self, count):
        losses = bytearray()
        for _ in range(count):
            x = self.cursor
            # The first coordinates are shared across samples. The others are sparse.
            active = [
                j if j < 32 else 32 + (x * 193 + j) % (self.n - 32)
                for j in range(128)
                if self.rng.random() >= 0.25
            ]
            target = ((17 * x + 11) % 31 - 15) / 16
            error = sum(self.w[j] for j in active) - target
            for j in active:
                self.v[j] = 0.8 * self.v[j] + error
                self.w[j] -= 0.001 * self.v[j]
            losses.extend(struct.pack("<d", error * error))
            self.cursor = (x + 1) % 137
            self.step += 1
        return bytes(losses)

    def freeze(self):
        # Capture all mutable values in the producer thread before training resumes.
        header = json.dumps(
            [
                1,
                sys.byteorder,
                self.n,
                self.seed,
                self.step,
                self.cursor,
                self.rng.getstate(),
            ],
            separators=(",", ":"),
        ).encode()
        return header + b"\n" + self.w.tobytes() + self.v.tobytes()

    @classmethod
    def restore(cls, data, omit=None):
        if omit is not None and omit not in OMIT:
            raise ValueError("bad ablation")
        header, _, values = data.partition(b"\n")
        version, endian, n, seed, step, cursor, rng = json.loads(header)
        if version != 1 or endian != sys.byteorder or len(values) != 16 * n or n <= 128:
            raise ValueError("incompatible state")
        obj = cls(n, seed)
        obj.step = step
        obj.w = array("d")
        obj.w.frombytes(values[: 8 * n])
        if omit not in ("momentum", "weights_only"):
            obj.v = array("d")
            obj.v.frombytes(values[8 * n :])
        if omit not in ("cursor", "weights_only"):
            obj.cursor = cursor
        if omit not in ("rng", "weights_only"):
            obj.rng.setstate((rng[0], tuple(rng[1]), rng[2]))
        return obj


def load(path):
    raw = path.read_bytes()
    if len(raw) <= 32 or sha256(raw[32:]).digest() != raw[:32]:
        raise ValueError("corrupt checkpoint")
    return Model.restore(raw[32:])


def publish(path, payload, fault=None):
    """Only used in a private, single-writer directory. Return the completion clock."""
    temp = path.with_suffix(".stage")
    expected = sha256(payload).digest()
    with temp.open("xb") as f:
        f.write(expected)
        f.write(payload if fault != "corrupt" else payload[:-1])
        f.flush()
        os.fsync(f.fileno())
    saved = temp.read_bytes()
    if saved[:32] != expected or sha256(saved[32:]).digest() != expected:
        raise ValueError("stage mismatch")
    if fault == "interrupt":
        raise InterruptedError("injected before publication")
    os.replace(temp, path)
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return clock()


def faults(root):
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        path = Path(tmp) / "committed"
        initial = Model(256, 10)
        initial.advance(1)
        before = initial.freeze()
        publish(path, before)
        initial.advance(1)
        checks = {}
        for kind, exc in (("corrupt", ValueError), ("interrupt", InterruptedError)):
            try:
                publish(path, initial.freeze(), kind)
            except exc:
                checks[kind] = load(path).freeze() == before
                path.with_suffix(".stage").unlink()
            else:
                checks[kind] = False
        path.write_bytes(path.read_bytes()[:-1])
        try:
            load(path)
        except ValueError:
            checks["damaged_load"] = True
        else:
            checks["damaged_load"] = False
        return checks


def trial(tmp, pool, n, seed, reverse=False):
    model = Model(n, seed)
    model.advance(80)
    frozen = model.freeze()
    start = clock()
    expected_losses = model.advance(20)
    plain = clock() - start
    expected_state = model.freeze()

    def compare(learner):
        loss = learner.advance(20)
        return {
            "loss_equal": loss == expected_losses,
            "state_equal": learner.freeze() == expected_state,
        }

    ablation = {omit: compare(Model.restore(frozen, omit)) for omit in OMIT}
    record = {
        "width": n,
        "seed": seed,
        "plain_ns": plain,
        "ablation": ablation,
        "snapshot_bytes": len(frozen) + 32,
        "snapshot_sha256": sha256(frozen).hexdigest(),
        "loss_sha256": sha256(expected_losses).hexdigest(),
        "state_sha256": sha256(expected_state).hexdigest(),
        "first": "async" if reverse else "sync",
    }
    # Independent trained replicas, identical step-80 contents.
    for name in MODES[::-1] if reverse else MODES:
        path = tmp / name
        current = Model(n, seed)
        current.advance(80)
        if current.freeze() != frozen:
            raise AssertionError("unequal initial state")
        start = clock()
        snapshot = current.freeze()
        if name == "sync":
            done = publish(path, snapshot)
            future = None
        else:
            future = pool.submit(publish, path, snapshot)
        released = clock()
        losses = current.advance(20)
        if future is not None:
            done = future.result()
        both = clock()
        begin = clock()
        loaded = load(path)
        end = clock()
        record[name] = {
            "stall_ns": released - start,
            "save_ns": done - start,
            "load_ns": end - begin,
            "both_ns": both - start,
            "unchanged": loaded.freeze() == frozen,
            "continued": losses == expected_losses
            and current.freeze() == expected_state,
            **compare(loaded),
        }
    return record


def measure(root):
    rows = []
    with (
        tempfile.TemporaryDirectory(dir=root) as d,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        pool.submit(int, 0).result()
        for n in WIDTHS:
            trial(Path(d), pool, n, 1799)
            for i, seed in enumerate(SEEDS):
                rows.append(trial(Path(d), pool, n, seed, reverse=bool(i % 2)))
    return {
        "python": platform.python_version(),
        "arch": platform.machine(),
        "kernel": platform.release(),
        "fs": subprocess.check_output(
            ["findmnt", "-no", "FSTYPE", "-T", root], text=True
        ).strip(),
        "faults": faults(root),
        "rows": rows,
    }


def analyze(raw):
    rows = raw["rows"]
    if [(r["width"], r["seed"]) for r in rows] != [
        (n, s) for n in WIDTHS for s in SEEDS
    ]:
        raise ValueError("incomplete or reordered sample")
    if set(raw["faults"]) != {"corrupt", "interrupt", "damaged_load"}:
        raise ValueError("missing fault")
    panels = {}
    fields = ("stall_ns", "save_ns", "load_ns", "both_ns")
    for n in WIDTHS:
        batch = [r for r in rows if r["width"] == n]
        for i, r in enumerate(batch):
            if r["first"] != MODES[i % 2] or r["plain_ns"] <= 0:
                raise ValueError("bad schedule")
            for mode in MODES:
                x = r[mode]
                if min(x[f] for f in fields) <= 0 or x["both_ns"] < max(
                    x["stall_ns"], x["save_ns"]
                ):
                    raise ValueError("clock error")
        med = statistics.median
        clocks = {
            mode: {f: med(r[mode][f] for r in batch) for f in fields} for mode in MODES
        }
        ratios = {f: med(r["async"][f] / r["sync"][f] for r in batch) for f in fields}
        matches = sum(
            all(
                r[m][k] for k in ("loss_equal", "state_equal", "unchanged", "continued")
            )
            for r in batch
            for m in MODES
        )
        divergent = {
            a: sum(not r["ablation"][a]["loss_equal"] for r in batch) for a in OMIT
        }
        panels[str(n)] = {
            "paired_ratios": ratios,
            "median_ns": clocks,
            "no_save_ns": med(r["plain_ns"] for r in batch),
            "matches": matches,
            "divergent_loss_runs": divergent,
            "performance": ratios["stall_ns"] <= 0.80
            and ratios["save_ns"] <= 1.10
            and ratios["load_ns"] <= 1.10,
            "recovery": matches == 2 * len(batch) and all(divergent.values()),
        }
    return {
        "panels": panels,
        "H18T_R": all(raw["faults"].values())
        and all(p["recovery"] for p in panels.values()),
        "H18T_P": all(p["performance"] for p in panels.values()),
    }


if __name__ == "__main__":
    root, out = map(Path, sys.argv[1:])
    out.mkdir(parents=True, exist_ok=False)
    raw = measure(root)
    (out / "trials.json").write_text(json.dumps(raw, indent=2) + "\n")
    (out / "timings.json").write_text(json.dumps(analyze(raw), indent=2) + "\n")
