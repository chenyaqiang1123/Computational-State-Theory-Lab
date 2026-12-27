"""Read static public artifacts. The analysis never runs logged actions."""

import json
import re
import sys
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from struct import Struct

ROOT = Path(__file__).parent
MODELS = {
    "gemini": "20250726_mini-v1.0.0_gemini-2.5-pro",
    "qwen": "20250802_mini-v1.0.0_qwen3-coder-480b-a35b-instruct",
}
TAG = re.compile(r"\A<returncode>([+-]?[0-9]+)</returncode>")
MISSING = -(1 << 63)
FORMAT = Struct(">32sQqQQ")


@dataclass(frozen=True)
class Trace:
    task: str
    origin: bytes
    ends: tuple
    codes: tuple

    def __post_init__(self):
        if len(self.origin) != 32 or not re.fullmatch("[a-zA-Z0-9_-]+", self.task):
            raise ValueError("invalid provenance")
        last = 0
        for end, code in zip(self.ends, self.codes, strict=True):
            if type(end) is not int or not last < end < 2**64:
                raise ValueError("invalid offsets")
            if code is not None and (
                type(code) is not int or not MISSING < code < 2**63
            ):
                raise ValueError("invalid return code")
            last = end

    def rows(self):
        begin = 0
        for step, (end, code) in enumerate(zip(self.ends, self.codes, strict=True)):
            yield FORMAT.pack(
                self.origin, step, MISSING if code is None else code, begin, end
            )
            begin = end


def derive(messages):
    total = 0
    positions = []
    for m in messages:
        fields = [m["role"], m["content"]]
        if not all(isinstance(x, str) for x in fields):
            raise ValueError("text schema required")
        total += (
            len(json.dumps(fields, separators=(",", ":"), ensure_ascii=False).encode())
            + 1
        )
        positions.append(total)
    rows = []
    for i, m in enumerate(messages):
        if m["role"] != "assistant":
            continue
        j = i
        code = None
        if i + 1 < len(messages) and messages[i + 1]["role"] == "user":
            j += 1
            hit = TAG.match(messages[j]["content"])
            if hit:
                code = int(hit[1])
        rows.append([positions[j], code])
    return rows


def extract(root, out):
    out.mkdir(parents=True, exist_ok=False)
    for model in MODELS:
        with (out / f"{model}.jsonl").open("x") as f:
            for path in sorted((root / model).glob("*.traj.json")):
                task = path.name.removesuffix(".traj.json")
                data = path.read_bytes()
                obj = json.loads(data)
                if obj["instance_id"] != task:
                    raise ValueError("task mismatch")
                record = [task, sha256(data).hexdigest(), derive(obj["messages"])]
                f.write(json.dumps(record, separators=(",", ":")) + "\n")
    return read(out)


def read(folder):
    panels = {}
    for model in MODELS:
        traces = []
        with (folder / f"{model}.jsonl").open() as f:
            for line in f:
                task, origin, rows = json.loads(line)
                ends = tuple(end for end, _ in rows)
                codes = tuple(code for _, code in rows)
                traces.append(Trace(task, bytes.fromhex(origin), ends, codes))
        panels[model] = traces
    a, b = ([t.task for t in ts] for ts in panels.values())
    if a != b or len(a) != 500 or len(set(a)) != len(a):
        raise ValueError("500 paired tasks required")
    return panels


if __name__ == "__main__":
    for name, items in extract(*map(Path, sys.argv[1:])).items():
        print(name, len(items), sum(len(t.ends) for t in items))
