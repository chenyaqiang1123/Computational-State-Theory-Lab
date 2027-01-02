# EXP-032：两层独立持久化水位 × 写入期故障与原子替换边界

实现 R36 最终复核 ACCEPT 的预注册设计 v3（`CST_EXP032_DESIGN_V3_OK`，
`t-cua-cst-exp032-design-v3.md`；初审 `t-cua-cst-exp032-review`、
复核 `t-cua-cst-exp032-recheck`，v3 纳入 E1–E5 文本勘误）。
[protocol.md](protocol.md) 在实现前冻结，保留设计的全部 75 字段语义、H35a–d 判据和
16,857 B 的 EXPECTATIONS_JSON，SHA-256：
`aea82a51ab47b76aeb6cadc76d1b7d927170156834a5f351fe90ef5e2b0f9340`。
执行只读该期望，不从观测生成期望；Leader 按任务要求先单独提交协议，再提交实现。

## 勘误（Erratum，R38 评审）：EXP-031 并非“无写入期故障”

[protocol.md](protocol.md) 正文（承自设计 v3）在第 11、13、22、82、106、203 行等处把
EXP-031 描述为“无写入期故障”“无故障两层矩阵”，并称“EXP-031 的 mid_write 从未在
写入期发生（只靠外部变异）”。这与 EXP-031 的冻结协议/README/归档不符：EXP-031 的 R02
已在原地写路径注入 lease `mid_write`（L/B 各 4 单元、`write_faults=1`、lease live
`partial(5)`；B 的 authority 层已提交，故跨层部分提交与分层保护边界已在其受控矩阵中被
观测），R03 注入 authority `pre_anchor`（A/B 各 4 单元、`first_status_auth=4`、
`anchor_lag_exposed=1`）。EXP-031 的 `write_faults` 为 A 4、L 4、B 8（N 0）。

EXP-032 的新内容不是“首次出现写入期故障”或“首次出现跨层部分提交”，而是把
**两层独立持久化 × 完整 2×2 写入策略（I/A）× 加载策略（O/C）× 四个故障点
（含 `pre_write`/`pre_rename`）**系统组合，并新增进程级 `C` 锁存外溢、完整/部分
temp 边界与 62–75 字段。`protocol.md` 是 pinned 预注册文档，不事后修改；冻结
`EXPECTATIONS_JSON`、96×75 归档、harness/audit 实现与 H35a–d 结果不受本勘误影响，
以 EXP-031 归档和本勘误为准。参见 [EXP-031 README](../exp031/README.md) 与其
`protocol.md`/`results/summary.json`。

```sh
PY=/Users/jason.chen/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3
"$PY" -m experiments.exp032 --protocol-check
"$PY" -m experiments.exp032 --out "$(mktemp -d)" --runs 2
"$PY" -m unittest tests.test_exp032 -v
```

默认 `--out` 为本目录 `results`；归档由 `--runs 2` 实际生成。
每轮在独立临时目录运行 96 个 cell：R01–R06 × IO/IC/AO/AC × Q0–Q3。
真实 SQLite、`SQLiteArtifactManager`/`ArtifactRef`、文件字节和 SHA-256；
单进程、整数步，无 sleep/RNG/线程/子进程/网络。
`audit.py` 不 import `cst` 或 harness，仅从 actions/timeline/live/temp 快照独立重算
75 字段及 10 条不变量。raw 每行包含 expected/observed 各 75 个 int 和完整 timeline；
summary 含分解、代价、H35 三态、两轮签名和失败记录。
`--protocol-check` 验证期望 SHA、96×75 覆盖、脚本、故障点、H35 章节并重算归档。
少于两轮、签名不一致、覆盖不全均为 INDETERMINATE。

