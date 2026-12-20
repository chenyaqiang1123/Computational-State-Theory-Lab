"""Static code size and canonical metadata examples, outside the timed path."""

import inspect
import json
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from cst import capabilities, federation
from experiments import direct_recovery as baseline
from experiments.exp010 import RULES, Trial


def lines(source):
    return sum(
        bool(line.strip()) and not line.lstrip().startswith("#")
        for line in inspect.getsource(source).splitlines()
    )


def size(obj):
    return len(
        json.dumps(
            obj,
            sort_keys=True,
            separators=(",", ":"),
            default=lambda x: (
                sorted(x)
                if isinstance(x, frozenset)
                else x.isoformat(timespec="microseconds")
            ),
        ).encode()
    )


def profile():
    with TemporaryDirectory() as d:
        t = Trial(Path(d))
        plan = t.plan
        evidence = [
            asdict(t.managers[ref.manager].validate(ref, plan.tenant, plan.plan_id))
            for ref in plan.artifacts
        ]
        return {
            "compact_json_bytes": {
                "plan": size(asdict(plan)),
                "two_capabilities": size(
                    [asdict(m.capabilities) for m in t.managers.values()]
                ),
                "two_observations": size(evidence),
                "independent_workflow_requirements": size(asdict(RULES)),
            },
            "nonblank_noncomment_lines": {
                "A": lines(baseline.local),
                "B_including_G_switch": sum(
                    map(
                        lines,
                        (
                            baseline._workflow,
                            baseline._effects,
                            baseline._check_observation,
                            baseline.direct,
                        ),
                    )
                ),
                "C_library_including_types": lines(federation) + lines(capabilities),
            },
        }


if __name__ == "__main__":
    print(json.dumps(profile(), indent=2))
