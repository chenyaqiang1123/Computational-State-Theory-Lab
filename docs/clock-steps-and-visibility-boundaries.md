# 时钟步进、TTL 租约与撤销可见性边界备忘

本文综合 EXP-023/024/025/026/027/028/029/030 的受控时钟发现，供 RFC-009 读者及后续设计、评审引用。它是一份研究边界备忘，不是安全性结论、修复说明、P3 重开依据或 P1 原生集成证据。

2027-01-02 补充 [EXP-031](../experiments/exp031/README.md) 两层独立持久化水位的单机受控证据；以下 EXP-021–030 旧结论与 RFC-009 表述保留。

## 范围

本文只讨论单可信主机时钟上的受控注入阶跃（backward/forward jumps）、真实 `SQLiteArtifactManager` 的 TTL 租约，以及 EXP-021 语义下 authority、`visible_at_ns` 和 Q3 单事务栅栏共用该时钟时的行为。实现中的租约区间是 `issued_ns <= now < expires_ns`；`acquire` 会先 reap，`restore` 则检查区间而不删除行（[cst/backends.py:257-314](../cst/backends.py#L257)）。

不在范围内的有真实 NTP 行为或连续漂移、多主机或多进程、分布式时钟共识、跨库原子、exactly-once、生产安全、吞吐和尾延迟。EXP-021 的虚拟时钟禁止回退；EXP-022 的受控臂为每个 trial 固定 `T0`，没有注入回跳，只有 M5 使用真实时钟并以 `sleep` 跨过 expiry；因此它没有覆盖时钟漂移或回跳（[EXP-021 README:52-61](../experiments/exp021/README.md#L52)，[EXP-022 README:26-29](../experiments/exp022/README.md#L26)，[harness.py:177-179,201-206](../experiments/exp022/harness.py#L177)，[worker.py:113](../experiments/exp022/worker.py#L113)）。EXP-023 只测 TTL 租约；EXP-024 才把租约、authority、撤销可见性和发布谓词合流到同一个时钟；EXP-025 在相同受控模型中把 authority 与 lease 高水位拆成独立因子，而不扩大环境边界；EXP-026 测进程内高水位的重启持久性边界；EXP-027 再测实验原型的同步持久化与延迟/丢失窗口；EXP-028 测五类恢复状态变异下的 fail-open/fail-closed 加载边界。EXP-029 扩展为双次受控重启、写回自愈与再变异边界。EXP-030 增加写入期故障与原子替换边界。后五者均**不是修复**或生产持久化实现（[EXP-023 README:24-31](../experiments/exp023/README.md#L24)，[EXP-024 protocol:3-15](../experiments/exp024/protocol.md#L3)，[EXP-025 README](../experiments/exp025/README.md)，[EXP-026 README](../experiments/exp026/README.md)，[EXP-027 README](../experiments/exp027/README.md)，[EXP-028 README](../experiments/exp028/README.md)，[EXP-029 README](../experiments/exp029/README.md)，[EXP-030 README](../experiments/exp030/README.md)）。

## 可用证据

| 证据 | 范围 | 归档结果及边界 |
|---|---|---|
| EXP-021 | 两个本地 SQLite 域，延迟撤销与 Q0--Q3 发布策略 | 13 个场景、49 条预注册判定 `PASS`；Q3 的零 `WV/FR/MI/DP` 含构造保证，虚拟时钟回退是 fail-stop（[README:3-25](../experiments/exp021/README.md#L3)，[README:52-61](../experiments/exp021/README.md#L52)）。 |
| EXP-022 | 单 SQLite 事务域中的真实本地进程并发和 fencing | 归档 `PASS`，但仅适用于受控时间戳；明确不建立时钟共识、跨库原子或性能结论（[README:3-15](../experiments/exp022/README.md#L3)，[README:26-29](../experiments/exp022/README.md#L26)）。 |
| EXP-023 | 真实 `SQLiteArtifactManager`、12 个基础场景及 5 个进程内高水位配对臂 | 归档 decision=`COUNTEREXAMPLE`，17 行中 16 行匹配。S11-M 冻结期望 `rejected=3`，实际四次 restore 均拒绝、`observed=4`；这是预注册计数错误，**不能写成 PASS**，归档未重跑，ERRATUM 保留 `COUNTEREXAMPLE`（[README:17-22](../experiments/exp023/README.md#L17)，[ERRATUM:3-21](../experiments/exp023/ERRATUM.md#L3)）。H23a/H23b/H23c 的基础结果仍匹配。 |
| EXP-024 | 共用时钟下 18 场景 × Q0--Q3，合流租约、撤销和发布 | 两次确定性运行共 72/72 单元匹配，decision=`PASS`，且 `S24_disproved=true`。这里的 `PASS` 是风险预测被复现，绝非安全批准（[README:3-8](../experiments/exp024/README.md#L3)，[protocol:39-53](../experiments/exp024/protocol.md#L39)）。 |
| EXP-025 | 10 个冻结脚本 C01--C10 × N/A/L/AL 四臂 × Q0--Q3 | 160/160 单元，decision=`PASS`、`runs_consistent=true`、EXP-024 配对 60/60 matched，H25a--d 均“支持”。协议散文的 AL vs N 11 项发布指标差异由 25 勘误为 24，不改变期望、判据或 160 单元（[README](../experiments/exp025/README.md)，[protocol](../experiments/exp025/protocol.md)，[ERRATUM](../experiments/exp025/ERRATUM.md)）。 |
| EXP-026 | 协议先行的 R01--R06 × N/A/L/AL 四臂 × Q0--Q3 重启矩阵 | 96/96 单元，decision=`PASS`、`runs_consistent=true`、`failures=[]`，H26a--d 均“支持”。它复现的是预注册重启持久性边界，不是新修复（[README](../experiments/exp026/README.md)，[protocol](../experiments/exp026/protocol.md)）。 |
| EXP-027 | 协议先行的 R01--R05 × N/M/D/W 四臂 × Q0--Q3 持久化时机矩阵 | **80** 单元，decision=`PASS`、`runs_consistent=true`、`failures=[]`，H28a--d 均“支持”。它复现同步持久化与丢失更新窗口，不是修复或真实断电恢复（[README](../experiments/exp027/README.md)，[protocol](../experiments/exp027/protocol.md)）。 |
| EXP-028 | R01--R06 × N/M/D/F 四臂 × Q0--Q3 的恢复状态变异矩阵 | **96 单元 × 33 元组**，decision=`PASS`、`runs_consistent=true`、`failures=[]`，H30a--d 均“支持”，EXP-027 配对 20/20。真实 SQLite 字节摘要命中冻结前缀；它不是修复或真实崩溃/断电恢复（[README](../experiments/exp028/README.md)，[protocol](../experiments/exp028/protocol.md)）。 |
| EXP-029 | R01--R06 × N/M/D/F × Q0--Q3，每脚本两次 restart，R06 再变异 | **96 单元 × 41 元组**，`decision=PASS`、`runs_consistent=true`、`failures=[]`，H31a--d 均“支持”。真实 SQLite 字节摘要记录写回与再变异；不是修复或真实断电恢复（[README](../experiments/exp029/README.md)，[protocol](../experiments/exp029/protocol.md)）。 |
| EXP-030 | 2×2 臂 IO/IC/AO/AC × R01–R06 × Q0–Q3，写入期故障/原子替换 | **96 单元 × 49 字段**，`decision=PASS`，H32a–d 均“支持”；非真实断电、文件系统撕裂或 fsync/WAL 证据（[README](../experiments/exp030/README.md)，[protocol](../experiments/exp030/protocol.md)）。 |
| EXP-031 | N/A/L/B × R01–R06 × Q0–Q3，authority 可见性层 + lease TTL 层独立持久化 | **96 单元 × 61 字段**，`decision=PASS`、`runs_consistent=true`、`failures=[]`，H34a–d 均“支持”；仅复现冻结确定性模型，非系统安全或生产实现（[README](../experiments/exp031/README.md)）。 |

## 关键结果

1. **回拨延长有效租约，但回拨到签发前会被拒。** EXP-023 S03 的 `effective_extension_ns=500,000,000`，S10 为 `900,000,000`；S04 回拨到 issue 之前，原始时钟臂拒绝 restore，而 S04-M 的高水位对照放行（[EXP-023 protocol:31-45](../experiments/exp023/protocol.md#L31)）。EXP-024 在合流场景中再次量得 S04 `400,000,000 ns`、S05 `700,000,000 ns`（[EXP-024 protocol:59-70](../experiments/exp024/protocol.md#L59)）。
2. **过期但未 reap 的行可被回拨“复活”。** EXP-023 S05 `resurrected=1`、S11 `resurrected=2`，所以 `S23_disproved=true`；S11 同时量得 `effective_extension_ns=1,500,000,000`（[README:17-22](../experiments/exp023/README.md#L17)，[protocol:33-40](../experiments/exp023/protocol.md#L33)）。EXP-024 S08 也有 `lease_resurrected=1`。显式或 acquisition-triggered reap 会阻断租约复活：EXP-023 S06/S07 分别由显式 reap/acquire-reap 删除旧 token；EXP-024 S09 为 `reaped=1`、`lease_resurrected=0`（[EXP-023 protocol:34-35](../experiments/exp023/protocol.md#L34)，[EXP-024 protocol:65-70](../experiments/exp024/protocol.md#L65)）。
3. **前跳会提前制造过期和回收。** EXP-023 S08 前跳到过期之后，旧租约被拒并 reap，随后签发新租约；S09 是未越过 expiry 的对照（[EXP-023 protocol:36-37](../experiments/exp023/protocol.md#L36)）。EXP-024 S08 的前跳产生 `DW=1`；S07 跨过 `visible_at_ns` 后，Q0/Q1 各有 `WV=1`，Q2/Q3 各有 `blocked=1`。两者的操作顺序及指标定义见 [EXP-024 protocol:22-35](../experiments/exp024/protocol.md#L22)，数值来自 [EXP-024 summary S07](../experiments/exp024/results/summary.json#L1168)。
4. **EXP-024 S04 Q3 `WVR=1` 暴露的是时间前提，不是 SQL 原子性失败。** 回拨让曾经满足 `visible_at_ns <= now` 的撤销重新不可见；Q3 在同一事务中用同一个回拨后的 `now` 检查可见性，于是放行已经可见过的撤销。单事务内的判断仍一致，失效的是“撤销一旦可见便保持可见”所隐含的时钟单调性前提（[README:21-26](../experiments/exp024/README.md#L21)，[protocol:10-15](../experiments/exp024/protocol.md#L10)）。
5. **EXP-024 S09 表明 reap 不保护 authority 栅栏。** 该场景已经 `reaped=1`、`lease_resurrected=0`，但 Q3 仍为 `WVR=1`：租约行被清理不改变 `visible_at_ns <= now` 因回拨而翻转的事实（[README:4-8](../experiments/exp024/README.md#L4)，[protocol:23-24](../experiments/exp024/protocol.md#L23)）。
6. **租约有效不等于撤销检查。** EXP-024 S02 Q1 有 `WV=1`：租约仍有效，但撤销已可见，Q1 仍发布。这是 EXP-021 已知的租约门控边界，而非新安全退化；H24d 明确预注册 Q1 忽略可见撤销、仅因租约缺失或无效而阻断（[EXP-024 protocol:19-20,43-44](../experiments/exp024/protocol.md#L19)，[EXP-021 README:16-21](../experiments/exp021/README.md#L16)）。
7. **若干零值是构造保证。** EXP-024 S07/S04-M 中 Q3 的零 `WV` 来自同事务、同一个 `now` 谓词以及预置的 fence 和 receipt；S06/S12 的零 `DP` 来自 `q3_idempotency` 部分唯一索引和 `INSERT OR IGNORE`（[EXP-024 README:21-24](../experiments/exp024/README.md#L21)）。EXP-021 对相同机制已有同样限定：这不是独立测得的收益，也不证明一般或跨域原子性（[EXP-021 README:16-26](../experiments/exp021/README.md#L16)）。

## EXP-025：双层单调性缓解矩阵

四臂分别是：N 不包裹；A 只对 authority 观测使用进程内高水位；L 只对 lease TTL 观测使用进程内高水位；AL 同时启用两层。归档分解如下（数值均来自 `S25_decomposition`）：

| 臂 | WVR | effective_extension_ns | lease_resurrected |
|---|---:|---:|---:|
| N | 22 | 9,200,000,000 | 4 |
| A | 0 | 9,200,000,000 | 4 |
| L | 21 | 0 | 0 |
| AL | 0 | 0 | 0 |

逐臂分解：N 为 `WVR=22`、`lease_resurrected=4`、`effective_extension_ns=9,200,000,000`；A 为 `WVR=0`、`lease_resurrected=4`；L 为 `WVR=21`、`lease_resurrected=0`；AL 为 `WVR=0`、`lease_resurrected=0`。

H25a 获支持：A 使 `WVR=0` 且 `revocation_invisible_again=0`，但租约结果与 N 一致。H25b 获支持：L 使 extension 与 resurrection 为零，但仍有 21 个 WVR。H25c 获支持：AL 的 WVR、再次不可见、extension、resurrection 四项均为零。H25d 获支持：无阶跃的 C01--C03 四臂无差异。完整判据以 [EXP-025 protocol](../experiments/exp025/protocol.md) 与独立 `audit.py` 为准。

`S25_costs` 同时记录代价：A 有 28 个 `auth_obs_push_cells`，最大推高 700,000,000 ns；L 有 28 个 `lease_obs_push_cells`，最大推高 700,000,000 ns，并有 `pre_issuance_ok=4`；AL 两类各 28 个、两个最大值均为 700,000,000 ns，且 `pre_issuance_ok=4`；N 全为零。pre-issuance 放行说明这不是单向收益。协议散文曾把 AL 与 N 的 11 项发布指标差异写成 25 单元；正确值是 **24**（A 23 + L 2 − C07/Q1 交叠 1），且不改变冻结期望、判据或 160 单元（[ERRATUM](../experiments/exp025/ERRATUM.md)）。

这些零值有明确构造保证：authority 单调性令 WVR 在本模型中算术不可能，并非 SQL 原子性的证明；Q3 还依赖单事务、fence/receipt 与部分唯一索引；C06 因 reap 先删行而没有 extension；C10 Q3 的 N/L 基线 `WVR=0` 是幂等命中所致（[EXP-025 README](../experiments/exp025/README.md)）。高水位包裹只存在于实验内的单进程内存中，重启即失效；它是受控缓解，不是修复或安全批准。

## EXP-026：重启 / 高水位丢失边界

EXP-026 用 6 个脚本 × 4 臂 × Q0--Q3 共 **96** 单元（两轮 192）检验上述边界。R01/R03 分别逐单元复现 EXP-025 C04/C07；R02 在回拨前重启后，A/AL 的 WVR 由 0→1；R04 重启后，L/AL 的 `lease_resurrected` 由 0→1、`effective_extension_ns` 由 0→`500,000,000`，且 R02/R04 都按策略四臂收敛到 N。R05 的 16 单元为单一 24 元组且 `restart_count=1`，支持 restart 本身零 DB 与 timeline 副作用；R06 在重启后重新观测高位，23 元组与 R01 相同，说明保护可在内存中重建，而非持久化恢复（[EXP-026 protocol](../experiments/exp026/protocol.md)）。

`S26_decomposition` 的 N/A/L/AL 分别为：N `WVR=20`、extension `8,800,000,000`、`lease_resurrected=8`；A `WVR=8`、extension `8,800,000,000`、`lease_resurrected=8`；L `WVR=19`、extension `3,600,000,000`、`lease_resurrected=4`；AL `WVR=8`、extension `3,600,000,000`、`lease_resurrected=4`。`S26_costs` 中 A 有 12 个 `auth_obs_push_cells`，L 有 12 个 `lease_obs_push_cells`，AL 两类各 12 个，最大推高均为 `700,000,000 ns`；各臂 `pre_issuance_ok` 均为 0，N 的推高计数均为 0。

因此 EXP-026 的 `PASS` 只表示预注册的重启持久性边界在 96 单元中被复现，H26a--d 获支持；它不是修复、真实崩溃恢复、持久化实现或安全批准。restart 只是受控脚本内丢弃内存高水位：原始时钟和 DB 不变，新时钟接入 lease 观测，cell 级 peak 不回退。

## EXP-027：持久化高水位原型边界

EXP-027 使用 N（无高水位）、M（仅进程内组合高水位，等价 EXP-026 AL）、D（观测后、采用前同步持久化并在重启时加载）和 W（延迟/丢失窗口）四臂，运行 R01--R05 × Q0--Q3 共 **80** 单元。27 元组在 EXP-026 的 24 元组后加入 `persist_writes`、`persist_lost`、`loaded_ok`；H28a--d 均“支持”。D 在 R02/R03 的受控重启及 R04 崩溃窗口保持 `WVR=0`、`lease_resurrected=0` 且 `loaded_ok=1`；W 在 R02/R03 正常 flush 后保持保护，却在 R04 `crash_before_persist` 丢 pending 后出现 `WVR=1`、`persist_lost=1`。N/M 重启后失效，M 复现 EXP-026：R02 `WVR=1`、R03 resurrection=1。R05 四臂 24 元组全等且 `restart_count=1`，支持 restart/load 零业务表副作用。

`S27_decomposition` 为：N `WVR=16` / extension 6,800,000,000 ns / resurrection 4；M `WVR=12` / 5,200,000,000 ns / 4；D `WVR=0` / 0 / 0；W `WVR=4` / 1,600,000,000 ns / 0。`S27_costs` 中 N 的观测推高计数为 0；M 的 authority/lease 推高 cell 各 4，D 各 16，W 各 12，最大推高为 700,000,000 ns，四臂 `pre_issuance_ok=0`。

持久状态是每个 cell 独立的 `watermark.db`，表中仅有 `'combined'` 单键；它不触碰 `cst/`。`PASS` 仅复现预注册的持久化时机边界：`crash_before_persist` 是受控模型动作，不是真实崩溃/断电恢复；该原型不是修复、不是生产实现或安全批准，也不支持多实例/多主机外推。

## EXP-028：恢复状态变异边界

EXP-028 使用 N/M/D/F 四臂，运行 R01--R06 × Q0--Q3 共 **96 单元 × 33 元组**。它只修改真实 SQLite `watermark.db`：missing；corrupt（`value=-1` 且保留旧 checksum）；stale（自洽旧快照 `value=T0, gen='0'`，但小于 `wm_epoch=2`）；partial（删除 watermark 行及 commit/checksum）；unknown_version（`version='99'`）。`authority.db.wm_epoch` 不变。restart 按冻结顺序把状态编码为 missing=2、corrupt=3、stale=4、partial=5、unknown_version=6、ok=1。

D 在五类变异的 20 个单元 fail-open 到 `hwm=T0`，`WVR=20`；F 在 20 个单元 fail-closed，`WVR=0`、`lease_resurrected=0`、`refused_steps=60`，R06 保留拒绝前发布的一行。`S28_decomposition` 的 N/M/D/F 为：WVR 24/24/20/0，resurrection 4/4/4/0，persist writes 0/0/68/48，rows 25/25/23/3；D/F 各 4 个观测推高 cell，最大 400,000,000 ns，`pre_issuance_ok=0`。R01 N/M/D 与 R06 N/M 对 EXP-027 共 20/20 配对匹配。

变异前摘要前缀为 R02--R05 `78731eab`、R06 `8ef58a5a`，变异后依次为 None、`8bcfc167`、`965aa71b`、`33219fda`、`9adb63f4`；它们来自真实 SQLite 文件字节。归档 `raw.jsonl` 为 96 行、603,039 bytes，SHA-256 `688b6158333e730e92a190b23eef68c9ea29f598740462d5d9991ec29b14574b`（短前缀 `688b6158`）。归档与冻结前缀生成于 pinned Python 3.12.14 / SQLite 3.53.1，其他 SQLite 版本的 live 文件摘要可能不同，逐字节复现需要 pinned 环境。`PASS` 只复现受控加载策略边界：不覆盖真实崩溃/断电、文件系统撕裂、多次重启、并发/多实例/多主机；stale 检测依赖未被同时回滚的 `wm_epoch`。`watermark.db`/`wm_epoch` 不是 `cst/` 实现、修复、安全批准或生产恢复协议。

多次重启/再变异见下方 EXP-029 节。

## EXP-029：多次重启与恢复/再变异边界

[EXP-029](../experiments/exp029/protocol.md) 的 N/M/D/F × R01--R06 × Q0--Q3 为 **96 单元 × 41 元组**，每脚本固定两次 restart。前 33 位与 EXP-028 同名同序兼容（`restart_count` 现恒为 2），新增首次/末次加载状态、fail-open/拒绝重启次数、自愈、二次变异、最终 store 有效与 fail-open 后写入八项；这不是新的配对证据，EXP-029 无 `paired_exp027`。归档 `decision=PASS`、`runs_consistent=true`、`failures=[]`，H31a--d 均“支持”。

- **H31a：干净双次重启。** R01 D/F 的 `first_load_status=last_load_status=1, loaded_ok=1, WVR=0, persist_writes=2`；N/M 则 `WVR=1`。
- **H31b：D 自愈与不可追回的损失。** R02--R05（missing/corrupt/stale/partial）首次 fail-open 后由后续业务写入触发，以 `gen=max(gen,anchor)+1` 写回有效 store，第二次加载成功，`repaired=16`。这只恢复未来加载，不能追回下表中已发生的 WVR、租约延长与复活。
- **H31c：F 锁存。** 20 个变异单元 `fail_closed=1`，共 `refused_restarts=40, refused_steps=60`；第二次 restart 仍校验并拒绝。锁存并跳过业务动作不是进程 abort 或只读降级，计数不是可用性 SLA。
- **H31d：R06 再变异。** unknown_version→corrupt 使 D 写回后再被破坏：`first_load_status=6, last_load_status=3, repaired=0, fail_open_restarts=2, post_failopen_writes=1, persist_writes=3, WVR=1, lease_resurrected=1`，Q0 `rows=2`。F 无修复写回（`persist_writes=2` 为变异前正常写入）且版本检查优先，两次状态仍为 6，Q0 `rows=1` 来自拒绝前发布。

`S29_decomposition` 的全矩阵合计（不是仅 R02--R05）：

| 臂 | WVR | effective_extension_ns | lease_resurrected | persist_writes | rows | repaired | final_store_valid | fail_open_restarts | post_failopen_writes |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| N | 24 | 10,000,000,000 | 4 | 0 | 25 | 0 | 0 | 0 | 0 |
| M | 24 | 10,000,000,000 | 4 | 0 | 25 | 0 | 0 | 0 | 0 |
| D | 20 | 8,400,000,000 | 4 | 68 | 23 | 16 | 20 | 24 | 20 |
| F | 0 | 0 | 0 | 48 | 3 | 0 | 4 | 0 | 0 |

`S29_costs` 中 D/F 的 authority/lease 推高 cell 各 4（R01×Q0--Q3），最大均为 400,000,000 ns；N/M 推高计数为 0，四臂 `pre_issuance_ok=0`。这些是原型计数，未测 fsync、吞吐或尾延迟。

真实 SQLite 字节摘要以 Q0 为例：R01 两次加载 `78731eab`→`78731eab`；R02 变异 `78731eab`→None，D 第二次加载 `9f57918e`、F 仍 None。R03/R04/R05 首次变异后为 `8bcfc167`/`965aa71b`/`33219fda`，D 第二次加载为 `bbacf4c0`/`e6e380a8`/`742a47fb`。R06 首次变异 `8ef58a5a`→`9adb63f4`，D 写回后 `e6e297d0`→再次变异 `7446b15f`。归档 [raw.jsonl](../experiments/exp029/results/raw.jsonl) 为 **96 行、731,045 bytes**，SHA-256 `1593dfb564d967b09742cdf7d8a1b2f06b573c924ada5ed98ddb23c4e7ba0a6a`（短前缀 `1593dfb5`）；[summary.json](../experiments/exp029/results/summary.json) 为 229,875 bytes，SHA-256 `83345543768ec41dffea7012591454818711d47ac3ce6444a2687605739c4b25`。两轮签名均为 `e132d26925302c2f9b99a7c28123627ff6375e55634237921b64b1993e52c150`；归档 pinned Python 3.12.14 / SQLite 3.53.1，逐字节复现需同环境。

这是确定性单进程、真实 SQLite 表/字节/摘要的受控原型，不覆盖真实崩溃/断电、文件系统撕裂、WAL/fsync 顺序、并发/多实例/多主机、网络、真实 NTP/时钟漂移、跨库原子、exactly-once 或任意多变异长序列。stale 依赖 `wm_epoch` 未与 `watermark.db` 一同回滚。`PASS` 不是修复、安全批准或生产恢复协议；生产实现仍**未实现、defer、不启动**。

## EXP-030：写入期故障与原子替换边界

[EXP-030](../experiments/exp030/protocol.md) 用 2×2 臂 IO/IC/AO/AC（写入：原地 I vs 临时文件+`os.replace` 原子替换 A；加载：fail-open O vs fail-closed C）× R01–R06 × Q0–Q3，共 **96 单元 × 49 字段**。前 41 字段与 EXP-029 同名同序，新增 `write_attempts/write_faults/fault_code/live_store_damaged/anchor_lag_exposed/temp_residue_after_fault/temp_cleaned_total/temp_residue_final`。四个受控故障点为 `pre_write`、`mid_write`、`pre_anchor`、`pre_rename`；归档 `decision=PASS`，H32a–d 均“支持”。

原子写路径的四个注入位置与两文件提交顺序如下；原地臂直接写 live，`pre_rename` 退化为 `pre_write`。

```mermaid
flowchart TD
    A[pre_write] --> B[写 temp：mid_write 留部分 SQL 状态]
    B --> C[完整提交 temp：pre_rename]
    C --> D[os.replace 发布 live：pre_anchor]
    D --> E[独立提交 authority.db 的 wm_epoch]
```

`S30_decomposition`：IO 为 rows 18 / WVR 12 / extension 4,800,000,000 ns / fail_open 12 / repaired 8 / live_store_damaged 4 / anchor_lag_exposed 8；IC 为 rows 6 / WVR 0 / fail_closed 12 / refused_restarts 24 / refused_steps 36 / live_store_damaged 4 / anchor_lag_exposed 8；AO 为 rows 16 / WVR 8 / extension 3,200,000,000 ns / fail_open 8 / repaired 4 / temp_cleaned_total 8 / live_store_damaged 0 / anchor_lag_exposed 8；AC 为 rows 8 / WVR 0 / fail_closed 8 / refused_restarts 16 / refused_steps 24 / temp_cleaned_total 8 / live_store_damaged 0 / anchor_lag_exposed 8。四臂各 `write_faults=20`，均 `lease_resurrected=0, pre_issuance_ok=0, persist_lost=0`。`S30_costs`：IO/IC 的 auth/lease obs push cells 各为 12/12，AO/AC 各为 16/16，最大推高均为 400,000,000 ns。

- **R03 / H32a：** `mid_write` 使 IO/IC 各 `live_store_damaged=4`；AO/AC 保留旧有效 live，每单元 `loaded_ok=1, WVR=0, live_store_damaged=0, temp_cleaned_total=1`（R03+R05 每臂合计 8）。IO 恢复写只恢复后续加载，不能追回已经发生的 WVR。
- **R04 / H32b：** `pre_anchor` 窗口四臂各 `first_load_status=4`；fail-open 8 单元各 WVR=1，fail-closed 8 单元拒绝。计入 R06，四臂各 `anchor_lag_exposed=8/8`，原子替换不消除两文件顺序窗口。
- **R05 / H32c：** 原子 `pre_rename` 留下完整 temp，restart 清理；R03/R05 的 AO/AC 每单元 `temp_residue_after_fault=1, temp_cleaned_total=1`，两臂各清理 8 次，全矩阵 `temp_residue_final=0`。
- **R06 / H32d：** `pre_anchor`→恢复写→`mutate(corrupt)`；C 臂锁存、跳过恢复写。四臂均 `first_load_status=4, last_load_status=3, repaired=0, final_store_valid=0`，恢复写不保证后续加载有效。

真实 SQLite 字节摘要前缀：R01/R02/R05 原地 `78731eab`、原子 `9530f4d8`；R03 原地故障后 `59ba1167`、IO 恢复写后 `6626d9ea`，原子残留 temp `df900cf4`；R04 原地 `bd24594c`/原子 `45f599c3`，IO 恢复写后 `e6e380a8`、AO `9f57918e`。归档 [raw.jsonl](../experiments/exp030/results/raw.jsonl) 为 **96 行、814,768 bytes**，SHA-256 `8890e8d3bd36d36ad66158088c8763770c73d6d5ad869e70a080fe4a13343fed`；[summary.json](../experiments/exp030/results/summary.json) 为 **279,063 bytes**，SHA-256 `14b49113327672acf042f6cd00ebd3a7637d5afa2b64800c2e8f22fa1af21e05`。两次签名均为 `cf0723fc4d84435864cbf5156631bdaa9b33b654a9eaa5150f1c94d1cd7296ee`；pinned Python 3.12.14 / SQLite 3.53.1，逐字节复现需同环境。

`mid_write` 是受控部分 SQL 状态，非真实页撕裂；`os.replace` 不验证 fsync/WAL、真实断电或掉电持久。不覆盖并发/多实例/多主机、网络、真实 NTP/漂移、跨库原子、exactly-once、吞吐或尾延迟。96 单元 PASS 不是修复、生产恢复协议、真实崩溃恢复或安全批准；生产持久化仍**未实现、defer、不启动**，多实例共享水位仍 defer。

## EXP-031：两层独立持久化水位边界

N/A/L/B × R01–R06 × Q0–Q3 共 **96 单元 × 61 字段**，每脚本两次 restart。`decision=PASS`、`failures=[]`、`runs_consistent=true`，H34a–d 均“支持”；仅表示预注册期望在 96/96 单元复现，不是系统安全。

N 不持久化，A 仅持久化 authority 可见性层，L 仅持久化 lease TTL 层，B 两层独立持久化；四臂均有进程内单调水位。`watermark_auth.db` 和 `watermark_lease.db` 各有独立的 `watermark`/`meta` 表，键分别为 `'authority'`/`'lease'`，校验与 `gen` 独立；`authority.db.wm_epoch` 的同名两行独立更新。每层 `gen=max(local_gen, 该层 anchor_epoch)+1`，store 原地覆盖提交后才更新该层锚点。恢复逐层独立 fail-open：失败层归 T0，不阻断、不重置、不继承另一层。store 与锚点非原子，两层之间也非原子，不声称跨库/跨层原子性。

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

与时钟步进/可见性边界的关系是：成功恢复的 authority 高水位保护撤销可见性、抑制 WVR；成功恢复的 lease 高水位保护 TTL、抑制 resurrection/extension。两层独立，单层保护不能自动跨层继承；B 在 R02/R05 等场景仍承担 fail-open/repaired 代价，并不保证全矩阵风险为零。提交路径与层间边界见[持久化备忘](durable-high-water-feasibility.md#exp-031两层独立持久化水位)。

EXP-031 是单机、确定性、单进程受控原型，使用真实 SQLite 文件/字节/SHA-256，无 sleep、RNG、线程、子进程或网络。它不是真实断电、文件系统撕裂、fsync/WAL 语义、并发、多实例/多主机、生产恢复或生产持久化证据，不是修复协议、安全批准或生产协议；未实现跨库/跨层原子性。**生产持久化仍 defer / 未实现；多实例/多主机仍 defer；durable 备忘「设想 3」仍未做。**

## 对设计与 RFC-009 的含义

RFC-009 已规定使用一个可信主机时钟，并指出现存租约区间内的 backward jump 会延长有效时长，而下一次成功 acquire 或显式 `reap_expired()` 才清除过期及无日期 token（[RFC-009:30-35](../rfcs/009-version-fenced-dependencies.md#L30)）。EXP-023/024/025/026/027/028/029/030 没有改变这项契约；EXP-025 仅在实验中证实两层危害可由 A/L 独立分解、由 AL 同时压零，并量得相应代价；EXP-026 增加重启维度，表明这些进程内保护随高水位丢失而失效、重新观测高位后可重建；EXP-027/028/029 只增加单机受控的持久化时机、恢复状态变异与多次重启/再变异证据；EXP-030 再增加写入期故障/原子替换的单机受控原型证据，不进入 RFC-009。

Q3 的 `visible_at_ns <= now` 谓词若要支持“撤销一旦可见便保持可见”，需要 `now` 对该语义单调。EXP-025 的受控结果表明 authority 单层消除可见性复活、lease 单层消除租约延长/复活、AL 同时消除两类；它没有把实验包裹变成通用修复。reap 仍只清租约，不保护 authority 栅栏，设计仍需分别考虑两层单调性及观测推高、pre-issuance 放行等代价。

本备忘不修改 `cst/` 核心，也不修改 RFC-009。EXP-027/028/029/030 的 `watermark.db` 与 EXP-028/029/030 的 `wm_epoch` 不是生产实现；损坏、陈旧、部分写与未知版本已有受控模型证据，EXP-029 已受控覆盖双次重启、D 写回自愈、F 锁存及 R06 再变异；EXP-030 已受控覆盖写入期故障/原子替换；但真实崩溃/断电恢复、文件系统撕裂、fsync/WAL、并发、多实例与多主机仍须另行评估。是否需要 RFC 勘误或扩写，由维护者另行决定。

## 高水位包裹的收益与代价

EXP-024 的六个 `-M` 臂用一个高水位同时包裹两层，均为 `WVR=0`，并保持 `lease_resurrected=0`、`revocation_invisible_again=0`、`effective_extension_ns=0`（[EXP-024 README:3-8](../experiments/exp024/README.md#L3)，[protocol:68-70](../experiments/exp024/protocol.md#L68)）。EXP-025 则用 A/L/AL 矩阵完成分解：A 只消除 authority 复活，L 只消除租约 extension/resurrection（仍有 WVR=21），AL 才把两类全压零。EXP-023 的配对臂同样把 extension/resurrection 压为零，但其 S11-M 仍受上述计数 ERRATUM 约束，不能据此改称整个实验 PASS。

代价同样可见。EXP-025 A/L 各在 28 个单元推高相应观测，最大 700,000,000 ns；AL 两类各 28 个。L/AL 各有 4 个 pre-issuance 放行。EXP-024 的 S10-M（与 EXP-023 S04-M 同类）也把回拨到签发前的拒绝变为放行，S08-M 则因高水位已越过 expiry 而保留过期行（[EXP-024 README:7-8](../experiments/exp024/README.md#L7)，[protocol:65-70](../experiments/exp024/protocol.md#L65)）。这些变化和依赖单事务、fence/receipt、部分唯一索引的 Q3 构造保证，都禁止把零危害指标解释成单向安全收益。

EXP-023--026 的这些高水位都只是实验内、进程内注入包裹，状态在重启时丢失，而且本身不 reap 过期行。EXP-026 的 R02/R04 显示丢弃高水位后四臂收敛到 N；R06 显示重启后重新观测高位可重建保护。其代价也须保留：A/L 各有 12 个相应观测推高单元，AL 两类各 12 个，最大均为 `700,000,000 ns`。这些实验没有持久化实现；这些包裹不是已实现修复，也不是安全批准（[EXP-023 README:28-30](../experiments/exp023/README.md#L28)，[EXP-024 protocol:50-53](../experiments/exp024/protocol.md#L50)，[EXP-025 README](../experiments/exp025/README.md)，[EXP-026 README](../experiments/exp026/README.md)）。

EXP-027 进一步限定同步与延迟持久化的取舍：D 在受控重启/崩溃窗口保持保护，但 authority/lease 观测推高 cell 各 16，并因同步路径产生更多 `persist_writes`；W 各 12，在正常 flush 后保持保护，却在 R04 丢失窗口产生 `WVR=1`。两臂最大推高均为 700,000,000 ns，`pre_issuance_ok=0`。这些是原型计数与语义代价，不是 fsync、吞吐或尾延迟测量；高水位仍是实验包裹，生产实现未实现。

## 禁止外推

EXP-031 的两层独立 store、逐层 fail-open 与写回自愈只构成单机受控证据；不得外推真实断电/文件系统撕裂/fsync/WAL、并发、多实例/多主机或跨库/跨层原子性，不得称为生产实现、修复协议或安全批准。生产持久化仍 defer / 未实现，多实例仍 defer；repaired 不追回既有 WVR、extension 或 resurrection。

不得从本备忘声称真实 NTP 或漂移行为、分布式时钟共识、多主机/多进程保证、跨库原子、exactly-once、生产安全、吞吐或尾延迟；不得把高水位称为已实现修复；不得把 EXP-026/027/028/029 的 `PASS` 说成修复、真实崩溃/断电恢复或生产持久化实现；不得把 EXP-024/025/026/027/028/029 的 `PASS` 或任何 `WVR=1` 描述为安全通过；不得把 EXP-027/028/029 的 D/F 臂、`watermark.db` 或 `wm_epoch` 说成 `cst/` 实现、安全批准、生产恢复协议或多主机证据。不得声称 EXP-028 覆盖文件系统撕裂、多次重启，或 stale 检测在 `wm_epoch` 同时回滚时仍有效；不得把 EXP-029 的 D 自愈解释为追回既有 WVR/租约损失，或把 F 锁存解释为进程 abort/只读降级；双次受控重启不覆盖 WAL/fsync 顺序或任意多变异长序列，stale 仍依赖锚点未与水位库同时回滚。不得把 EXP-030 的 `mid_write` 说成真实页撕裂、`os.replace` 说成 fsync/WAL/掉电持久，或把 96 单元 PASS 说成修复、安全批准、生产恢复协议、真实崩溃恢复或多实例证据；多实例共享水位仍 defer。不得暗示外部项目采用 CST。

本备忘也不是 P3 重开、P1 原生集成或修改 RFC-009 的证据。EXP-023 的归档 decision 始终是 `COUNTEREXAMPLE`，S11-M 的计数 ERRATUM 必须如实保留；EXP-024 的 `PASS` 只表示预注册风险被复现，EXP-025 的 `PASS` 只表示双层分解及代价被复现，EXP-026 的 `PASS` 只表示预注册重启持久性边界被复现，EXP-027 的 `PASS` 只表示预注册持久化时机边界被复现，EXP-028 的 `PASS` 只表示预注册恢复状态变异边界被复现，EXP-029 的 `PASS` 只表示预注册多次重启与恢复/再变异边界被复现，EXP-030 的 `PASS` 只表示预注册写入期故障与原子替换边界被复现。现有 P3 决策的准确表述仍是：受控本地证据尚未证明通用协调器优于持有相同业务信息的手写编排，未被证伪不等于无用（[P3 决策:55-66](p3-federation-decision.md#L55)）。
