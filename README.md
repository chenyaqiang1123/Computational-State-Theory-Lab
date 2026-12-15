# CST Lab — Computational State Theory / 计算状态理论

Computational State Theory and Engineering Lab: Exploring the unified optimization of computational states across time, space, energy, and information.

Research and engineering of state-centric computing. Status: v0.1.0 draft, not a validated theory or production runtime.

## Research question
Under what semantic, resource and workload constraints is retaining, transforming, moving or recomputing a state optimal?

Academic track: formal semantics, related work, falsifiable hypotheses, reproducible experiments. Engineering track: state descriptors, policy simulator, real adapters, then distributed placement. No kernel changes until measured evidence warrants them.

## Reproduce
Run `python -m unittest discover -s tests -v` and `python experiments/exp001.py` from repository root. Python 3.10+, standard library only.

Governance: initial v0.1 import directly to main by owner authorization; subsequent development uses feature branches → review → tests → merge → version tag. Existing MIT LICENSE retained; separate CC BY 4.0 licensing for research text is proposed but not yet adopted.
