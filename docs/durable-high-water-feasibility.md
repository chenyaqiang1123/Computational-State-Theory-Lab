# 持久化高水位 / 重启后恢复可行性备忘

状态：**范围与可行性分析；生产实现未实现；defer；不启动。** 本文不提出生产协议。

更新记录：2026-12-28 并入 EXP-027/028；2026-12-29 并入 EXP-029 多次重启与恢复/再变异的单机受控实验原型证据；2026-12-29 并入 EXP-030 写入期故障与原子替换边界的单机受控原型证据；2027-01-02 并入 EXP-031 两层独立持久化水位与 EXP-032 两层独立持久化水位 × 写入期故障与原子替换边界。

## 范围

“持久化高水位”指 authority 可见性观测与 lease TTL 观测的最大值不只保存在进程内，而能在进程重启后按已定义的完整性和一致性规则恢复。“重启后恢复”也可能指从已有数据库行重新推导这些水位；两者都必须说明恢复了什么、遗漏了什么以及失败时如何处置。

[EXP-025](../experiments/exp025/README.md) 的 N/A/L/AL 四臂只在实验进程内分别包裹 authority、lease 或两层时钟。[EXP-026](../experiments/exp026/README.md) 的受控 restart 丢弃这些状态；R06 仅说明新进程重新观测高位后可在内存中重建保护，不是从持久介质恢复。

R15 写成本备忘时，下文三项最小实验设想均未做。R16 用 [EXP-027](../experiments/exp027/README.md) 在单机受控 harness 内完成设想 1 的同步持久化原型边界；R18 又用 [EXP-028](../experiments/exp028/README.md) 完成设想 2 的恢复状态变异边界。R22 用 [EXP-029](../experiments/exp029/README.md) 扩展设想 2，覆盖两次受控重启与 R06 再变异。R24 的 EXP-030 再扩展设想 1/2 的写入期故障边界。设想 3（多实例共享水位）仍未做、当前不可行；这些结果只增加实验依据。

本文只分析跨重启保存或恢复高水位所需的边界、故障面和最低证据。生产机制仍**未实现**、defer、不启动；EXP-027/028/029/030 的 `watermark.db` 及 EXP-028/029/030 的 `authority.db.wm_epoch` 只是每个 cell 内的实验原型，不是 `cst/` 实现、修复、安全批准、生产恢复协议或真实崩溃/断电恢复。本文不重开 P3，不完成或重开 P1，也不修改 RFC-009。

2027-01-02 补充：EXP-031 将设想 1/2 扩展为两层独立持久化水位的单机受控原型；设想 3（多实例共享水位）仍未做，生产持久化仍 defer / 未实现。既有 EXP-027–030 结论保留。EXP-032 进一步把设想 1/2 扩展为“两层独立持久化 × 写入期故障/原子替换”；EXP-031 旧结论亦保留，设想 3 仍未做，生产仍 defer / 未实现。

## 现有证据

