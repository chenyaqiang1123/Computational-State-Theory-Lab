# EXP-031：两层独立持久化水位的边界

96 单元 = R01–R06 × N/A/L/B × Q0–Q3；每单元 61 字段由独立审计从动作、timeline、真实 SQLite 快照重算，并与 [protocol.md](protocol.md) 的冻结 `EXPECTATIONS_JSON` 逐项比较。H34a–d 均为“支持”，两轮 `PASS`、`failures=[]`；这仅复现预注册边界，**不是生产修复或安全批准**。

## 勘误（Erratum，R29 评审 P3-1）

[protocol.md 第 32 行](protocol.md#L32)（承自设计报告）正文把 `S31_costs` 中 B 的最大 lease 观测推高写为 400,000,000 ns；归档实际为 **auth/lease 均 700,000,000 ns**：`S31_costs.B.max_auth_obs_push_ns = max_lease_obs_push_ns = 700,000,000`。B 在 R01 restart 后首步 `set5` 同时推高两层，R01/B 的 Q0–Q3 单元均 `layer_gap_max_ns=0`。

**冻结 JSON、归档、harness/audit 实现均正确，错误仅在 protocol 正文叙述。** `protocol.md` 是 pinned 预注册文档，不事后修改；以冻结 JSON + 归档为准。P3-2 的 R03 正文歧义已在下文“冻结 JSON 优先于正文歧义”披露。

## 复现与结果

```sh
PY=/Users/jason.chen/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3
"$PY" -m experiments.exp031 --protocol-check
"$PY" -m experiments.exp031 --out experiments/exp031/results --runs 2
"$PY" -m unittest tests.test_exp031 -v
OUT=$(mktemp -d)
"$PY" -m experiments.exp031 --out "$OUT" --runs 2
cmp experiments/exp031/results/raw.jsonl "$OUT/raw.jsonl"
cmp experiments/exp031/results/summary.json "$OUT/summary.json"
```

归档使用 Python 3.12.14 / SQLite 3.53.1；摘要依赖 SQLite 文件字节，其他 SQLite 版本的实时测试只比较独立 oracle、结构和同环境重复运行。`--runs 1` 或两轮签名不一致为 `INDETERMINATE`。归档独立复算可调用 `experiments.exp031.audit.audit_record` 和 `summarize`，该模块不导入 `cst` 或 harness。

两层先后写入、独立恢复；每个箭头表示独立提交，不表示跨库事务：

```text
业务观测：authority → lease
  authority hwm → watermark_auth.db  → authority.db / wm_epoch['authority']
  lease hwm     → watermark_lease.db → authority.db / wm_epoch['lease']
恢复：每层独立校验 → ok 加载该层值；失败仅该层 fail-open 归 T0
```

N 不持久化，A 仅 authority，L 仅 lease，B 两层独立持久化；四臂均有进程内单调水位。每层独立 `gen=max(local_gen, anchor_epoch)+1`，store 原地覆盖提交后才更新该层锚点。`persist_writes` 只计 store 与锚点均提交的层写入。失败层不重置、不阻断、不继承另一层。

R01 是干净对照；R02 在 lease `mid_write` 留下部分写入；R03 在 authority `pre_anchor` 留下 store/锚点代次不一致；R04 删除 authority 文件；R05 同时损坏持久化层；R06 先令 lease stale，再损坏 authority。每脚本两次 restart，恢复后的合法 store 不追回之前的 WVR、extension 或 resurrection。测试包含忽略 lease、交换层次、只加载 authority、错误跨层 reset、删除锚点更新、忽略部分写、stale no-op、错误计量故障、篡改期望和证据等可失败变异。

冻结 JSON 优先于正文歧义：R03 场景说明中“A 的 set12 正常完成”与同段故障定义及 JSON 冲突，实际 A 触发 authority `pre_anchor`，`first_status_auth=4`、`write_faults=1`。R03 L 的 Q1 因 lease 门控 `WVR=0`，其他 Q 的 WVR=1。实现保留冻结 JSON 全部 96×61 值，没有修改或裁剪期望。事件层名沿原型使用 `auth`，SQLite 的实际键严格为 `authority`；不存在 `combined` 键。

| 臂 | WVR | resurrection | extension (ns) | 成功层写入 | 尝试 | 故障 | fail-open restarts | repaired | final valid |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| N | 24 | 8 | 11,200,000,000 | 0 | 0 | 0 | 0 | 0 | 0 |
| A | 12 | 8 | 10,800,000,000 | 64 | 68 | 4 | 16 | 12 | 20 |
| L | 22 | 4 | 5,200,000,000 | 64 | 68 | 4 | 12 | 12 | 24 |
| B | 12 | 4 | 5,200,000,000 | 124 | 132 | 8 | 24 | 16 | 20 |

完整分解及观测推高/层间差距见 [summary.json](results/summary.json) 的 `S31_decomposition`、`S31_costs`。两次签名均为 `7a33935a501a298d66cd32fb42f4435c737b490a5da5c0e7727a5eced14d9165`，与设计原型一致。

禁止外推：确定性单进程、整数步、每 cell 独立目录，使用真实 `SQLiteArtifactManager`/`ArtifactRef`、SQLite 文件和 SHA-256，但没有 sleep、RNG、线程、子进程或网络。未覆盖真实断电、文件系统撕裂、WAL/fsync、并发、多实例、跨层/跨库原子性、exactly-once、性能或生产安全/活性保证。生产持久化高水位和多实例共享水位仍 defer；本实验没有修改 `cst/`、RFC 或生产恢复协议。

验证记录：`--protocol-check` 通过；15 条 EXP-031 测试通过，`sqlite3.sqlite_version='3.40.0'` 兼容模拟同样 15 条通过；项目 venv 全量 315 条通过（skipped=10）；独立临时目录两轮生成与归档 `cmp` 一致；手动探针返回 `CST_R29_EXP031_OK`。82 个受保护的 EXP-021–030 文件 SHA-256 与 HEAD 一致。

| 归档 | 行数 | 字节 | SHA-256 |
|---|---:|---:|---|
| raw.jsonl | 96 | 904074 | `d3cde9066b33caeadef034c885a805adaeef464657eb0db52130f63f7de4452a` |
| summary.json | 12796 | 354998 | `e8047097812a03fb17879f3bf0b5a935f3721919498866f92e605fcf1127a7b6` |
