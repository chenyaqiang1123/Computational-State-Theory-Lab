# EXP-028 digest erratum

The digest-prefix list frozen in `protocol.md` was produced by the design-time prototype and was placeholder evidence, not a measurement of the final SQLite `watermark.db` bytes. That list is withdrawn. The protocol itself remains byte-for-byte unchanged.

The implementation now computes the full SHA-256 directly from the real file bytes before and after mutation. The prefixes below are identical for D/F and Q0–Q3; full values are recorded in `results/raw.jsonl`.

| Scenario | Real `digest_before → digest_after` prefix |
| --- | --- |
| R01 | `78731eab → 78731eab` (no mutation) |
| R02 | `78731eab → None` |
| R03 | `78731eab → ef6d9ea5` |
| R04 | `78731eab → 3d56e99b` |
| R05 | `78731eab → 33219fda` |
| R06 | `8ef58a5a → 9a2b7c81` |

H30c's frozen criterion—digest change plus correspondence between the mutated snapshot and restart digest—is satisfied using this real evidence. The 33-tuple expectations, `EXPECTATIONS_JSON`, H30a–d criteria, and protocol text were not changed.