- [EXP-023](../experiments/exp023/README.md) 在单可信主机的受控阶跃下测 TTL 租约。归档结论是 `COUNTEREXAMPLE`：17 行中 16 行匹配；S11-M 冻结期望拒绝 3 次、实际为 4 次，ERRATUM 保留该结论。其进程内高水位臂不是持久化机制。
- [EXP-024](../experiments/exp024/README.md) 将 authority、撤销可见性、发布谓词和租约放在共用受控时钟下，72/72 单元 `PASS`；这里的 `PASS` 只表示风险预测被复现。S10-M 暴露 pre-issuance 代价，不能解释为安全通过。
- [EXP-025](../experiments/exp025/README.md) 的 160/160 单元 `PASS` 给出双层分解：A 消除本模型中的 WVR，L 消除 lease extension/resurrection，AL 同时作用；协议散文中 AL 与 N 的发布指标差异计数已由 25 勘误为 24。高水位仍是进程内状态。
- [EXP-026](../experiments/exp026/protocol.md) 的 6 个脚本 × 4 臂 × Q0--Q3 共 96 单元 `PASS`。R01≡EXP-025 C04、R03≡C07；R02 重启后 A/AL 的 WVR 由 0→1；R04 重启后 L/AL 的 `lease_resurrected` 由 0→1、extension 由 0→500,000,000 ns，且两者四臂均收敛到 N。
- R05 表明受控 restart 自身没有 DB 或 timeline 副作用；R06 表明重启后重新观测高位可重建与 R01 相同的保护。这只刻画实验脚本的边界，不等于真实崩溃恢复。
- `S26_decomposition` 的 N/A/L/AL 分别是 WVR 20/8/19/8、extension 8,800,000,000/8,800,000,000/3,600,000,000/3,600,000,000 ns、resurrection 8/8/4/4。
- `S26_costs` 中 A、L 各有 12 个相应观测推高单元，AL 两类各 12 个，最大推高均为 700,000,000 ns；四臂 `pre_issuance_ok=0`。这些数字不能替代持久化开销测量。
- [EXP-027](../experiments/exp027/protocol.md) 以 N（无高水位）、M（仅进程内组合高水位，等价 EXP-026 AL）、D（同步持久化并在重启时加载）和 W（延迟/丢失窗口）四臂，运行 R01--R05 × Q0--Q3 共 **80** 单元。27 元组在 EXP-026 的 24 元组后加入 `persist_writes`、`persist_lost`、`loaded_ok`；`decision=PASS`、`runs_consistent=true`、`failures=[]`，H28a--d 均“支持”。
- `S27_decomposition` 为：N `WVR=16` / extension 6,800,000,000 ns / resurrection 4；M `WVR=12` / 5,200,000,000 ns / 4；D `WVR=0` / 0 / 0；W `WVR=4` / 1,600,000,000 ns / 0。D 在 R02/R03 受控重启及 R04 崩溃窗口均保持保护且 `loaded_ok=1`；W 在正常 flush 后的 R02/R03 保持保护，却在 R04 `crash_before_persist` 丢弃 pending 后出现 `WVR=1`、`persist_lost=1`。N/M 重启后失效，M 复现 EXP-026 的边界。R05 四臂 24 元组全等、`restart_count=1`，支持 restart/load 无业务表副作用。
- `S27_costs` 中 N 的观测推高计数为 0；M 的 authority/lease 推高 cell 各 4，D 各 16，W 各 12，最大推高为 700,000,000 ns，四臂 `pre_issuance_ok=0`。原始见证为 80 行、392,528 bytes，SHA-256 `fb302a1d7836b6a4bc632e1521248d3c115fd1ff20cbe66f4ae50fc81fa11e7c`（短前缀 `fb302a1d`）；summary 为 126,489 bytes。
- [EXP-028](../experiments/exp028/protocol.md) 用 N/M/D/F 四臂 × R01--R06 × Q0--Q3 共 **96 单元 × 33 元组**变异真实 SQLite `watermark.db`，覆盖 missing、corrupt、stale、partial、unknown_version；锚点 `authority.db.wm_epoch` 保持不动。归档 `decision=PASS`、`runs_consistent=true`、`failures=[]`，H30a--d 均“支持”，与 EXP-027 配对 20/20、0 mismatch。
- `S28_decomposition` 的 N/M/D/F 分别为：WVR 24/24/20/0，lease resurrection 4/4/4/0，fail-open 0/0/20/0，fail-closed 0/0/0/20，refused steps 0/0/0/60，persist writes 0/0/68/48，rows 25/25/23/3。D/F 各有 4 个 authority/lease 观测推高 cell，最大 400,000,000 ns，四臂 `pre_issuance_ok=0`；这些是原型计数，不是 fsync、吞吐或尾延迟测量。
- 变异前后摘要来自真实 SQLite 文件字节，冻结前缀为 R02--R05 before `78731eab`、R06 before `8ef58a5a`，after 依次为 None、`8bcfc167`、`965aa71b`、`33219fda`、`9adb63f4`。`raw.jsonl` 为 96 行、603,039 bytes，SHA-256 `688b6158333e730e92a190b23eef68c9ea29f598740462d5d9991ec29b14574b`（短前缀 `688b6158`）；这些归档与前缀生成于 pinned Python 3.12.14 / SQLite 3.53.1，逐字节复现需要同环境。多次重启/再变异见下述 [EXP-029](../experiments/exp029/README.md) 条目。
- [EXP-029](../experiments/exp029/protocol.md) 用 N/M/D/F × R01--R06 × Q0--Q3 共 **96 单元 × 41 元组**，每脚本两次 restart，R06 两次变异（unknown_version→corrupt）。前 33 位与 EXP-028 同名同序兼容（`restart_count` 现恒为 2），新增 `first_load_status/last_load_status/fail_open_restarts/refused_restarts/repaired/second_mutation/final_store_valid/post_failopen_writes`；兼容关系不是新的配对证据，EXP-029 无 `paired_exp027`。归档 `decision=PASS`、`runs_consistent=true`、`failures=[]`，H31a--d 均“支持”；两轮签名均为 `e132d26925302c2f9b99a7c28123627ff6375e55634237921b64b1993e52c150`。
- H31a：R01 干净双次重启，D/F 的 `first_load_status=last_load_status=1, loaded_ok=1, WVR=0, persist_writes=2`，N/M 则 `WVR=1`。H31b：R02--R05 的 D 首次 fail-open 后由后续业务写入触发，以 `gen=max(gen,anchor)+1` 写回有效 store，第二次加载自愈，合计 `repaired=16`；这只恢复未来加载，不能追回已发生的保护丢失。
- `S29_decomposition` 中 D 合计 `final_store_valid=20, fail_open_restarts=24, post_failopen_writes=20, persist_writes=68, rows=23`，同时仍有 `WVR=20, lease_resurrected=4, effective_extension_ns=8,400,000,000`。N/M 各为 `WVR=24, rows=25, persist_writes=0, lease_resurrected=4, effective_extension_ns=10,000,000,000`。H31c：F 合计 `fail_closed=20, refused_restarts=40, refused_steps=60, WVR=0, lease_resurrected=0, persist_writes=48, rows=3`，第二次 restart 仍拒绝；锁存并跳过业务动作不是进程 abort 或只读降级，也不是可用性 SLA。
- H31d：R06 的 D 修复后再被 corrupt 破坏，`first_load_status=6, last_load_status=3, repaired=0, fail_open_restarts=2, post_failopen_writes=1, persist_writes=3, WVR=1, lease_resurrected=1`，Q0 `rows=2`。F 无修复写回（`persist_writes=2` 为变异前正常写入），版本检查优先，故两次状态仍为 6，Q0 `rows=1` 是拒绝前发布。`S29_costs` 中 D/F 的 authority/lease 推高 cell 各 4（R01×Q0--Q3），最大均为 400,000,000 ns；N/M 推高计数为 0，四臂 `pre_issuance_ok=0`。这些不是 fsync、吞吐或尾延迟测量。
- EXP-029 的真实 SQLite 字节摘要（Q0）中 R01 两次加载均为 `78731eab`；R02 变异 `78731eab`→None，D 第二次加载 `9f57918e`、F 仍 None；R03/R04/R05 首次变异后分别为 `8bcfc167`/`965aa71b`/`33219fda`，D 第二次加载分别为 `bbacf4c0`/`e6e380a8`/`742a47fb`。R06 首次 `8ef58a5a`→`9adb63f4`，D 写回后 `e6e297d0`→二次变异 `7446b15f`。归档 [raw.jsonl](../experiments/exp029/results/raw.jsonl) 为 **96 行、731,045 bytes**，SHA-256 `1593dfb564d967b09742cdf7d8a1b2f06b573c924ada5ed98ddb23c4e7ba0a6a`；[summary.json](../experiments/exp029/results/summary.json) 为 **229,875 bytes**，SHA-256 `83345543768ec41dffea7012591454818711d47ac3ce6444a2687605739c4b25`。归档环境 pinned Python 3.12.14 / SQLite 3.53.1；逐字节复现需同环境。
- [EXP-030](../experiments/exp030/protocol.md) 用 2×2 臂 IO/IC/AO/AC（写入：原地 I vs 临时文件+`os.replace` 原子替换 A；加载：fail-open O vs fail-closed C）× R01–R06 × Q0–Q3，共 **96 单元 × 49 字段**。前 41 字段与 EXP-029 同名同序，新增 `write_attempts/write_faults/fault_code/live_store_damaged/anchor_lag_exposed/temp_residue_after_fault/temp_cleaned_total/temp_residue_final`。四个受控故障点为 `pre_write`、`mid_write`、`pre_anchor`、`pre_rename`；归档 `decision=PASS`，H32a–d 均“支持”。
- `S30_decomposition`：IO 为 rows 18 / WVR 12 / extension 4,800,000,000 ns / fail_open 12 / repaired 8 / live_store_damaged 4 / anchor_lag_exposed 8；IC 为 rows 6 / WVR 0 / fail_closed 12 / refused_restarts 24 / refused_steps 36 / live_store_damaged 4 / anchor_lag_exposed 8；AO 为 rows 16 / WVR 8 / extension 3,200,000,000 ns / fail_open 8 / repaired 4 / temp_cleaned_total 8 / live_store_damaged 0 / anchor_lag_exposed 8；AC 为 rows 8 / WVR 0 / fail_closed 8 / refused_restarts 16 / refused_steps 24 / temp_cleaned_total 8 / live_store_damaged 0 / anchor_lag_exposed 8。四臂各 `write_faults=20`，均 `lease_resurrected=0, pre_issuance_ok=0, persist_lost=0`。`S30_costs`：IO/IC 的 auth/lease obs push cells 各为 12/12，AO/AC 各为 16/16，最大推高均为 400,000,000 ns。
- 真实 SQLite 字节摘要前缀：R01/R02/R05 原地 `78731eab`、原子 `9530f4d8`；R03 原地故障后 `59ba1167`、IO 恢复写后 `6626d9ea`，原子残留 temp `df900cf4`；R04 原地 `bd24594c`/原子 `45f599c3`，IO 恢复写后 `e6e380a8`、AO `9f57918e`。归档 [raw.jsonl](../experiments/exp030/results/raw.jsonl) 为 **96 行、814,768 bytes**，SHA-256 `8890e8d3bd36d36ad66158088c8763770c73d6d5ad869e70a080fe4a13343fed`；[summary.json](../experiments/exp030/results/summary.json) 为 **279,063 bytes**，SHA-256 `14b49113327672acf042f6cd00ebd3a7637d5afa2b64800c2e8f22fa1af21e05`。两次签名均为 `cf0723fc4d84435864cbf5156631bdaa9b33b654a9eaa5150f1c94d1cd7296ee`；pinned Python 3.12.14 / SQLite 3.53.1，逐字节复现需同环境。

