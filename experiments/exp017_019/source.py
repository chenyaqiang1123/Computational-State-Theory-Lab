"""Extract minimal statistics from static trajectory JSON. No tools are executed."""

import heapq
import json
import re
import sys
from dataclasses import dataclass
from hashlib import sha256
from itertools import groupby
from pathlib import Path
from random import Random

ROOT = Path(__file__).parent
SLUGS = {
    "gpt": "20250726_mini-v1.0.0_gpt-4.1-2025-04-14",
    "claude": "20250726_mini-v1.0.0_claude-sonnet-4-20250514",
}
PAGE = 2048
STATUS = re.compile(r"\A<returncode>([+-]?[0-9]+)</returncode>")
MISSING = -(1 << 63)


@dataclass(frozen=True)
class Turn:
    start: int
    end: int
    generated: int
    status: int | None


@dataclass(frozen=True)
class Session:
    task: str
    digest: str
    turns: tuple[Turn, ...]


def text_content(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(
        isinstance(x, dict)
        and x.get("type") == "text"
        and isinstance(x.get("text"), str)
        for x in value
    ):
        return "".join(x["text"] for x in value)
    raise ValueError("non-text message")


def parse(messages):
    offsets = [0]
    for m in messages:
        pair = [m["role"], m["content"]]
        text_content(pair[1])
        if not isinstance(pair[0], str):
            raise TypeError("non-text message")
        offsets.append(
            offsets[-1]
            + 1
            + len(json.dumps(pair, ensure_ascii=False, separators=(",", ":")).encode())
        )
    for i, m in enumerate(messages):
        if m["role"] != "assistant":
            continue
        j = i + 1
        code = None
        if j < len(messages) and messages[j]["role"] == "user":
            match = STATUS.match(text_content(messages[j]["content"]))
            if match:
                code = int(match[1])
            j += 1
        yield [offsets[i], offsets[j], len(text_content(m["content"]).encode()), code]


def validate(s):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", s.task) or not re.fullmatch(
        "[0-9a-f]{64}", s.digest
    ):
        raise ValueError("bad provenance")
    last = 0
    for t in s.turns:
        if not all(type(v) is int for v in (t.start, t.end, t.generated)) or not (
            last <= t.start < t.end and 0 <= t.generated <= t.end - t.start
        ):
            raise ValueError("invalid turn bounds")
        if t.status is not None and (
            type(t.status) is not int or not MISSING < t.status < 2**63
        ):
            raise ValueError("invalid code")
        last = t.end


def extract(folder, out):
    out.mkdir(parents=True, exist_ok=False)
    for name in SLUGS:
        paths = sorted(
            (folder / name).glob("*.traj.json"),
            key=lambda p: p.name.removesuffix(".traj.json"),
        )
        with (out / f"{name}.jsonl").open("x") as stream:
            for path in paths:
                raw = path.read_bytes()
                obj = json.loads(raw)
                task = path.name.removesuffix(".traj.json")
                if obj["instance_id"] != task:
                    raise ValueError("instance mismatch")
                record = [task, sha256(raw).hexdigest(), list(parse(obj["messages"]))]
                stream.write(json.dumps(record, separators=(",", ":")) + "\n")
    return load(out)


def load(root):
    data = {}
    for name in SLUGS:
        sessions = []
        with (root / f"{name}.jsonl").open() as f:
            for line in f:
                task, digest, rows = json.loads(line)
                s = Session(task, digest, tuple(Turn(*r) for r in rows))
                validate(s)
                sessions.append(s)
        data[name] = sessions
    names = [[s.task for s in series] for series in data.values()]
    if (
        names[0] != names[1]
        or names[0] != sorted(set(names[0]))
        or len(names[0]) != 500
    ):
        raise ValueError("500 paired tasks required")
    for series in data.values():
        Random(17019).shuffle(series)
    return data


def schedule(sessions, slots):
    if slots <= 0:
        raise ValueError("no slots")
    idle = [0] * slots
    calls = []
    for sid, session in enumerate(sessions):
        now = heapq.heappop(idle)
        for t in session.turns:
            calls.append((now, sid, t.start))
            now += 1 + t.generated // 256
        heapq.heappush(idle, now)
    paths = {}
    cursor = 0
    for tick, group in groupby(sorted(calls), key=lambda x: x[0]):
        rows = []
        for _, sid, start in group:
            path = paths.get(sid, ())
            n = start // PAGE - len(path)
            if n < 0:
                raise ValueError("nonmonotonic transcript")
            paths[sid] = path + tuple(range(cursor, cursor + n))
            cursor += n
            rows.append((start, paths[sid]))
        yield tick, rows


if __name__ == "__main__":
    data = extract(*map(Path, sys.argv[1:]))
    for name, sessions in data.items():
        print(name, len(sessions), sum(len(s.turns) for s in sessions))