两层分别使用 `watermark_auth.db`（键 authority）与 `watermark_lease.db`（键 lease），
各自有 checksum/gen 和 `authority.db.wm_epoch` 锚点行，按 auth → lease 顺序写。
I 原地覆盖，A 每层 temp + `os.replace` 后再更新锚点；O 逐层独立 fail-open，
C 任一层加载失败即进程级锁存，健康层也停止业务写，restart/mutate 仍执行。
四个受控故障点是 pre_write、mid_write、pre_anchor、pre_rename；
I 的 pre_rename 退化为 pre_write。每次 restart 只清理两个已知 temp 名。
R06 在 lease 故障后恢复写，再外部 corrupt auth；恢复写不追回已经发生的损失。

H35a 检查写前/写中失败层 live 完整性及 A 的 temp 隔离；H35b 检查 I/A 都无法
避开的 store/锚点窗口；H35c 检查部分提交、无跨层保护继承与 C 外溢；
H35d 检查完整/部分 temp 清理和再变异末态。字段 65 只表示故障快照中 auth
已提交且有效，不区分 lease 写中失败与 I 的 pre_rename 尚未实际写 lease。
H35a–d 是同一矩阵的重叠切片，不能当作四份独立证据。

96 单元不是 96 个独立观测：去重后 24 个行为单元（脚本×臂），其中故障行为
单元 20 个，干净对照 4 个。字段 24–75 在同一行为单元的四个 Q 上相同；
分解表故障/清理/拒绝等计数含 Q 的四次复制，不作显著性或比例推断。
恒定字段、计数分解恒等式、R01 前 61 字段与 EXP-031 B 的交叉校验属于结构/回归
护栏；五条实现变异 M1–M5 对照冻结期望分别使 16/32/20/96/72 单元字段不符，
属于模型内可证伪证据。另测仅失败层锁存、跳过 temp 清理、mid_write 完整提交，
共 8 条真实执行路径变异；不只改输出。测试也覆盖期望/见证篡改、校验优先级和未决判定。

**PASS 只表示预注册受控边界复现，不是修复或安全批准。**
本实验不修改生产 cst、RFC-009 或 EXP-021–031；不覆盖真实断电、崩溃、
页/文件系统撕裂、WAL/fsync、并发、多实例、多主机、跨层/跨库原子、性能或 exactly-once。
故障仅在第 4 步 set12 单层注入；没有第二周期写入故障、同 cell 两层故障、
mutate(lease/both)、未知 temp/清理失败或 store 与锚点同时回滚。
C 的零写结果不证明可用性；O 的末态有效不消除先前 WVR/租约延长。
生产持久化水位、多实例共享水位及迁移/修复仍 defer。

归档环境：Python 3.12.14 / SQLite 3.53.1。不同 SQLite 版本可能改变真实文件摘要；
跨版本测试比较独立 oracle 与本次两轮的一致性，不把固定文件摘要强加到其他版本。

| 归档 | 行数 | 字节 | SHA-256 |
|---|---:|---:|---|
| [results/raw.jsonl](results/raw.jsonl) | 96 | 1052876 | `d45ca08d36c0e9cd45d40e708cdd550e8ebfdb366b53c27c7621f8023477c256` |
| [results/summary.json](results/summary.json) | 15531 | 452523 | `9b616a06c86dc3fed4a86aa52b7bc4f1a4e57950612d986d6c8b06862fc58182` |

两轮 `run_signatures` 均为 `1d3e2b6ffc118abb10c8b54a1f3cc191fbbce2364c1a519875f2f6f84203b539`；
`decision=PASS`、H35a–d 均 SUPPORTED（展示为“支持”）、`failures=[]`、`runs_consistent=true`。

验证：pinned Python 下 `tests.test_exp032` 15 tests OK（8 条执行路径变异）；项目 venv
全量 330 tests OK，skipped=10（既有 315 + 新增 15）。两个独立 `--out` 各 `--runs 2`
与归档 raw/summary 的 `cmp` 均一致；R01 前 61 字段与 EXP-031 B 归档 0 差异。
`--protocol-check`、`git diff --check`、允许路径及索引 append-only +1 检查通过。