EXP-027/028/029/030 的 `PASS` 只复现预注册边界，**不是修复**。EXP-028 已在受控模型中覆盖五类状态变异，但不等于真实进程崩溃/断电或文件系统撕裂；EXP-029 已扩展为两次受控重启与 R06 再变异；写入期受控故障/原子替换已有单机受控原型（EXP-030）；仍未覆盖真实断电、真实文件系统撕裂、fsync/WAL 顺序、网络、并发、多实例/多主机、真实 NTP/漂移、跨库原子、exactly-once、吞吐或尾延迟。其 stale 检测依赖未被一同回滚的 `wm_epoch`，不能外推到锚点同时回滚。更完整的既有边界见[时钟步进备忘](clock-steps-and-visibility-boundaries.md)。

### EXP-031：两层独立持久化水位

[EXP-031](../experiments/exp031/README.md) 用 N/A/L/B × R01–R06 × Q0–Q3，共 **96 单元 × 61 字段**，每脚本两次 restart。归档 `decision=PASS`、`failures=[]`、`runs_consistent=true`；H34a–d 均“支持”，仅限冻结确定性模型。`PASS` 只表示预注册期望在 96/96 单元复现，不是系统安全。

N 不持久化，A 仅持久化 authority 可见性层，L 仅持久化 lease TTL 层，B 两层独立持久化；四臂均有进程内单调水位。`watermark_auth.db` 和 `watermark_lease.db` 各有独立的 `watermark`/`meta` 表，键分别为 `'authority'`/`'lease'`，校验与 `gen` 独立；`authority.db.wm_epoch` 的同名两行独立更新。每层 `gen=max(local_gen, 该层 anchor_epoch)+1`，store 原地覆盖提交后才更新该层锚点。恢复逐层独立 fail-open：失败层归 T0，不阻断、不重置、不继承另一层。store 与锚点非原子，两层之间也非原子，不声称跨库/跨层原子性。

两层提交路径如下；箭头表示先后独立提交，不表示跨库事务：

```text
authority 观测 → watermark_auth.db['authority'] → authority.db.wm_epoch['authority']
lease TTL 观测 → watermark_lease.db['lease']    → authority.db.wm_epoch['lease']
```

- **H34a：干净两层对照（R01）。** 仅 B 同时保护两层；A 仅保护 authority 的 WVR，L 仅保护 lease 的 resurrection/extension，N 均不保护。L 在 Q0/Q2/Q3 的 `WVR=1`，Q1 的 `WVR=0` 是 lease 门控构造效应，不是 authority 保护。
- **H34b：单层持久化不跨层继承保护（R02–R04）。** R02 B 的 lease 部分写失败后，authority 仍使 `WVR=0`，但 extension 为 400,000,000 ns；R03/R04 B 的 authority 失效后 `WVR=1`，lease 仍使 extension 为 0。
- **H34c：写入期顺序/部分提交与 anchor stale 风险。** R02 B 的 `live_store_damaged=1`；R03 A/B 的 `anchor_lag_exposed=1`，R03 B 的 `persist_writes=5, write_attempts=6`。已提交 store 不代表该层锚点已更新，也不代表另一层提交成功。
- **H34d：两层同时失效/回退、再变异、重复重启与 fail-open 代价。** R05 四臂均 `WVR=1, effective_extension_ns=400,000,000`，A/L/B 的 `repaired=1`；R06 B 再变异后 `last_load_status=3, repaired=0, lease_resurrected=1`，extension 为 500,000,000 ns。`repaired` 只恢复后续加载，不追回已发生的 WVR、extension 或 resurrection。

