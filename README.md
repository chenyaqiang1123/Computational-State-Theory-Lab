# CST Lab — Computational State Theory / 计算状态理论

Computational State Theory and Engineering Lab: Exploring the unified optimization of computational states across time, space, energy, and information.

Research and engineering of state-centric computing. Status: v0.1.0 draft, not a validated theory or production runtime.

## Research question
Under what semantic, resource and workload constraints is retaining, transforming, moving or recomputing a state optimal?

Academic track: formal semantics, related work, falsifiable hypotheses, reproducible experiments. Engineering track: state descriptors, policy simulator, real adapters, then distributed placement. No kernel changes until measured evidence warrants them.

## Reproduce
Run `python -m unittest discover -s tests -v` and `python experiments/exp001.py` from repository root. Python 3.10+, standard library only. CI checks both tests and committed result reproducibility; a configured workflow is not evidence of a passing run.

## Governance and licensing
Initial v0.1 import and release-readiness changes directly to main by owner authorization; subsequent research uses feature branches → review → tests → merge → version tag.
Code: [MIT](LICENSE). Original research documentation: [CC BY 4.0](LICENSE-DOCS.md).
Next research cycle: [v0.2 roadmap](docs/roadmap-v0.2.md).
