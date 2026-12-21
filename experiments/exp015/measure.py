"""Bounded Linux benchmark. Write only inside a newly created private directory."""

import json
import mmap
import os
import platform
import subprocess
import sys
import zlib
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter_ns as clock

from experiments.exp014c.crosschecks import flash_chunk

K = 1024
SIZES = (4, 16, 28, 32, 64, 128)
ROUNDS, OPS, TRIPS = 9, 64, 8
PATHS = ("direct", "memory")
KINDS = ("periodic", "random")
RAW = 112 * K + 1
STRIDE = 128 * K


def payload(kind):
    if kind == "periodic":
        return (b"CST!" * (RAW // 4 + 1))[:RAW]
    return Random(1501).randbytes(RAW)


def transfer(fd, buf, offset, write):
    call = os.pwritev if write else os.preadv
    if call(fd, [buf], offset) != len(buf):
        raise OSError("short operation")


def io_trial(fd, size, offsets, write, src, dst):
    source = memoryview(src)[:size]
    target = memoryview(dst)[:size]
    if write:
        target[:] = bytes(size)
        for offset in offsets:
            transfer(fd, target, offset, True)
    buf = source if write else target
    t = clock()
    for offset in offsets:
        transfer(fd, buf, offset, write)
    elapsed = clock() - t
    for offset in offsets:
        transfer(fd, target, offset, False)
        if target != source:
            raise OSError("readback mismatch")
    return elapsed


def roundtrip(fd, data, codec, src, dst):
    # Copying and layout are charged to the round trip, not to codec time.
    t = clock()
    encoded = zlib.compress(data, 1) if codec else data
    cpu = clock() - t if codec else 0
    size = flash_chunk(len(encoded))["chunk_B"]
    src[: len(encoded)] = encoded
    src[len(encoded) : 4 * size] = bytes(4 * size - len(encoded))
    for j in range(6):
        i = j % 4  # placeholder parity traffic
        transfer(fd, memoryview(src)[i * size : (i + 1) * size], j * STRIDE, True)
    for i in range(4):
        transfer(fd, memoryview(dst)[i * size : (i + 1) * size], i * STRIDE, False)
    received = dst[: len(encoded)]
    before = clock()
    result = zlib.decompress(received) if codec else received
    end = clock()
    if result != data:
        raise OSError("round-trip mismatch")
    return len(encoded), cpu + (end - before if codec else 0), end - t


def bench(root, path):
    direct = path == "direct"
    fs = subprocess.check_output(
        ["findmnt", "-no", "FSTYPE", "-T", root], text=True
    ).strip()
    if direct == (fs == "tmpfs"):
        raise ValueError("expected a disk-backed path and a tmpfs mount")
    rng = Random(1502)
    samples, trips = [], []
    with (
        TemporaryDirectory(dir=root) as d,
        mmap.mmap(-1, STRIDE) as src,
        mmap.mmap(-1, STRIDE) as dst,
    ):
        fd = os.open(
            Path(d) / "file",
            os.O_CREAT | os.O_EXCL | os.O_RDWR | (os.O_DIRECT if direct else 0),
            0o600,
        )
        try:
            # A random permutation of initialized slots. Clear before timed writes.
            src[:] = rng.randbytes(STRIDE)
            for j in range(128):
                transfer(fd, src, j * STRIDE, True)
            os.fdatasync(fd)
            for size in SIZES:
                for write in (True, False):
                    io_trial(fd, size * K, [0, STRIDE], write, src, dst)
            for r in range(ROUNDS):
                src[:] = rng.randbytes(STRIDE)
                for j in range(128):
                    transfer(fd, src, j * STRIDE, True)
                os.fdatasync(fd)
                offsets = [j * STRIDE for j in rng.sample(range(128), OPS)]
                cases = [(k, w) for k in SIZES for w in (False, True)]
                rng.shuffle(cases)
                for k, w in cases:
                    elapsed = io_trial(fd, k * K, offsets, w, src, dst)
                    samples.append([r, k, "write" if w else "read", elapsed])
            data = {kind: payload(kind) for kind in KINDS}
            for r in range(ROUNDS):
                cases = [(k, c) for k in KINDS for c in (False, True)]
                rng.shuffle(cases)
                for kind, codec in cases:
                    cpu = total = 0
                    for _ in range(TRIPS):
                        n, t, dt = roundtrip(fd, data[kind], codec, src, dst)
                        cpu += t
                        total += dt
                    trips.append([r, kind, "zlib" if codec else "raw", n, cpu, total])
        finally:
            os.close(fd)
    return {"fs": fs, "io": samples, "trips": trips}


def measure(disk, ram):
    return {
        "kernel": platform.release(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "ops": OPS,
        "trips": TRIPS,
        "rounds": ROUNDS,
        "paths": {
            name: bench(root, name)
            for name, root in zip(PATHS, (disk, ram), strict=True)
        },
    }


if __name__ == "__main__":
    disk, ram, out = map(Path, sys.argv[1:])
    with out.open("x") as f:
        json.dump(measure(disk, ram), f, separators=(",", ":"))
        f.write("\n")