| 指标（全矩阵合计） | N | A | L | B |
|---|---:|---:|---:|---:|
| `WVR` | 24 | 12 | 22 | 12 |
| `lease_resurrected` | 8 | 8 | 4 | 4 |
| `effective_extension_ns` | 11,200,000,000 | 10,800,000,000 | 5,200,000,000 | 5,200,000,000 |
| `persist_writes` | 0 | 64 | 64 | 124 |
| `write_attempts` | 0 | 68 | 68 | 132 |
| `write_faults` | 0 | 4 | 4 | 8 |
| `fail_open` | 0 | 12 | 12 | 20 |
| `fail_open_restarts` | 0 | 16 | 12 | 24 |
| `repaired` | 0 | 12 | 12 | 16 |
| `final_store_valid` | 0 | 20 | 24 | 20 |
| `live_store_damaged` | 0 | 0 | 4 | 4 |
| `anchor_lag_exposed` | 0 | 4 | 0 | 4 |
| `rows` | 26 | 20 | 24 | 19 |

`fail_open` 是发生 fail-open 的单元数，区别于 `fail_open_restarts` 重启次数；`live_store_damaged`/`anchor_lag_exposed` 对应 live_damaged/anchor_lag。`persist_writes` 仅计 store 与该层锚点均提交的层写入。`S31_costs` 中 A 仅 authority、L 仅 lease 各 12 个推高单元，B 两层各 12 个；对应最大推高均为 700,000,000 ns，四臂 `pre_issuance_ok=0`。这些是原型计数与语义代价，不是 fsync、吞吐或尾延迟测量。B 的 lease 最大推高正文误记见 [P3-1 勘误](../experiments/exp031/README.md#勘误erratumr29-评审-p3-1)，冻结 JSON 与归档正确，pinned protocol 不作事后修改。

归档 [raw.jsonl](../experiments/exp031/results/raw.jsonl) 为 **96 行、904,074 bytes**，SHA-256 `d3cde9066b33caeadef034c885a805adaeef464657eb0db52130f63f7de4452a`；[summary.json](../experiments/exp031/results/summary.json) 为 **12,796 行、354,998 bytes**，SHA-256 `e8047097812a03fb17879f3bf0b5a935f3721919498866f92e605fcf1127a7b6`。两次 `run_signatures` 均为 `7a33935a501a298d66cd32fb42f4435c737b490a5da5c0e7727a5eced14d9165`，与设计原型一致；归档环境 pinned Python 3.12.14 / SQLite 3.53.1，逐字节复现需同环境。

EXP-031 是单机、确定性、单进程受控原型，使用真实 SQLite 文件/字节/SHA-256，无 sleep、RNG、线程、子进程或网络。它不是真实断电、文件系统撕裂、fsync/WAL 语义、并发、多实例/多主机、生产恢复或生产持久化证据，不是修复协议、安全批准或生产协议；未实现跨库/跨层原子性。**生产持久化仍 defer / 未实现；多实例/多主机仍 defer；durable 备忘「设想 3」仍未做。**

### EXP-032：两层独立持久化水位 × 写入期故障与原子替换边界

[EXP-032](../experiments/exp032/README.md) 与[冻结协议](../experiments/exp032/protocol.md) 在 EXP-031（其 R02/R03 已含原地写路径的 lease `mid_write`、auth `pre_anchor` 故障；见 [EXP-031 README](../experiments/exp031/README.md) 与[协议](../experiments/exp031/protocol.md)）基础上，把两层独立持久化与完整 2×2 写入/加载策略及四个受控故障点（含 `pre_write`/`pre_rename`）组合：2×2 臂 IO/IC/AO/AC × R01–R06 × Q0–Q3，共 **96 单元 × 75 字段**，每 cell 两次 restart。I 为原地覆盖，A 为每层 temp+`os.replace`；O 为每层独立 fail-open，C 为进程级 fail-closed 锁存。**两层独立持久化在四臂均为常量，不是变量**。前 61 字段与 EXP-031 同名同序兼容，新增 62–75 记录策略/故障层、跨层部分提交、分层损坏/锚点滞后、完整 temp、锁存外溢及故障后状态。

`watermark_auth.db`（键 `authority`）与 `watermark_lease.db`（键 `lease`）各有独立 checksum/`gen`，锚点为 `authority.db.wm_epoch` 的同名两行。动作内固定 `auth → lease`；每层 store 发布后再独立提交该层锚点。store 与锚点、两层之间均非原子，不声称跨库/跨层原子性。故障按层指定为 `pre_write`/`mid_write`/`pre_anchor`/`pre_rename`，只在第 4 步 `set12` 对该层确实发生写尝试时触发，每 cell 至多 1 次。O 只回退失败层，不重置或继承健康层；C 锁存后跳过业务动作，restart/mutate 仍执行。

动作内的提交顺序如下，箭头仅表示先后；每层写尝试均可被脚本化故障截断：

```mermaid
flowchart TD
    A[authority store：I 原地 / A temp 替换] --> B[独立提交 authority 锚点]
    B --> C[lease store：I 原地 / A temp 替换]
    C --> D[独立提交 lease 锚点]
```

`decision=PASS`、`failures=[]`、`runs_consistent=true`，H35a–d 均“支持”（`hypothesis_states` 均 `SUPPORTED`）；只表示预注册期望在 96/96 单元复现。**H35a–d 是同一矩阵的四个重叠切片，不是四份独立证据；96 单元不是 96 个独立观测。** 去重后为 24 个行为单元（脚本×臂），其中 20 个故障行为单元、4 个干净对照；按此口径故障注入 20 次，不是 80 次。字段 24–75 在同一行为单元的四个 Q 上相同，跨 Q 变化的只有 `rows/WP/WV/DP/DW/blocked` 六个业务字段。下表保留含 Q 四次复制的矩阵合计，不作显著性或比例推断。

- **H35a（R02+R03，32 单元）：写前/写中与 temp 隔离。** R02 `pre_write(auth)` 四臂均不触碰 live，`WVR=0, effective_extension_ns=0, persist_writes=4, write_attempts=5`。R03 `mid_write(lease)` 使 IO 的 lease live 成为 `partial(5)`，`live_store_damaged_lease=1, live_store_damaged_auth=0`；fail-open 后 `effective_extension_ns=400,000,000`，auth 仍保 `WVR=0`，保护不跨层继承。IC 为 `startup_refused=1, refused_steps=3, fail_closed_spillover=1, rows=0`。AO/AC 仅留下部分 lease temp（`temp_residue_after_fault=1, temp_residue_complete=0`），两层 live 有效，`WVR=0, effective_extension_ns=0, live_store_damaged=0`；restart 清理 temp，`startup_refused=0`，AC 锁存未触发。
- **H35b（R04+R06，32 单元）：store/锚点窗口。** `pre_anchor` 对 I/A 同等暴露；原子替换只原子化单层 store 发布，不覆盖 store 提交与锚点更新。R04 `pre_anchor(auth)` 的 IO/AO 为 `first_status_auth=4, first_status_lease=1, WVR=1, effective_extension_ns=0, anchor_lag_exposed_auth=1, restore_ok=2, ESC_ns=300,000,000, repaired=1`；IC/AC 为 `refused_steps=3, fail_closed_spillover=1, rows=0`。R06 `pre_anchor(lease)` 后 O 恢复写，再 `mutate(auth, corrupt)`：IO/AO 末态 `(last_status_auth,last_status_lease)=(3,1)`，`WVR=0, effective_extension_ns=400,000,000, final_store_valid=0, repaired=0`；IC/AC 跳过恢复写，末态 `(3,4)`，`refused_steps=3, rows=0`。AC 合计外溢 8 来自 R04/R06；IC 的 12 来自 R03/R04/R06；R03/R05 的 AC 未触发锁存。
- **H35c（R03+R06，32 单元）：跨层部分提交与外溢。** R03 全 16 单元 `cross_layer_partial_commit=1`。`auth → lease` 顺序留下 auth 已提交新值与 lease 未生效状态；R03 AO 的 `layer_gap_max_ns=300,000,000`，IO fail-open 回退后为 `700,000,000`。IC 中健康 auth `ok(1)` 被 lease `partial(5)` 拖入锁存；AC 两层 `ok(1)`，无外溢。O 的 `fail_closed_spillover=0` 不锁存健康层；其代价按场景读取：R03 IO 以 lease 层单独回退（`effective_extension_ns=400,000,000`）为代价，R03 AO 只污染 lease temp、两层 live 保持旧有效值（`effective_extension_ns=0`），R06 的 IO/AO 同样以 lease 层单独回退为代价（`effective_extension_ns=400,000,000`）。这里按协议描述切片；实现的 H35c 对 R06 显式检查 IO/IC，AO/AC 对应判据由重叠的 H35b/H35d 覆盖，不另算独立证据。
- **H35d（R05+R06，32 单元）：temp 清理与再变异。** R05 `pre_rename(lease)` 在 IO/IC 退化为 `pre_write`、无 temp；AO/AC 留下完整 temp（`temp_residue_complete=1`），若加载会因 `gen != epoch` 判 `stale(4)`。冻结加载器只校验 live，restart 仅清理两个已知 temp 名，加载仍为 `ok(1), WVR=0`。R03+R05 的 AO/AC 各合计 `temp_cleaned_total=8`。**R05 的 `cross_layer_partial_commit=1` 只表示故障快照中 auth 已提交且有效、lease 未生效；I 路径 lease 写尚未真正开始，不等于 lease 发生了失败写。** R06 四臂 `repaired=0, final_store_valid=0, last_load_status=3, last_status_auth=3`；O 的 lease 为 `ok(1)` 但已有 400,000,000 ns 延长，C 的 lease 仍为 `stale(4)` 且拒绝 3 步。恢复写只修未来加载，不追回损失。

`S32_decomposition` 及 raw 逐臂合计（每臂 24 单元；`startup_refused`、`temp_residue_complete` 从 raw 求和）：

| 指标（全矩阵合计） | IO | IC | AO | AC |
|---|---:|---:|---:|---:|
| `WVR` | 4 | 0 | 4 | 0 |
| `lease_resurrected` | 0 | 0 | 0 | 0 |
| `effective_extension_ns` | 3,200,000,000 | 0 | 1,600,000,000 | 0 |
| `persist_writes` | 120 | 108 | 116 | 108 |
| `write_attempts` | 140 | 128 | 136 | 128 |
| `write_faults` | 20 | 20 | 20 | 20 |
| `fail_open` | 12 | 0 | 8 | 0 |
| `fail_closed` | 0 | 12 | 0 | 8 |
| `fail_closed_spillover` | 0 | 12 | 0 | 8 |
| `startup_refused` | 0 | 12 | 0 | 8 |
| `refused_steps` | 0 | 36 | 0 | 24 |
| `repaired` | 8 | 0 | 4 | 0 |
| `final_store_valid` | 20 | 12 | 20 | 16 |
| `live_store_damaged` | 4 | 4 | 0 | 0 |
| `anchor_lag_exposed` | 8 | 8 | 8 | 8 |
| `cross_layer_partial_commit` | 12 | 12 | 12 | 12 |
| `temp_residue_after_fault` | 0 | 0 | 8 | 8 |
| `temp_residue_complete` | 0 | 0 | 4 | 4 |
| `temp_cleaned_total` | 0 | 0 | 8 | 8 |
| `last_layer_status_mismatch` | 4 | 12 | 4 | 8 |
| `rows` | 14 | 6 | 14 | 8 |

`S32_costs` 按 IO/IC/AO/AC 顺序：`cross_layer_partial_commit_cells` 为 12/12/12/12，`fail_closed_spillover_cells` 为 0/12/0/8，`layer_gap_cells` 为 16/4/16/8，`max_layer_gap_ns` 为 700,000,000/300,000,000/700,000,000/300,000,000；`refused_steps` 为 0/36/0/24，`temp_cleaned_total` 为 0/0/8/8。四臂 `max_auth_obs_push_ns` 与 `max_lease_obs_push_ns` 均为 700,000,000，`pre_issuance_ok=0`。这些是原型计数与语义代价，不是 fsync、吞吐或尾延迟测量。

归档 [raw.jsonl](../experiments/exp032/results/raw.jsonl) 为 **96 行、1,052,876 bytes**，SHA-256 `d45ca08d36c0e9cd45d40e708cdd550e8ebfdb366b53c27c7621f8023477c256`（短前缀 `d45ca08d`）；[summary.json](../experiments/exp032/results/summary.json) 为 **15,531 行、452,523 bytes**，SHA-256 `9b616a06c86dc3fed4a86aa52b7bc4f1a4e57950612d986d6c8b06862fc58182`（短前缀 `9b616a06`）。冻结 `EXPECTATIONS_JSON` 为 16,857 bytes，SHA-256 `aea82a51ab47b76aeb6cadc76d1b7d927170156834a5f351fe90ef5e2b0f9340`。两轮 `run_signatures` 均为 `1d3e2b6ffc118abb10c8b54a1f3cc191fbbce2364c1a519875f2f6f84203b539`；pinned Python 3.12.14 / SQLite 3.53.1，逐字节复现需同环境。实现归档记录 15 tests、8 条执行路径变异，全量 330 tests OK、skipped=10；R01 前 61 字段与 EXP-031 B R01 归档 0 差异是 16 单元回归护栏，不是新增独立证据。

EXP-032 是单机、确定性、单进程受控原型，使用真实 SQLite 文件/字节/SHA 与 `os.replace` 重命名模型；不是真实断电、进程崩溃、文件系统撕裂、WAL/fsync 语义、并发、多实例/多主机、跨库/跨层原子、生产恢复或生产持久化证据。`PASS` 与 H35 支持不是修复协议、安全批准或生产协议；`repaired` 不追回既有 WVR、extension 或 resurrection。C 锁存并跳过业务动作不是进程 abort、只读降级或可用性 SLA；C 的零写不证明可用性，O 的末态有效不消除先前 WVR/租约延长。

覆盖缺口：故障仅在第 4 步 `set12` 单层注入，无第二周期写入故障、同 cell 两层故障、`mutate(lease/both)`、未知 temp/清理失败、store 与锚点同时回滚；故障脚本的“未触发写尝试则不注入”分支也未覆盖。stale 检测仍依赖锚点未同时回滚。**生产持久化仍 defer / 未实现；多实例/多主机仍 defer；设想 3 仍未做；RFC-009 不动。**

## 持久化需要什么

首先要冻结两个独立状态：authority 可见性高水位与 lease TTL 高水位。存放候选包括独立持久化表/追加日志、`authority.db` 同库专表，或复用现有行字段；任何选择都要定义租户、authority、manager、时钟域和版本的键空间，不能把不相干域合并成一个值。

EXP-027 为可证伪性刻意选择更窄的**受控实验选项**：每个 cell 独立 `watermark.db`，表为 `watermark(name TEXT PRIMARY KEY, value INTEGER)`，只有 `'combined'` 单键，把 authority 与 lease 组合在一个水位。D 在观测高值后、采用前同步提交 `max(stored, observed)`，重启或受控崩溃动作后加载已提交值；W 保留 pending，正常 restart 先 flush，`crash_before_persist` 则丢 pending 后加载旧值。这不是生产键空间或恢复协议设计。

写入时机可为每次观测、每次业务读取、仅值增大时，或批量/checkpoint。每种时机都要明确“业务已经采用高值但水位尚未 durable”的窗口；批量不能只以平均间隔描述，必须给出可注入的最大暴露边界。

一致性要求取决于事务域。authority 撤销行及其 `visible_at_ns`、lease 行及其 `issued_ns`/`expires_ns` 与水位若在同一数据库和同一事务提交，可定义相对清楚的提交顺序；若水位在分离存储，必须处理一边成功、一边失败和恢复顺序，现有证据不支持跨库原子。

恢复协议须覆盖缺失、陈旧、损坏、旧快照回滚、部分写、校验失败、格式/版本不兼容与重复加载，并规定启动是否阻断。值本身还需要来源、schema 版本、校验或提交标记，单个最大整数不足以证明它对应当前 DB 世代。

从现有行推导 `max(visible_at_ns)` 或 `max(issued_ns/expires_ns)` 只能重建仍保留行的某些下界。已删除、reap、压缩或归档的行，以及进程曾观察但未形成行的时间，无法一般性推导；`expires_ns` 也不等同“曾观测的当前时间”。因此 R06 式重新观测与数据库重建必须分开命名和判定。

时钟源必须冻结：水位与哪个受控/主机时钟域绑定，启动时先读时钟还是先装载水位，时钟被 NTP 或管理员调整后如何解释。本文没有真实 NTP 证据，不能用持久值替代时钟来源和漂移模型。

单进程之外还须定义写者：多进程/多实例由谁推进水位，采用 CAS、事务锁还是单写者，读者如何看到最新值，实例隔离或脑裂时如何收敛。每个进程各存一份并不构成共享高水位。

持久水位会改变 `reap_expired`、pre-issuance 检查和 lease 过期的时点。必须规定高水位是否仅参与有效性判断、是否触发 reap、是否允许 `now > issued_ns` 的历史值支配新 lease，以及恢复后拒绝是暂时还是永久。

所有方案都需要可审计事件、固定版本、确定性见证和故障注入；还需定义回退。fail-open 会重现 EXP-026 的保护丢失，fail-closed 可能使服务或租约永久不可用，两者都不是默认正确答案。

至少有四类待评估方案（均不实现）：

1. **同库专表、同步事务推进。** 将按域分键的两层水位放入 authority/lease 所在 SQLite 事务域，可减少本域内歧义；但两层若分库仍无跨库原子，每次推进还会引入写锁、fsync 与迁移问题。
2. **独立追加日志或水位库。** 可保留世代和审计轨迹，也可被多个组件读取；但业务行与日志是双写，崩溃顺序、日志截断、回放幂等和跨存储一致性成为新协议。
3. **复用现有行字段或元数据行。** 表面改动较小；但行删除/reap 会带走证据，字段语义与对象生命周期耦合，扫描最大值可能昂贵且无法覆盖“观察过但未写行”的高位。
4. **启动时扫描推导，再由进程内水位继续。** 无持续额外水位写；但只能恢复现存行所表达的下界，空库、已清理历史、旧快照和未成行观测都不可推导，不能称为完整持久化。
5. **外部单调时间/协调服务。** 可能把多实例写者集中到一个权威源；但引入网络、可用性、认证、分区和新信任根，超出当前单机证据、P1 与冻结的 P3 范围。

## 新失效面与代价

EXP-031 补充两层独立写入与逐层 fail-open 的受控失效面：R02 B 的 lease 部分写不阻断 authority，R03 的 authority store/锚点顺序窗口不由 lease 弥补；R05 两层同时失效后，即使 repaired 也不追回损失。B 合计 `fail_open=20, repaired=16, write_attempts=132, persist_writes=124`；双层存储增加层写入与校验成本，不建立跨库/跨层原子性。

以下风险只有部分受 EXP-027/028/029/030 的受控模型验证；其余仍需预注册并实测：

- 采用高观测值之后、持久化完成之前的丢失更新窗口：R04 中 W 的 `crash_before_persist` 使 pending 丢失并出现 `WVR=1`、`persist_lost=1`，而 D 同步提交后仍为 `WVR=0`。这已在受控动作中验证，但不等于真实崩溃或断电证据。
- 水位缺失、损坏、旧快照、部分写和未知版本已由 EXP-028 的单次受控构造覆盖；stale 检测依赖未回滚的 `wm_epoch`，锚点一同回滚时仍无法发现语义回退。
- 陈旧但过高的水位可能误拒请求、提前判租约过期或永久阻断；EXP-024/025 已显示高水位会改变 pre-issuance 语义，但未测持久化后的持续影响。
- 每次观测同步写可能产生写放大、延迟、锁竞争和 fsync 成本；批量写则扩大崩溃窗口。EXP-027 只量得原型计数：M/D/W 的 authority 与 lease 观测推高 cell 分别各 4/16/12（N 为 0），最大推高 700,000,000 ns，四臂 `pre_issuance_ok=0`；D 的同步路径也产生更多 `persist_writes`。它没有测吞吐、尾延迟、锁或 fsync，不能编造这些数值。
- 启动加载、迁移或校验可能卡住；超时后 fail-open 会丢保护，fail-closed 会丢可用性，必须分别设失败判据。
- EXP-028 的 D 在五类校验失败的 20 单元中 fail-open 到 `hwm=T0`，20 单元重现 `WVR=1`；F 在 20 单元 fail-closed，`refused_steps=60`、WVR 与 resurrection 均为 0，R06 仍保留拒绝前发布的 1 行。这些是脚本内语义代价，不是可用性 SLA。
- EXP-029 的 D 自愈不追回已发生的 WVR、extension 或 resurrection；R06 再变异说明写回有效 store 不保证后续加载有效。F 锁存跨两次 restart，代价为拒绝 40 次重启和 60 个业务动作，不能据此推断生产可用性。
- EXP-030 写入期部分写/撕裂与两文件顺序窗口：`mid_write` 受控部分 SQL 状态下，原地 IO/IC 各 `live_store_damaged=4`，原子 AO/AC 各 `live_store_damaged=0`，计入 R05 后各 `temp_cleaned_total=8`。`pre_anchor` 在 R04/R06 使四臂各 `anchor_lag_exposed=8/8`、`first_load_status=4`；其中 R04 的 fail-open 8 单元各 WVR=1 且不可追回，fail-closed 8 单元拒绝。R06 `pre_anchor`→恢复写→`mutate(corrupt)`（C 臂锁存、跳过恢复写）四臂均 `first_load_status=4, last_load_status=3, repaired=0, final_store_valid=0`。这些是受控模型语义，不是真实断电/页撕裂/fsync/WAL/生产可用性结论。
- 多实例看到不同水位、并发覆盖更高值或在分区后各自推进，会使“最大值”不再是单进程局部赋值问题。
- 时钟源被调整、更换或误绑时，持久值与真实经过时间错位；过高和过低都可能产生长期后果。
- 故障矩阵、世代、快照和写入点会增加测试与复现复杂度；若不能保存原始见证，可证伪性反而下降。
- 把 durable 值称为“解决回拨”会超出证据：它不证明时钟正确、跨库提交、多主机一致性或业务安全。
- 持久水位可能与 lease 过期和 `reap_expired` 冲突：提前 reap 无法回滚，延后 reap 会保留旧行，且 authority 层不因 reap 自动受保护。
- schema 升降级、备份恢复和灾难恢复可能复制或丢弃水位；若未绑定 DB 世代，合法运维动作也会成为静默状态分叉。

EXP-032 补充的失效面与代价（跨层部分提交与锚点滞后已在 EXP-031 R02/R03 观测；本实验新增的是完整策略组合下的系统测量、C 锁存外溢、I/A 对照与 temp 边界）：跨层部分提交不由单层原子替换消除，I/A 对 `pre_anchor` 同等暴露；C 的进程级锁存外溢到健康层，O 则允许失败层单独回退。A 隔离 live 损坏但增加部分/完整 temp 残留与已知文件清理；恢复写不追回损失。R05 的部分提交标志只表示 auth 已提交且有效、lease 未生效，I 的 `pre_rename` 退化为 `pre_write`，不能称为 lease 失败写。详见上节逐臂合计与 `S32_costs`，不是生产故障或性能证据。

## 最小可证伪实验设想

以下实验不构成启动授权；设想 1、2 已完成单机受控原型，EXP-030 是设想 1/2 的**写入期故障扩展**（单机受控原型）；EXP-031 已扩展两层独立持久化并含 R02/R03 的原地写故障（lease `mid_write`、auth `pre_anchor`）；EXP-032 再把 2×2 I/A × O/C 与四个故障点系统组合（四臂均持久化两层）；仅设想 3（多实例共享水位）仍未做，生产不启动。

1. **已做（受控实验原型，EXP-027）：单机同步持久化原型边界。** 5 个脚本、四臂与 Q0--Q3 的 80 单元支持 H28a--d：D 在 R02/R03/R04 保持保护，W 在正常 flush 后保持保护、在 R04 丢失 pending 后失效，M/N 重启后失效，R05 restart/load 无业务表副作用。这完成的是单一组合键、受控 restart/`crash_before_persist` 下的持久化时机实验，不是两层生产设计，也不覆盖真实崩溃/断电、损坏状态、多次重启或多实例。
2. **已做（受控实验原型，EXP-028）：恢复状态变异。** 6 个脚本、N/M/D/F 四臂与 Q0--Q3 的 96 单元覆盖 missing、corrupt、stale、partial、unknown_version，H30a--d 均获支持。D 的 20 个变异单元 fail-open 并重现 WVR；F 的 20 个变异单元拒绝启动、共拒绝 60 个后续动作，R06 保留拒绝前一行。证据保留真实文件变异前后摘要；但只测五种单次受控构造，不覆盖过高陈旧值、组合变异、锚点同时回滚、真实崩溃/断电或文件系统撕裂。**EXP-029 是设想 2 的多次重启扩展**：96×41 覆盖每脚本两次 restart、D 写回自愈、F 锁存与 R06 unknown_version→corrupt 再变异；不覆盖任意多变异长序列，也不是设想 3。
3. **未做：多实例共享水位。** 问题是并发推进、读后写竞争与分区恢复能否保持单调。它需要独立多进程/多主机环境、共享存储或协调服务、网络故障注入和审批；当前不可行且不启动。只有固定拓扑、时钟源、版本、故障日程、原始日志及独立审计后才可预注册，不能用单进程模拟冒充多主机证据。

## 停止条件

- 任何把 EXP-032 的 `PASS`/H35 支持说成修复、安全批准、跨库/跨层原子、生产持久化或多实例证据的主张；任何把 `os.replace` 说成 fsync/WAL/掉电持久、`repaired` 说成追回损失、C 锁存说成进程 abort/只读降级的主张；任何把 96 单元当独立样本做显著性推断或把 H35a–d 当四份独立证据的主张。

- 任何把 EXP-031 的独立两层原型解释为跨层继承保护、跨库/跨层原子性，或把 repaired 解释为追回损失的主张；任何据此启动生产持久化或声称设想 3、多实例/多主机已完成的主张。真实断电/撕裂/fsync/WAL/并发仍未覆盖。

- 无法写出可复现的持久化/恢复协议，或无法定义业务提交、水位提交和崩溃窗口的一致性关系。
- 证据只能覆盖单进程/单机，却被要求支持多实例、多主机或分布式结论。
- 没有故障注入、固定版本、原始见证和独立审计，或结果能通过事后调参、移动注入点、放宽判据而变成成功。
- 写入、启动、存储、锁竞争和恢复成本未获资源与审批，或所需外部服务/权限未批准。
- 任何把持久化描述成修复、安全批准、生产就绪、P1 完成或 P3 重开证据的主张。
- 任何把 EXP-027 的 `PASS`、D 臂或实验内 `watermark.db` 描述成 `cst/` 实现、生产修复、真实崩溃/断电恢复、多主机保证或安全批准的主张。
- 任何把 EXP-028 的 `PASS`、F 臂、`watermark.db` 或 `wm_epoch` 描述成修复、安全批准、生产恢复协议、真实崩溃/断电恢复，或声称锚点同时回滚时仍可检测 stale 的主张。
- 任何把 EXP-029 的自愈说成追回既有 WVR/租约损失，或把 F 锁存说成进程 abort、只读降级、生产可用性保证，以及把双次受控重启外推到任意故障长序列或真实断电的主张。
- 任何把 EXP-030 的 `mid_write` 说成真实页撕裂、`os.replace` 说成 fsync/WAL/掉电持久，或把 96 单元 PASS 说成修复、安全批准、生产恢复协议、真实崩溃恢复或多实例证据的主张。

当前状态 = **未实现、defer、不启动**。

## 禁止外推

EXP-032 的受控失败不能写成生产故障/修复；不得声称跨库/跨层原子、生产持久化或多实例保证，不得把 `PASS`/H35 支持写成修复或安全批准。`os.replace` 不是 fsync/WAL/掉电持久证据，`repaired` 不追回损失，C 锁存不是进程 abort/只读降级。不得把 96 单元当独立样本做显著性或比例推断，也不得把 H35a–d 当四份独立证据。生产持久化仍 defer / 未实现，多实例/多主机仍 defer。

EXP-031 是单机、确定性、单进程受控原型，使用真实 SQLite 文件/字节/SHA-256，无 sleep、RNG、线程、子进程或网络。它不是真实断电、文件系统撕裂、fsync/WAL 语义、并发、多实例/多主机、生产恢复或生产持久化证据，不是修复协议、安全批准或生产协议；未实现跨库/跨层原子性。**生产持久化仍 defer / 未实现；多实例/多主机仍 defer；durable 备忘「设想 3」仍未做。** fail-open 有代价，repaired 不追回 WVR/extension/resurrection。

不得把本文或 EXP-021--030 描述成生产持久化实现、修复、真实崩溃/断电恢复、多主机或分布式保证、真实 NTP/漂移结论、跨库原子、exactly-once、生产安全或活性证明，也不得声称性能收益。尤其不得把 EXP-027/028/029/030 的 `PASS` 或 D/F 臂说成 `cst/` 实现、生产修复、安全批准或生产恢复协议；`watermark.db` 与 `wm_epoch` 仅存在于实验 cell 内。不得声称 EXP-028 覆盖文件系统撕裂、多次重启，或 stale 检测在锚点被一同回滚时仍有效。

EXP-029 仅为确定性单进程、真实 SQLite 表/字节/摘要下的双次重启与再变异证据；不覆盖 WAL/fsync 顺序、网络或任意多变异长序列。不得把 D 自愈解释为追回已发生的保护丢失，或把 F 锁存解释为进程 abort/只读降级；stale 仍依赖 `wm_epoch` 未与 `watermark.db` 一同回滚。

EXP-030 只增加写入期故障/原子替换的受控证据；`mid_write` 非真实页撕裂，`os.replace` 不验证 fsync/WAL/掉电持久。96 单元 PASS 不是修复、安全批准、生产恢复协议、真实崩溃恢复或多实例证据；生产持久化仍**未实现、defer、不启动**。

不得把本备忘作为 P1/P3 证据，不得暗示任何外部项目采用或认可 CST。本文不修改 RFC-009；任何契约变化必须另行评审。
