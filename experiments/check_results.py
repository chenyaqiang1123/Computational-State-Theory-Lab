"""Compare JSON snapshots recursively and fail with the first differing path."""
import json
import math
from pathlib import Path
import sys


def check(expected, actual, path="$"):
    if type(expected) is dict and type(actual) is dict and expected.keys() == actual.keys():
        for key in expected:
            check(expected[key], actual[key], f"{path}.{key}")
    elif type(expected) is list and type(actual) is list and len(expected) == len(actual):
        for i, (left, right) in enumerate(zip(expected, actual)):
            check(left, right, f"{path}[{i}]")
    elif type(expected) in (int, float) and type(actual) in (int, float):
        if not (math.isfinite(expected) and math.isfinite(actual)
                and math.isclose(expected, actual, rel_tol=0, abs_tol=1e-12)):
            raise ValueError(f"{path}: expected {expected!r}, got {actual!r}")
    elif type(expected) is not type(actual) or expected != actual:
        raise ValueError(f"{path}: expected {expected!r}, got {actual!r}")


if __name__ == "__main__":
    expected, actual = (json.loads(Path(name).read_text()) for name in sys.argv[1:])
    check(expected, actual)
    print("Result snapshot matches.")
