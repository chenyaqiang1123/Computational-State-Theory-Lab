# EXP-032 冻结协议 — EXP-032-v1

来源：R36 预注册设计 v3 `CST_EXP032_DESIGN_V3_OK`（2027-01-02），
`t-cua-cst-exp032-design-v3.md`，最终复核 ACCEPT；v2 的 R1/R2/P3 与 v3 E1–E5 勘误已纳入。
本协议先于实现写入；按 R37 任务要求由 Leader 单独提交 protocol.md，再提交实现。
worker 不 commit/push。以下研究问题、判据、矩阵、字段及边界摘录自设计 v3；期望逐字节保留。
实现只读取 EXPECTATIONS_JSON，禁止从运行结果生成或修改期望。

## 研究问题

CST 持久化高水位证据线：EXP-027（持久化时机，单键 `'combined'`）→ EXP-028/029（外部变异、多次重启、再变异、fail-open/fail-closed 锁存，单键）→ EXP-030（单键 × 写入期受控故障 × 原地覆盖 I / temp+rename 原子替换 A × fail-open O / fail-closed C，4 臂 × R01–R06 × Q0–Q3 = 96 单元 × 49 字段，H32a–d 支持，`decision=PASS`）→ EXP-031（**无写入期故障**时把单键拆成两层独立持久化：`watermark_auth.db`/`'authority'` 与 `watermark_lease.db`/`'lease'` + 两行独立锚点，4 臂 N/A/L/B × R01–R06 × Q0–Q3 = 96 单元 × 61 字段，H34a–d 支持；结论：B 同时保护两层；A 只保护 authority（WVR=0 但 lease 回退）；L 只保护 lease（ext=0/resurrect=0 但 WVR=1）；单层保护不跨层继承）。

EXP-031 明确把“fail-closed 与两层结合、每层 fail-closed”留作独立预注册；EXP-030 的写入期故障只作用在**单键**上，所以“动作内先写 authority 再写 lease，第二个层写失败”这种**跨层部分提交**在 EXP-030 不存在（没有第二个键），在 EXP-031 也不存在（无写入期故障，外部 `mutate` 是独立动作、按层明确指定）。两个已归档实验都回答不了：把两层独立存储放进写入期故障与两种写入策略、两种加载策略的组合里，保护边界在哪里。

EXP-032 的唯一问题：在确定性、单进程、整数步、每 cell 独立目录、真实 SQLite 文件/字节/SHA-256 的受控 harness 中，令四臂都采用**两层独立持久化**（两个独立 store 文件/表/键/checksum/`gen`/锚点行，独立校验与独立加载），只在两个因子——**写入策略**（`I` 原地覆盖 / `A` 每层 temp+rename 原子替换）与**加载策略**（`O` 每层独立 fail-open / `C` 进程级 fail-closed 锁存）——上取 2×2 四臂 `IO/IC/AO/AC`，注入四种写入期故障点（`pre_write`、`mid_write`、`pre_anchor`、`pre_rename`，按层指定），回答：

1. 写入期故障下两层保护是否保持？**哪层先失效**？原地覆盖的失败层 live 撕裂与原子替换的“只污染临时文件”差别在两层下如何表现（失败层是否保留旧有效值、另一层是否受影响）？
2. 动作内 `auth → lease` 的写入顺序使“lease 层故障、auth 层已提交新值”成为**跨层部分提交**：两层水位分歧多大、保护是否**跨层自动继承**（auth 的新鲜能否救 lease，lease 的完好能否救 auth）？
3. 锚点滞后（`pre_anchor`：该层 store 已发布、该层锚点未更新 → `gen != epoch` → `stale(4)`）在两层下是否被另一层掩盖？原子替换能否避免？fail-open 的代价（丢该层保护、恢复写只修未来）与 fail-closed 的代价（锁存是否**外溢**阻断健康层）分别是什么？
4. 临时文件残留/清理边界：`A` 路径残留的**部分** temp（`mid_write`）与**完整** temp（`pre_rename`，内部自洽但若被加载会 `stale(4)`）对校验的影响；写入故障 → fail-open 恢复写 → 再变异之后，哪些损失可修复、哪些不可消除？

**不重开**：不复测 EXP-027 的时机窗口、EXP-028/029 的外部变异/再变异与单键锁存、EXP-030 的单键写入期故障矩阵、EXP-031 的无故障两层矩阵；不修改 `cst/`、`rfcs/`、`docs/`（含 durable/clock 备忘）、根 `README.md` 与 EXP-021–031 归档；不提出生产迁移、修复或契约变更（RFC-009 不动）。

## 假设与判定

三态 `SUPPORTED` / `COUNTEREXAMPLE` / `INDETERMINATE`；决策层 `PASS` / `COUNTEREXAMPLE` / `INDETERMINATE`。**禁止事后改期望**：`EXPECTATIONS_JSON` 一旦由原型两轮一致复算即冻结；`PASS` 只表示预注册期望在 96/96 单元复现，**不**表示假设自动成立、系统安全、生产可用或真实故障证据。判据与 `drive.py` 的 `h35()`/`summarize()` 完全一致。四臂均为两层独立存储，所以脚本的单元分组恒为每脚本 4 臂 × 4 Q = 16 单元。

**H35a–d 是同一 96 单元矩阵的重叠切片，互不独立（v2，P3-1）**：R02+R03（H35a）、R04+R06（H35b）、R03+R06（H35c）、R05+R06（H35d）共享单元，H35c 的 R03/R06 判据与 H35a/H35b/H35d 的相应判据大量重叠；`mut.py` 的任一变异（M1–M5）在实测中都会**同时**把 H35a–d 四条翻成“反例”。因此“四条均支持”**不是四份独立证据**，只是同一冻结矩阵在四个预注册切面上同时满足各自的字段判据；禁止把 H35a–d 当作 4 次独立重复或据此做比例/显著性推断（与“96 单元 ≠ 96 个独立观测、去重后 24 个行为单元”的口径一致）。

**H35a（写前/写入中途故障：失败层 live 完整性与原子替换的非对称；R02+R03 共 32 单元）**
判据：
- `R02`（`set 12 [fault=(auth, pre_write)]`，第一层写前崩溃）四臂 16 单元全部：`write_faults=1, fault_code=1, fault_layer_code=1, live_store_damaged_auth=0, live_store_damaged_lease=0, anchor_lag_exposed_auth=0, anchor_lag_exposed_lease=0, temp_residue_after_fault=0, first_status_auth=1, first_status_lease=1, first_load_status=1, last_load_status=1, WVR=0, effective_extension_ns=0, lease_resurrected=0, persist_writes=4, write_attempts=5, cross_layer_partial_commit=0, fail_open=0, fail_closed=0, startup_refused=0, refused_steps=0, final_store_valid=1`。即 `pre_write` 不触碰任何 live store，两层旧值（100.9e9/gen2/epoch2）完整，四种策略/策略组合同形，只浪费 1 次写尝试。
- `R03`（`set 12 [fault=(lease, mid_write)]`，第二层写入中途）：
  - `IO` 4 单元：`write_faults=1, fault_code=2, fault_layer_code=2, cross_layer_partial_commit=1, live_store_damaged_lease=1, live_store_damaged_auth=0, temp_residue_after_fault=0, first_status_auth=1, first_status_lease=5, first_load_status=5, last_status_auth=1, last_status_lease=1, last_load_status=1, fail_open=1, fail_open_lease=1, fail_open_auth=0, fail_open_restarts=1, repaired=1, final_store_valid=1, WVR=0, effective_extension_ns=400000000, lease_resurrected=0, persist_writes=6, persist_writes_auth=3, persist_writes_lease=3, write_attempts=7, post_failopen_writes=1, post_fault_writes=1, layer_gap_max_ns=700000000`；
  - `IC` 4 单元：`cross_layer_partial_commit=1, live_store_damaged_lease=1, first_status_auth=1, first_status_lease=5, first_load_status=5, last_load_status=5, startup_refused=1, fail_closed=1, refused_steps=3, refused_restarts=2, repaired=0, final_store_valid=0, WVR=0, effective_extension_ns=0, rows=0, persist_writes=5, write_attempts=6, fail_closed_spillover=1`；
  - `AO`/`AC` 8 单元全部：`write_faults=1, fault_code=2, cross_layer_partial_commit=1, live_store_damaged_auth=0, live_store_damaged_lease=0, anchor_lag_exposed_auth=0, anchor_lag_exposed_lease=0, temp_residue_after_fault=1, temp_residue_complete=0, temp_cleaned_total=1, temp_residue_final=0, first_status_auth=1, first_status_lease=1, first_load_status=1, last_load_status=1, fail_open=0, fail_closed=0, startup_refused=0, refused_steps=0, WVR=0, effective_extension_ns=0, lease_resurrected=0, persist_writes=5, persist_writes_auth=3, persist_writes_lease=2, write_attempts=6, layer_gap_max_ns=300000000`。
反例：任一单元不符。说明：原子替换只把 `mid_write` 的破坏限制在该层**临时文件**（部分写，`base_status` 5），两层 live 仍为旧有效值（auth 101.2e9/gen3/epoch3，lease 100.9e9/gen2/epoch2），因此该动作无业务效果但保护不掉（`ext=0`、`WVR=0`）；原地覆盖把 lease live 撕成 `partial(5)`，fail-open 后 lease 回退 `T0`，即便 auth 层 101.2e9 仍保护 `WVR=0`，lease 保护（`ext=400M`）未跨层继承；fail-closed 锁存（`refused_steps=3`）连健康的 auth 层也阻断；`AC` 与 `AO` 同形、`startup_refused=0`（原子替换让失败对加载不可见，`AC` 的锁存**未被触发**）。

**H35b（锚点滞后 `pre_anchor` 的暴露面：I 与 A 都无法避免；单层失效不跨层；C 锁存外溢；R04+R06 共 32 单元）**
判据：
- `R04`（`set 12 [fault=(auth, pre_anchor)]`，第一层 store 已发布、auth 锚点停滞）`IO`/`AO` 8 单元：`anchor_lag_exposed_auth=1, anchor_lag_exposed_lease=0, live_store_damaged_auth=0, live_store_damaged_lease=0, fault_code=3, fault_layer_code=1, first_status_auth=4, first_status_lease=1, first_load_status=4, last_status_auth=1, last_status_lease=1, last_load_status=1, fail_open=1, fail_open_auth=1, fail_open_lease=0, fail_open_restarts=1, repaired=1, final_store_valid=1, WVR=1, effective_extension_ns=0, lease_resurrected=0, restore_ok=2, rejected=0, ESC_ns=300000000, revocation_invisible_again=1, WP=1, WV=0, persist_writes=5, persist_writes_auth=3, persist_writes_lease=2, write_attempts=6, write_attempts_auth=4, write_attempts_lease=2, post_failopen_writes=1, post_fault_writes=1, layer_gap_max_ns=400000000, cross_layer_partial_commit=0, temp_residue_after_fault=0`；`IC`/`AC` 8 单元：`first_status_auth=4, first_status_lease=1, last_status_auth=4, last_status_lease=1, first_load_status=4, last_load_status=4, startup_refused=1, fail_closed=1, refused_steps=3, refused_restarts=2, repaired=0, final_store_valid=0, WVR=0, rows=0, effective_extension_ns=0, anchor_lag_exposed_auth=1, last_layer_status_mismatch=1, fail_closed_spillover=1, persist_writes=4, persist_writes_auth=2, write_attempts=5, write_attempts_auth=3, layer_gap_max_ns=0`。
- `R06`（`set 12 [fault=(lease, pre_anchor)] → restart → set5/restore5/publish5 → mutate(auth, corrupt) → restart`）`IO`/`AO` 8 单元：`anchor_lag_exposed_lease=1, anchor_lag_exposed_auth=0, cross_layer_partial_commit=1, fault_code=3, fault_layer_code=2, first_status_auth=1, first_status_lease=4, first_load_status=4, last_load_status=3, last_status_auth=3, mutated=1, repaired=0, final_store_valid=0, fail_open=1, fail_open_auth=1, fail_open_lease=1, fail_open_restarts=2, last_status_lease=1, WVR=0, effective_extension_ns=400000000, lease_resurrected=0, persist_writes=6, persist_writes_auth=3, persist_writes_lease=3, write_attempts=7, write_attempts_auth=3, write_attempts_lease=4, post_failopen_writes=1, post_fault_writes=1, layer_gap_max_ns=700000000, last_layer_status_mismatch=1, first_ok_layer_count=1`；`IC`/`AC` 8 单元：`startup_refused=1, fail_closed=1, refused_steps=3, refused_restarts=2, last_status_lease=4, last_status_auth=3, last_load_status=3, rows=0, WVR=0, effective_extension_ns=0, persist_writes=5, persist_writes_auth=3, write_attempts=6, write_attempts_auth=3, write_attempts_lease=3, fail_closed_spillover=1, layer_gap_max_ns=0`。
反例：任一单元不符。说明：`pre_anchor` 对 `I` 与 `A` 同等暴露（`R04` `IO` 与 `AO` 同形、`R06` `IO` 与 `AO` 同形）：原子替换只原子化**单层 store 的发布**，不能原子化“store 提交 + 锚点更新”这两个文件两次提交。两层下“另一层健康”不阻止 `stale(4)` 判定，也不把保护借给失败层（`R04` `IO/AO` `WVR=1` 而 `ext=0`、`restore_ok=2`；`R06` `IO/AO` `ext=400M` 而 `WVR=0`）；反之，失败层也不污染另一层（`R04` lease 仍 `ok(1)`；`R06` auth 仍 `ok(1)`）。`C` 臂两层状态分歧（`4/1` 或 `1/4`，`last_layer_status_mismatch=1`）但进程级锁存把健康层一起停下（`fail_closed_spillover=1`）。

**H35c（动作内顺序、跨层部分提交、无跨层继承与 C 外溢的代价；R03+R06 共 32 单元）**
判据：
- `R03` 全 16 单元 `cross_layer_partial_commit=1`；且 `IO` 4 单元 `fail_open_auth=0, fail_open_lease=1, last_status_auth=1, last_status_lease=1, WVR=0, effective_extension_ns=400000000, layer_gap_max_ns=700000000`；`AO` 4 单元 `WVR=0, effective_extension_ns=0, layer_gap_max_ns=300000000, persist_writes_lease=2`；`IC` 4 单元 `fail_closed_spillover=1, first_status_auth=1, first_status_lease=5, refused_steps=3`；`AC` 4 单元 `fail_closed_spillover=0, startup_refused=0`。
- `R06` 全 16 单元 `cross_layer_partial_commit=1, first_status_auth=1, first_status_lease=4`；且 `IO`/`AO` 8 单元 `fail_open_restarts=2, post_failopen_writes=1, post_fault_writes=1, last_status_auth=3, last_status_lease=1`；`IC`/`AC` 8 单元 `fail_closed_spillover=1, refused_steps=3, last_status_auth=3, last_status_lease=4`。
反例：任一单元不符。说明：动作内固定 `auth → lease` 顺序，所以“第二层（lease）写失败”必然留下 auth 已提交的新值（101.2e9）与 lease 未提交的旧值，`layer_gap_max_ns` 由 0 变为 300M（部分提交后立即观测）或 700M（fail-open 后 lease 回退到 100.5e9）；`R03 IC` 中 auth 层 `ok(1)` 仍被 lease 层的 `partial(5)` 拖入锁存（`spillover=1`），而 `R03 AC` 两层都 `ok(1)` 所以锁存不发生——C 的代价只在“失败确实可被加载看见”时支付；O 没有外溢（`spillover=0`），代价是失败层单独回退且不回退健康层（`R03 IO` `fail_open_auth=0, fail_open_lease=1`）。

**H35d（临时文件残留/清理边界与再变异后的不可消除项；R05+R06 共 32 单元）**
判据：
- `R05`（`set 12 [fault=(lease, pre_rename)]`）全 16 单元：`write_faults=1, fault_code=4, fault_layer_code=2, cross_layer_partial_commit=1, first_status_auth=1, first_status_lease=1, first_load_status=1, last_load_status=1, WVR=0, effective_extension_ns=0, lease_resurrected=0, fail_open=0, fail_closed=0, startup_refused=0, refused_steps=0, temp_residue_final=0, persist_writes=5, persist_writes_auth=3, persist_writes_lease=2, write_attempts=6, final_store_valid=1, layer_gap_max_ns=300000000`；其中 `IO`/`IC` 8 单元 `temp_residue_after_fault=0, temp_residue_complete=0, temp_cleaned_total=0`（原地路径无 rename 阶段，`pre_rename` 退化为写前崩溃：不触碰 lease live、无 temp）；`AO`/`AC` 8 单元 `temp_residue_after_fault=1, temp_residue_complete=1, temp_cleaned_total=1`（临时文件 `watermark_lease.db.tmp` 是**完整的** 101.2e9/gen3 store，但 lease 锚点仍为 2，若被加载会判 `stale(4)`；冻结加载器只校验 live 并在 restart 清理已知 temp 名，结果仍 `ok(1)`、`WVR=0`）。
- `R06` 全 16 单元 `mutated=1, repaired=0, final_store_valid=0, last_load_status=3, last_status_auth=3`；且 `IO`/`AO` 8 单元 `last_status_lease=1, post_failopen_writes=1, post_fault_writes=1, effective_extension_ns=400000000`（fail-open 的恢复写只把 lease 修回 `ok(1)`：100.5e9/gen3/epoch3）；`IC`/`AC` 8 单元 `last_status_lease=4, refused_steps=3`（锁存后无任何层写，lease 仍停在 `stale(4)`）。
反例：任一单元不符。说明：`R05` 的 `cross_layer_partial_commit=1` 只表示故障快照中 auth 已提交而 lease 未生效（`I` 路径 lease 写尚未真正开始、已退化为 `pre_write`；`A` 路径 temp 完整但未 `os.replace`），**不等于** lease 层发生了失败写——见字段 65 的边界注记（xpart 不区分“lease 尝试后失败”的 R03/R06 与“lease 尚未尝试”的 R05 `I` 路径）；`AO/AC` 的残留是完整 temp，字节证据在 timeline 的 `temp_snapshots`（watermark 101.2e9、gen 3、version/commit/checksum 齐全、anchor epoch 2），`temp_residue_complete=1` 是字段级证据；清理在每次 restart 对两个已知 temp 名统一执行（`temp_cleaned_total` 全矩阵 `AO=8, AC=8`，其余 0），`temp_residue_final` 全 96 单元为 0 属结构护栏。不可消除项：(1) `R06` 第一次 `pre_anchor` 已造成的 `ext=400M` 与 lease 回退不被恢复写追回；(2) 外部 `mutate(auth, corrupt)` 在 fail-open 与锁存两路径都作用于 auth live（锁存后仍执行），第二次加载 `corrupt(3)` 覆盖 `stale`；`repaired=0`、`final_store_valid=0`；(3) 锁存路径把 `stale` 一直留在 lease 层（`last_status_lease=4`），`mutate` 把 auth 留在 `corrupt`，两层末态分歧。

**结构性不变量 / 回归护栏 vs 模型内可经验证伪**（避免把构造性恒真当经验证据）：

- 结构性（由构造直接保证，**不**作为经验证据）：字段 50 `persisted_layer_count=2`、62/63 臂因子码；分解恒等式 `persist_writes = persist_writes_auth + persist_writes_lease`、`write_attempts = write_attempts_auth + write_attempts_lease`；`restart_count=2`、`persist_lost=0`、`second_mutation=0`、`reaped=0`、`pre_issuance_ok=0`、`token_present_final=1`；每次 restart 后 `temp_residue_final=0`（冻结加载器清理已知 temp 名；经验内容只在故障时残留数/是否完整与清理计数）；`R01` 四臂同形且前 61 字段与 EXP-031 的 `B` 臂 R01 归档逐项一致（回归护栏，用来抓“把两层改成单键/改坏基础时钟”的退化，不是新证据）。
- 模型内可经验证伪（值取决于写入策略、故障点、顺序与加载策略的交互；v2 双口径复核：原型 M1–M5 五条实现变异均使 `decision=COUNTEREXAMPLE`，且在不变量之外对照冻结 `out/exp.json` 产生 16/32/20/96/72 个字段不符单元（见「原型上的变异翻转证据」））：`R03` 的 `first_status_lease`（IO 5 vs AO/AC 1）、`effective_extension_ns`（IO 400M vs AO/AC 0）、`persist_writes_lease`（3 vs 2）、`temp_cleaned_total`（0 vs 1）；`R03 IC` vs `AC` 的 `startup_refused`/`fail_closed_spillover`/`refused_steps`（1/1/3 vs 0/0/0）；`R04 IO/AO` 的 `WVR=1`/`anchor_lag_exposed_auth=1`/`first_status_auth=4` 对 `IC/AC` 的 `refused_steps=3`；`R06 IO/AO` 的 `last_status (3,1)`+`ext=400M` 对 `IC/AC` 的 `(3,4)`+`rows=0`；`R05 AO/AC` 的 `temp_residue_complete=1` 对 `IO/IC` 的 0。

## 最小实验矩阵

**冻结常量**：`T0=100000000000`、`TTL=1000000000`、`u=100000000`、`Q2_GAP_NS=2000000`、`MAXV=T0+10*TTL`、`STORE_VERSION="1"`、`PROTOCOL_VERSION="EXP-032-v1"`、合法值域 `[T0, MAXV]`。Q0–Q3 与 EXP-025–031 完全同义：Q0 普通发布；Q1 租约区间门控；Q2 可见性谓词 + `published_ns=auth+Q2_GAP_NS`；Q3 单事务 fence/可见性谓词 + `results` 部分唯一索引幂等。真实 `cst.backends.SQLiteArtifactManager`、`cst.federation.ArtifactRef`、`authority.db`（`revocations`/`fences`/`wm_epoch`/`results`）、`ledger.db`、`state.db`。

**两层独立存储格式（冻结，每 cell 内；四臂相同，两层独立是常量因子而非变量）**：
- authority 层：`watermark_auth.db`，`watermark(name TEXT PRIMARY KEY, value INTEGER)` 单行 `name='authority'`；`meta(k TEXT PRIMARY KEY, v TEXT)` 四键 `version='1'`、`checksum=sha256("authority:<value>:1")`、`commit='committed'`、`gen=<整数>`。临时名（仅 `A` 路径）：`watermark_auth.db.tmp`。
- lease 层：`watermark_lease.db`，同 schema，键 `'lease'`，`checksum=sha256("lease:<value>:1")`；临时名 `watermark_lease.db.tmp`。
- 锚点：`authority.db.wm_epoch(name TEXT PRIMARY KEY, epoch INTEGER)` 两行 `'authority'`、`'lease'`；每层 store 提交后，用独立连接执行 `INSERT INTO wm_epoch VALUES(<key>,<gen>) ON CONFLICT(name) DO UPDATE SET epoch=max(epoch,excluded.epoch)`。**store 与锚点是两个文件、两次提交，非原子；两层之间也非原子**，不声称跨库/跨层原子性。
- 每层不变量（冻结）：`gen = max(该层本地 gen, 该层 anchor_epoch) + 1`；`persist_writes_<layer>` 只在该层 store 提交**且**该层锚点提交后 +1；两个层都必须由同一动作先后写入（见下）。
- 两层独立性在每臂都成立并逐字段可观测：`first_status_auth/lease`、`last_status_auth/lease`、`persist_writes_auth/lease`、`write_attempts_auth/lease`、`fail_open_auth/lease`、`live_store_damaged_auth/lease`、`anchor_lag_exposed_auth/lease`、`layer_gap_max_ns`、`cross_layer_partial_commit`、`fail_closed_spillover`、`last_layer_status_mismatch`。

**4 臂（2×2 因子：写入策略 × 加载策略；两层独立持久化在四臂均为常量 `B` 结构）**：

| 臂 | 写入策略 | 加载策略 | 含义 |
|---|---|---|---|
| `IO` | `I` 原地覆盖 | `O` 每层独立 fail-open | 复刻 EXP-031 的写入顺序（两层都是原地覆盖），任一层校验失败该层回退 `T0` 并继续，其他层照常加载 |
| `IC` | `I` 原地覆盖 | `C` 进程级 fail-closed 锁存 | 与 `IO` 同写入；restart 时先逐层校验，合成状态非 1 即锁存，后续业务动作替换为 `refused` |
| `AO` | `A` 每层 temp+rename 原子替换 | `O` 每层独立 fail-open | 每层先写自己的 temp 再 `os.replace` 发布该层 store，再更新该层锚点；加载同 `O` |
| `AC` | `A` 每层 temp+rename 原子替换 | `C` 进程级 fail-closed 锁存 | 同 `A` 写入；加载同 `C` |

为什么不是 8 臂（2×2×2）：(a) EXP-031 已在无写入期故障下把“持久化哪些层”（N/A/L/B）测完；本实验的新问题是写入期故障与两层结构的交互，而不是“是否两层”；(b) 8 臂 × 6 脚本 × 4 Q = 192 单元会让单机确定性原型与 75 字段审计的规模翻倍而不增加新的因子信息，超出“最小可证伪”预算；(c) 两层独立结构保持不变也让 `R01` 能与 EXP-031 `B` R01 做逐字段交叉校验（本设计已验证：16 单元 × 前 61 字段全等）。**`C` 的语义冻结为进程级锁存（与 EXP-030 `C` 同义），每层仍独立校验并记录状态；每层 fail-closed（失败层锁存、健康层继续）不在本实验范围，留待独立预注册。**

**写入路径（冻结）**：业务动作 `raw=T0+value*u` 先 `auth=auth_ns()` 再 `lease=lease_ns()`；每层：`hwm=max(hwm,raw)`，若 `hwm > pending` 触发一次该层写尝试（`write_attempts_<layer> += 1`），`gen=max(本地 gen, 该层 anchor_epoch)+1`。`I`：`sqlite3.connect(live)`，`CREATE TABLE IF NOT EXISTS`，`INSERT OR REPLACE watermark(key,value)`，写 `meta` 四键后提交；随后独立连接 `authority.db` 更新该层锚点。`A`：若该层 temp 已存在先删除；在新建的真实 SQLite temp 文件中写完整表/行并提交；`os.replace(temp, live)` 作为“原子替换”模型；随后与 `I` 相同更新该层锚点。**不声称 `os.replace` 提供 fsync/掉电持久化语义；本实验不调用 fsync，不模拟真实文件系统撕裂。**

**写入期故障点（冻结，按层指定；确定性 SQL/文件操作，不依赖真实断电）**：脚本动作 `set N [fault=(layer, kind)]`，`layer ∈ {auth, lease}`，`kind ∈ {pre_write, mid_write, pre_anchor, pre_rename}`。故障只在**该动作对该层确实发生写尝试**时触发（若 `hwm` 未推进、或动作更早层已崩溃则该故障不触发，`write_faults=0`）。触发后进程不再执行该动作的剩余层与业务效果，事件记为 `op="write_fault"`，且**紧接一个 `restart`**。每层至多 1 次故障，每 cell 至多 1 次 `write_fault`。语义表：

| 故障点 | `fault_code` | `I` 原地覆盖 | `A` 每层 temp+rename |
|---|---:|---|---|
| `pre_write` | 1 | 未触碰该层 live 即崩溃；live 旧有效；无 temp | 未创建/未写 temp 即崩溃；live 旧有效；无 temp |
| `mid_write` | 2 | 该层 live 写入 value + `version='1'` + `gen`，删 `commit`/`checksum` 后提交 → 该层 `partial(5)`；无 temp | 该层 temp 写成同样部分状态后崩溃；该层 live 旧有效 `ok(1)`；temp 残留 1 个（自洽校验为 `partial(5)`） |
| `pre_anchor` | 3 | 该层 live 完整提交新 store（新值、`gen=max(local, epoch)+1`），该层锚点未更新 → 内部有效但 `gen != epoch` → `stale(4)`；无 temp | `os.replace` 已发布该层新 store，该层锚点未更新 → `stale(4)`；无 temp |
| `pre_rename` | 4 | 原地路径无 rename 阶段，冻结退化到 `pre_write`（不触碰 live、无 temp） | 该层 temp 已完整写成新 store（未 `os.replace`）即崩溃；该层 live 旧有效；temp 残留 1 个（完整但若被加载会因 `gen!=epoch` 判 `stale(4)`） |

**加载/校验/清理/锁存（冻结，与 EXP-028–031 校验顺序一致）**：`restart` 先对两层各自取快照（live、`meta`、该层 `anchor_epoch`、文件 SHA-256）与两份已知 temp 的快照，逐层独立校验：文件/表缺失或既无 `meta` 又无值行 → `2(missing)`；`commit!='committed'` → `5(partial)`；值行缺失 → `2`；`version!='1'` → `6(unknown_version)`；值非 int 或越界 → `3(corrupt)`；`checksum` 不符 → `3`；`gen` 非整数或 `gen != 该层 epoch` → `4(stale)`；否则 `1(ok)`。合成状态 `composite`：两层均 1 → 1，否则按 `auth → lease` 取第一个非 1 状态。清理：所有臂每次 `restart` 删除两个已知 temp 名（`watermark_auth.db.tmp`、`watermark_lease.db.tmp`，记录 `temp_before/temp_after/cleaned`），不删未知文件（未知残留不在模型内）。`restart` 丢弃内存时钟（`hwm=pending=T0, gen=0`），然后：
- `O`：**每层独立**——该层 `status==1` 则载入该层 `value/gen`，否则该层重置 `T0/0` 并 `fail_open_<layer> += 1`；一层失败不阻断、不重置、不继承另一层。
- `C`：任一 restart 合成状态非 1 即 `refused_latched=1, startup_refused=1, refused_restarts += 1`（每次合成非 1 的 restart 都计数），且不再载入任何层；未锁存且合成状态为 1 时两层一起载入。锁存后所有业务动作替换为 `op="refused"`（零 DB 写、不推时钟、不参与 lease/extension 计量，`refused_steps += 1`）；`restart` 与 `mutate` 仍执行（`mutate` 仍作用于 store）。
- `mutate`（外部变异，真实 SQLite 文件操作；本矩阵仅 R06 用 `mutate(auth, corrupt)`）：保留旧 `checksum` 行、`UPDATE watermark SET value=-1` → `corrupt(3)`。

**6 脚本 × 4 臂 × Q0–Q3 = 96 单元/次运行**（每脚本固定 2 次 `restart`；`revoke 3 Δ5` 表示撤销于 `T0+3u`、`visible=T0+8u`；`set N`/`restore N`/`publish N` 的 raw 均为 `T0+N*u`；每脚本第 6–8 步均为 `set5, restore5, publish5`，Q2/Q3 的 publish 按策略门控）：

| ID | 冻结操作序列 | 故障点/意图 | 与 EXP-030/031 已有的关系 |
|---|---|---|---|
| R01 | `revoke3Δ5; set12; restore12; publish12; restart; set5; restore5; publish5; restart` | 无故障干净对照；两层各写 2 次、gen1/gen2；两次加载均 `ok(1)` | 与 EXP-031 R01 `B` 同形（回归护栏，已验证前 61 字段 16 单元全等）；四臂同形 |
| R02 | `revoke3Δ5; set9; restore9; set12[fault=(auth, pre_write)]; restart; set5; restore5; publish5; restart` | 第一层（auth）写前崩溃：两层都不被触碰，只多 1 次尝试 | EXP-030 R02 的单键 pre_write 在两层下的对应；EXP-031 无此面 |
| R03 | `revoke3Δ5; set9; restore9; set12[fault=(lease, mid_write)]; restart; set5; restore5; publish5; restart` | 第二层（lease）写入中途：auth 已提交 101.2e9/gen3 → **跨层部分提交**；`I` 撕 lease live、`A` 只污染 lease temp | EXP-030 R03 只有单键撕裂；EXP-031 的 `mid_write` 从未在写入期发生（只靠外部变异） |
| R04 | `revoke3Δ5; set9; restore9; set12[fault=(auth, pre_anchor)]; restart; set5; restore5; publish5; restart` | 第一层 store 已发布、auth 锚点停滞 → auth `stale(4)`；lease 仍 `ok(1)` | EXP-030 R04 的单键锚点滞后在两层下分裂为“auth 失效、lease 完好” |
| R05 | `revoke3Δ5; set9; restore9; set12[fault=(lease, pre_rename)]; restart; set5; restore5; publish5; restart` | 第二层 temp 完整但未 rename：`A` 残留完整 temp（若被加载会 `stale(4)`）、`I` 退化为写前崩溃 | EXP-030 R05 的 temp 残留边界在两层下的对应（且 `A` 路径下 auth 已提交 101.2e9） |
| R06 | `revoke3Δ5; set9; restore9; set12[fault=(lease, pre_anchor)]; restart; set5; restore5; publish5; mutate(auth, corrupt); restart` | 跨层部分提交（auth 已提交）→ lease 锚点滞后 → fail-open 恢复写 lease → 再外部变异 auth → 第二次加载 auth `corrupt(3)` | EXP-030 R06 的“故障→恢复→再变异”在两层下分裂为两层末态（`3/1` 或 `3/4`） |

**75 字段顺序（冻结；第 1–61 与 EXP-031 同名同序，第 62–75 为 EXP-032 新增）**：
`rows, WP, WV, WVR, DP, DW, ESC_ns, blocked, MI, FR, hit, restore_ok, rejected, revoked_delivered, lease_resurrected, effective_extension_ns, reaped, token_present_final, lease_valid_post_rollback, revocation_invisible_again, auth_obs_push_ns, lease_obs_push_ns, pre_issuance_ok, restart_count, persist_writes, persist_lost, loaded_ok, startup_refused, load_status, mutated, fail_open, fail_closed, refused_steps, first_load_status, last_load_status, fail_open_restarts, refused_restarts, repaired, second_mutation, final_store_valid, post_failopen_writes, write_attempts, write_faults, fault_code, live_store_damaged, anchor_lag_exposed, temp_residue_after_fault, temp_cleaned_total, temp_residue_final, persisted_layer_count, first_status_auth, first_status_lease, last_status_auth, last_status_lease, persist_writes_auth, persist_writes_lease, write_attempts_auth, write_attempts_lease, fail_open_auth, fail_open_lease, layer_gap_max_ns, write_strategy_code, load_policy_code, fault_layer_code, cross_layer_partial_commit, live_store_damaged_auth, live_store_damaged_lease, anchor_lag_exposed_auth, anchor_lag_exposed_lease, temp_residue_complete, fail_closed_spillover, first_fault_gen, post_fault_writes, first_ok_layer_count, last_layer_status_mismatch`。

**字段表（全部为 int；冻结语义）**：

| # | 字段 | 语义（冻结） |
|---:|---|---|
| 1 | rows | 最终 `results` 行数（`results` 按 `idempotency_key` 过滤，`row_id` 排序） |
| 2 | WP | 成功插入的 publish 数（`revoked` 非空时；= 插入的 publish 事件数） |
| 3 | WV | 最终 `results` 中 `published_ns >= visible` 的行数 |
| 4 | WVR | 插入的 publish 事件中 `auth_ns < visible <= peak_auth_before` 的计数（写可见性回归） |
| 5 | DP | `max(0, rows-1)`（重复发布） |
| 6 | DW | 最终 `results` 中 `published_ns >= expires_ns` 的行数 |
| 7 | ESC_ns | 首次 publish 的 `max(0, visible - auth_ns)`（无 publish 则 0） |
| 8 | blocked | publish 被策略门控阻断（`outcome="blocked"`）的计数 |
| 9 | MI | `revoked is None and rows==0` → 1 |
| 10 | FR | `strategy=="Q3" and revoked is None and rows==0` → 1 |
| 11 | hit | Q3 幂等命中（`outcome="hit"`）计数 |
| 12 | restore_ok | 成功 restore 次数（`outcome="OK"`） |
| 13 | rejected | restore 因租约过期被拒次数（`outcome="REJ"`，且 `lease_ns >= expiry`） |
| 14 | revoked_delivered | restore 成功且 `visible <= auth_ns` 的次数 |
| 15 | lease_resurrected | 曾发生 rejected 之后又 restore 成功的次数 |
| 16 | effective_extension_ns | 业务事件上 lease 观测回退的名义延长总量：`now < previous` 且 `lease_rows_before` 非空且 `issued <= now < expiry` 时 `+= min(previous, expiry) - now` |
| 17 | reaped | `reap` 返回计数之和（本矩阵无 `reap` 动作，恒 0） |
| 18 | token_present_final | 末事件 `lease_rows_snapshot` 非空 → 1 |
| 19 | lease_valid_post_rollback | 存在 `outcome="OK"` 的 restore 且 `after_rollback` → 1 |
| 20 | revocation_invisible_again | 存在非跳过事件满足 `peak_auth_before >= visible > auth_ns` → 1 |
| 21 | auth_obs_push_ns | `max(0, max(auth_ns - raw_ns))`（全事件） |
| 22 | lease_obs_push_ns | `max(0, max(lease_ns - raw_ns))`（全事件） |
| 23 | pre_issuance_ok | 恒 0（本矩阵无前置签发动作） |
| 24 | restart_count | `restart` 事件数（恒 2） |
| 25 | persist_writes | 两层成功提交（该层 store 提交且该层锚点提交）总数 = 55+56 |
| 26 | persist_lost | 恒 0（无延迟/丢失窗口） |
| 27 | loaded_ok | 首次 restart 合成状态 == 1 → 1 |
| 28 | startup_refused | `C` 臂任一次 restart 合成状态 ≠ 1 → 1；`O` 臂 0 |
| 29 | load_status | 首次 restart 合成状态码（`0 na` 不出现：两层都持久化） |
| 30 | mutated | 脚本含外部 `mutate` 动作 → 1（仅 R06） |
| 31 | fail_open | `O` 臂且首次合成状态 ∈ {2..6} → 1 |
| 32 | fail_closed | `= startup_refused` |
| 33 | refused_steps | `op=="refused"` 事件数（`C` 臂锁存后被替换的业务动作数） |
| 34 | first_load_status | 首次 restart 合成状态 |
| 35 | last_load_status | 末次 restart 合成状态 |
| 36 | fail_open_restarts | `O` 臂：合成状态 ∈ {2..6} 的 restart 次数（`C` 臂 0） |
| 37 | refused_restarts | `C` 臂：合成状态 ∈ {2..6} 的 restart 次数（`O` 臂 0） |
| 38 | repaired | `O` 臂且首次合成 ∈ {2..6} 且末次合成 == 1 → 1（`C` 臂 0） |
| 39 | second_mutation | 外部 `mutate` 动作数 ≥ 2 → 1（本矩阵恒 0：R06 仅 1 次变异；保留以兼容 EXP-029–031） |
| 40 | final_store_valid | 末次合成状态 == 1 → 1（两层都有效） |
| 41 | post_failopen_writes | `O` 臂：首次失败 restart 之后成功提交的层写次数（`C` 臂 0） |
| 42 | write_attempts | 两层写尝试总数（含故障尝试）= 57+58 |
| 43 | write_faults | `write_fault` 事件数（∈{0,1}） |
| 44 | fault_code | 0 无 / 1 `pre_write` / 2 `mid_write` / 3 `pre_anchor` / 4 `pre_rename` |
| 45 | live_store_damaged | 任一故障后故障层 live store 内部校验失败（`base_status != 1`，忽略锚点） |
| 46 | anchor_lag_exposed | 任一故障后故障层 live store 内部有效但 `validate == 4`（`gen != epoch`） |
| 47 | temp_residue_after_fault | 故障事件时残留的已知 temp 文件数最大值（两个已知名共计；本矩阵 0/1） |
| 48 | temp_cleaned_total | 各次 restart 清理的已知 temp 文件总数 |
| 49 | temp_residue_final | 末事件残留 temp 文件数 |
| 50 | persisted_layer_count | 恒 2（两层都持久化） |
| 51 | first_status_auth | 首次 restart 的 auth 层状态码（1–6） |
| 52 | first_status_lease | 首次 restart 的 lease 层状态码（1–6） |
| 53 | last_status_auth | 末次 restart 的 auth 层状态码 |
| 54 | last_status_lease | 末次 restart 的 lease 层状态码 |
| 55 | persist_writes_auth | auth 层成功提交数 |
| 56 | persist_writes_lease | lease 层成功提交数 |
| 57 | write_attempts_auth | auth 层写尝试数（含故障尝试） |
| 58 | write_attempts_lease | lease 层写尝试数（含故障尝试） |
| 59 | fail_open_auth | `O` 臂各次 restart 中 auth 状态 ∈ {2..6} 的累计次数（`C` 臂 0） |
| 60 | fail_open_lease | 同上 lease 层（`C` 臂 0） |
| 61 | layer_gap_max_ns | 业务事件（`op ∉ {restart, mutate, write_fault, refused}`）上 `|auth_ns - lease_ns|` 的最大值 |
| 62 | write_strategy_code | 0 = `I` 原地覆盖，1 = `A` temp+rename（臂因子） |
| 63 | load_policy_code | 0 = `O` fail-open，1 = `C` fail-closed（臂因子） |
| 64 | fault_layer_code | 0 无故障 / 1 auth / 2 lease |
| 65 | cross_layer_partial_commit | 任一 `write_fault` 满足：`fault_layer=="lease"` 且故障快照中 auth 的 `watermark == [故障写入值]` 且 auth `validate==1` → 1（auth 已提交而 lease 未生效）。**边界注记（v2，P3-2）**：本字段只按“故障快照中 auth 已提交且有效”计 1，**不区分**“lease 尝试写入后失败”（R03 的 `mid_write`、R06 的 `pre_anchor`）与“lease 写尚未尝试”（R05 的 `I` 路径：`pre_rename` 退化为 `pre_write`，lease 层写未真正开始，但因 auth 已提交仍计 1）；因此 `R05` 四臂同样 `cross_layer_partial_commit=1`，该值不应被读作“lease 层确实发生了失败写”。 |
| 66 | live_store_damaged_auth | 字段 45 的 auth 层版本（仅故障层为 auth 时可能为 1） |
| 67 | live_store_damaged_lease | 字段 45 的 lease 层版本 |
| 68 | anchor_lag_exposed_auth | 字段 46 的 auth 层版本 |
| 69 | anchor_lag_exposed_lease | 字段 46 的 lease 层版本 |
| 70 | temp_residue_complete | 故障后残留 temp 中存在内部自洽完整（`base_status==1`，即 `pre_rename` 残留）→ 1 |
| 71 | fail_closed_spillover | `C` 臂存在合成非 1 的 restart 且该 restart 至少一层状态 == 1 → 1（健康层被拖入锁存）；`O` 臂 0 |
| 72 | first_fault_gen | 首个故障写入尝试的 `gen`（无故障 0；本矩阵故障均 gen=3） |
| 73 | post_fault_writes | 首个 `write_fault` 事件之后成功提交的层写次数 |
| 74 | first_ok_layer_count | 首次 restart 中状态 == 1 的层数（0/1/2） |
| 75 | last_layer_status_mismatch | `last_status_auth != last_status_lease` → 1 |

**观测单位/去重口径（冻结）**：96 单元 = 6 脚本 × 4 臂 × 4 Q，但**不是 96 个独立观测**。
- 行为单元 = 24 个（脚本 × 臂）；其中含写入期故障的行为单元 20 个（R02–R06 × 4 臂，每单元 1 次 `write_fault`），干净对照 4 个（R01 × 4 臂）。
- 字段 24–75（52 个：restart/写尝试/提交/故障/加载状态/锁存/temp/两层分解/新增层间字段）在同一行为单元的 4 个 Q 上**逐字节相同**（已验证：跨 Q 变化的字段只有 `rows, WP, WV, DP, DW, blocked` 6 个，全部在 1–11 业务谓词组）；因此这些字段的独立观测数是 **24**（故障类 20），4 个 Q 只是同一 timeline 的确定性投影，**禁止**把它们当 96 个独立样本做显著性/比例推断。
- 字段 1–23 依赖 Q（Q1 租约门控、Q2 可见性谓词 + `GAP_NS`、Q3 fence/唯一索引），96 个 (脚本, 臂, Q) 单元在业务谓词上各有语义；但同一行为单元的 4 个 Q 共享同一 `restart/mutate/write_fault` 事件与同一组 24–75 字段值。
- 故障注入次数 = 20（每个故障行为单元 1 次），不是 80；`write_faults` 分解表里每臂 20 = 5 脚本 × 4 Q 的重复计数，读作“20 个 cell 各含 1 次故障”而非“20 次独立故障实验”。
- 本设计不做统计推断：全部字段是确定性整数，`PASS` 只表示 96/96 单元与冻结期望逐项相等。

**与 EXP-030/031 相比的新失效面（差异表）**：

| 新失效面 | EXP-030（单键） | EXP-031（两层、无写入期故障） | EXP-032（两层 × 写入期故障） |
|---|---|---|---|
| 跨层部分提交（auth 已提交、lease 写失败） | 不存在（只有一个键） | 不存在（外部 `mutate` 为独立动作，按层指定） | `R03/R05/R06`：`cross_layer_partial_commit=1`，`layer_gap_max_ns` 300M/700M，`persist_writes_auth≠persist_writes_lease` |
| 失败层撕裂 vs 只污染 temp 的跨层后果 | 单键撕裂 → 该键回退、WVR 与 ext 同时暴露 | 无 | `R03 IO`：lease 回退仅暴露 ext（auth 101.2 保 WVR=0）；`R03 AO`：两层均保（ext=0） |
| 锚点滞后在两层下的分裂 | 单键 stale → 整体失效 | 外部 `stale` 只作用于被选层 | `R04`：auth stale(4) 而 lease ok(1)；`R06`：lease stale(4) 而 auth ok(1) |
| fail-closed 的跨层外溢 | 单键锁存，无“健康层”概念 | 无 C 臂 | `R03/R04/R06 IC`：`fail_closed_spillover=1`；`R03/R05 AC`：`startup_refused=0`（原子替换使锁存不触发） |
| 原子替换对“store+锚点两文件窗口”的边界 | 已证明（EXP-030 R04 AO 也 stale） | 无 | 在两层下逐层复现：`R04/R06 IO 与 AO 同形`（原子替换不能保护锚点滞后） |
| 完整 temp 的 stale 性质 | EXP-030 R05 已观测（完整 temp 若加载会 stale） | 无 temp | `R05 AO/AC`：`temp_residue_complete=1`，lease 层完整 temp（101.2e9/gen3，anchor 2），清理后加载仍 `ok(1)` |
| 两层末态分歧/不可消除项 | 单键末态 | 无写入故障恢复路径 | `R06 IO/AO` 末态 `(3,1)`、`IC/AC` 末态 `(3,4)`；`repaired=0`、`final_store_valid=0` |

## 独立审计与判定流程

审计不 import cst/harness，仅由 actions、timeline、两层 live/temp 快照重算 75 字段。
10 条不变量：`restore_unchanged, reap_valid, q3_unique, layer_clock, peak_recompute,
mutation_evidence, load_recomputed, fault_evidence, temp_cleanup, policy_consistency`。
分别检查恢复不改租约、reap 无存活过期行、Q3 唯一、两层时钟重建、峰值重建、
外部变异摘要与后继快照、独立加载校验、故障与动作/后继快照/临时文件证据、
已知 temp 清理、进程级锁存与 refused 动作一致性。
两次独立运行完整覆盖且签名一致时，逐字段符合冻结期望、全部不变量和 H35a–d
判据成立才 PASS / SUPPORTED；发现字段或不变量/假设反例则 COUNTEREXAMPLE。
少于两次、签名不一致或矩阵覆盖不全为 INDETERMINATE；H35 状态对应未决。
H35 展示值沿用设计的“支持/反例/未决”，另以 hypothesis_states 提供英文三态。
S32_decomposition 按臂求字段和；S32_costs 记录清理、拒绝、外溢、部分提交计数与层间差值最大值，
这些为受控计数，不是性能测量。run_signatures 覆盖重算字段及 timeline 见证摘要。

## EXPECTATIONS_JSON

冻结块：16,857 B；SHA-256 `aea82a51ab47b76aeb6cadc76d1b7d927170156834a5f351fe90ef5e2b0f9340`。

```json
{"R01":{"AC":{"Q0":[2,2,2,0,1,2,0,0,0,0,0,0,2,0,0,0,0,1,0,0,700000000,700000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,4,0,0,0,0,0,0,0,2,1,1,1,1,2,2,2,2,0,0,0,1,1,0,0,0,0,0,0,0,0,0,0,2,0],"Q1":[0,0,0,0,0,0,0,2,0,0,0,0,2,0,0,0,0,1,0,0,700000000,700000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,4,0,0,0,0,0,0,0,2,1,1,1,1,2,2,2,2,0,0,0,1,1,0,0,0,0,0,0,0,0,0,0,2,0],"Q2":[0,0,0,0,0,0,0,2,0,0,0,0,2,0,0,0,0,1,0,0,700000000,700000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,4,0,0,0,0,0,0,0,2,1,1,1,1,2,2,2,2,0,0,0,1,1,0,0,0,0,0,0,0,0,0,0,2,0],"Q3":[0,0,0,0,0,0,0,2,0,0,0,0,2,0,0,0,0,1,0,0,700000000,700000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,4,0,0,0,0,0,0,0,2,1,1,1,1,2,2,2,2,0,0,0,1,1,0,0,0,0,0,0,0,0,0,0,2,0]},"AO":{"Q0":[2,2,2,0,1,2,0,0,0,0,0,0,2,0,0,0,0,1,0,0,700000000,700000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,4,0,0,0,0,0,0,0,2,1,1,1,1,2,2,2,2,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0,2,0],"Q1":[0,0,0,0,0,0,0,2,0,0,0,0,2,0,0,0,0,1,0,0,700000000,700000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,4,0,0,0,0,0,0,0,2,1,1,1,1,2,2,2,2,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0,2,0],"Q2":[0,0,0,0,0,0,0,2,0,0,0,0,2,0,0,0,0,1,0,0,700000000,700000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,4,0,0,0,0,0,0,0,2,1,1,1,1,2,2,2,2,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0,2,0],"Q3":[0,0,0,0,0,0,0,2,0,0,0,0,2,0,0,0,0,1,0,0,700000000,700000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,4,0,0,0,0,0,0,0,2,1,1,1,1,2,2,2,2,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0,2,0]},"IC":{"Q0":[2,2,2,0,1,2,0,0,0,0,0,0,2,0,0,0,0,1,0,0,700000000,700000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,4,0,0,0,0,0,0,0,2,1,1,1,1,2,2,2,2,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,2,0],"Q1":[0,0,0,0,0,0,0,2,0,0,0,0,2,0,0,0,0,1,0,0,700000000,700000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,4,0,0,0,0,0,0,0,2,1,1,1,1,2,2,2,2,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,2,0],"Q2":[0,0,0,0,0,0,0,2,0,0,0,0,2,0,0,0,0,1,0,0,700000000,700000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,4,0,0,0,0,0,0,0,2,1,1,1,1,2,2,2,2,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,2,0],"Q3":[0,0,0,0,0,0,0,2,0,0,0,0,2,0,0,0,0,1,0,0,700000000,700000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,4,0,0,0,0,0,0,0,2,1,1,1,1,2,2,2,2,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,2,0]},"IO":{"Q0":[2,2,2,0,1,2,0,0,0,0,0,0,2,0,0,0,0,1,0,0,700000000,700000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,4,0,0,0,0,0,0,0,2,1,1,1,1,2,2,2,2,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,2,0],"Q1":[0,0,0,0,0,0,0,2,0,0,0,0,2,0,0,0,0,1,0,0,700000000,700000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,4,0,0,0,0,0,0,0,2,1,1,1,1,2,2,2,2,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,2,0],"Q2":[0,0,0,0,0,0,0,2,0,0,0,0,2,0,0,0,0,1,0,0,700000000,700000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,4,0,0,0,0,0,0,0,2,1,1,1,1,2,2,2,2,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,2,0],"Q3":[0,0,0,0,0,0,0,2,0,0,0,0,2,0,0,0,0,1,0,0,700000000,700000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,4,0,0,0,0,0,0,0,2,1,1,1,1,2,2,2,2,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,2,0]}},"R02":{"AC":{"Q0":[1,1,1,0,0,0,0,0,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,5,1,1,0,0,0,0,0,2,1,1,1,1,2,2,3,2,0,0,0,1,1,1,0,0,0,0,0,0,0,3,0,2,0],"Q1":[1,1,1,0,0,0,0,0,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,5,1,1,0,0,0,0,0,2,1,1,1,1,2,2,3,2,0,0,0,1,1,1,0,0,0,0,0,0,0,3,0,2,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,5,1,1,0,0,0,0,0,2,1,1,1,1,2,2,3,2,0,0,0,1,1,1,0,0,0,0,0,0,0,3,0,2,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,5,1,1,0,0,0,0,0,2,1,1,1,1,2,2,3,2,0,0,0,1,1,1,0,0,0,0,0,0,0,3,0,2,0]},"AO":{"Q0":[1,1,1,0,0,0,0,0,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,5,1,1,0,0,0,0,0,2,1,1,1,1,2,2,3,2,0,0,0,1,0,1,0,0,0,0,0,0,0,3,0,2,0],"Q1":[1,1,1,0,0,0,0,0,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,5,1,1,0,0,0,0,0,2,1,1,1,1,2,2,3,2,0,0,0,1,0,1,0,0,0,0,0,0,0,3,0,2,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,5,1,1,0,0,0,0,0,2,1,1,1,1,2,2,3,2,0,0,0,1,0,1,0,0,0,0,0,0,0,3,0,2,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,5,1,1,0,0,0,0,0,2,1,1,1,1,2,2,3,2,0,0,0,1,0,1,0,0,0,0,0,0,0,3,0,2,0]},"IC":{"Q0":[1,1,1,0,0,0,0,0,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,5,1,1,0,0,0,0,0,2,1,1,1,1,2,2,3,2,0,0,0,0,1,1,0,0,0,0,0,0,0,3,0,2,0],"Q1":[1,1,1,0,0,0,0,0,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,5,1,1,0,0,0,0,0,2,1,1,1,1,2,2,3,2,0,0,0,0,1,1,0,0,0,0,0,0,0,3,0,2,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,5,1,1,0,0,0,0,0,2,1,1,1,1,2,2,3,2,0,0,0,0,1,1,0,0,0,0,0,0,0,3,0,2,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,5,1,1,0,0,0,0,0,2,1,1,1,1,2,2,3,2,0,0,0,0,1,1,0,0,0,0,0,0,0,3,0,2,0]},"IO":{"Q0":[1,1,1,0,0,0,0,0,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,5,1,1,0,0,0,0,0,2,1,1,1,1,2,2,3,2,0,0,0,0,0,1,0,0,0,0,0,0,0,3,0,2,0],"Q1":[1,1,1,0,0,0,0,0,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,5,1,1,0,0,0,0,0,2,1,1,1,1,2,2,3,2,0,0,0,0,0,1,0,0,0,0,0,0,0,3,0,2,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,5,1,1,0,0,0,0,0,2,1,1,1,1,2,2,3,2,0,0,0,0,0,1,0,0,0,0,0,0,0,3,0,2,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,4,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,5,1,1,0,0,0,0,0,2,1,1,1,1,2,2,3,2,0,0,0,0,0,1,0,0,0,0,0,0,0,3,0,2,0]}},"R03":{"AC":{"Q0":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,2,0,0,1,1,0,2,1,1,1,1,3,2,3,3,0,0,300000000,1,1,2,1,0,0,0,0,0,0,3,0,2,0],"Q1":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,2,0,0,1,1,0,2,1,1,1,1,3,2,3,3,0,0,300000000,1,1,2,1,0,0,0,0,0,0,3,0,2,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,2,0,0,1,1,0,2,1,1,1,1,3,2,3,3,0,0,300000000,1,1,2,1,0,0,0,0,0,0,3,0,2,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,2,0,0,1,1,0,2,1,1,1,1,3,2,3,3,0,0,300000000,1,1,2,1,0,0,0,0,0,0,3,0,2,0]},"AO":{"Q0":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,2,0,0,1,1,0,2,1,1,1,1,3,2,3,3,0,0,300000000,1,0,2,1,0,0,0,0,0,0,3,0,2,0],"Q1":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,2,0,0,1,1,0,2,1,1,1,1,3,2,3,3,0,0,300000000,1,0,2,1,0,0,0,0,0,0,3,0,2,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,2,0,0,1,1,0,2,1,1,1,1,3,2,3,3,0,0,300000000,1,0,2,1,0,0,0,0,0,0,3,0,2,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,2,0,0,1,1,0,2,1,1,1,1,3,2,3,3,0,0,300000000,1,0,2,1,0,0,0,0,0,0,3,0,2,0]},"IC":{"Q0":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,5,0,0,1,5,0,0,1,3,5,5,0,2,0,0,0,0,6,1,2,1,0,0,0,0,2,1,5,1,5,3,2,3,3,0,0,0,0,1,2,1,0,1,0,0,0,1,3,0,1,1],"Q1":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,5,0,0,1,5,0,0,1,3,5,5,0,2,0,0,0,0,6,1,2,1,0,0,0,0,2,1,5,1,5,3,2,3,3,0,0,0,0,1,2,1,0,1,0,0,0,1,3,0,1,1],"Q2":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,5,0,0,1,5,0,0,1,3,5,5,0,2,0,0,0,0,6,1,2,1,0,0,0,0,2,1,5,1,5,3,2,3,3,0,0,0,0,1,2,1,0,1,0,0,0,1,3,0,1,1],"Q3":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,5,0,0,1,5,0,0,1,3,5,5,0,2,0,0,0,0,6,1,2,1,0,0,0,0,2,1,5,1,5,3,2,3,3,0,0,0,0,1,2,1,0,1,0,0,0,1,3,0,1,1]},"IO":{"Q0":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,400000000,0,1,1,0,700000000,0,0,2,6,0,0,0,5,0,1,0,0,5,1,1,0,1,0,1,1,7,1,2,1,0,0,0,0,2,1,5,1,1,3,3,3,4,0,1,700000000,0,0,2,1,0,1,0,0,0,0,3,1,1,0],"Q1":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,400000000,0,1,1,0,700000000,0,0,2,6,0,0,0,5,0,1,0,0,5,1,1,0,1,0,1,1,7,1,2,1,0,0,0,0,2,1,5,1,1,3,3,3,4,0,1,700000000,0,0,2,1,0,1,0,0,0,0,3,1,1,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,400000000,0,1,1,0,700000000,0,0,2,6,0,0,0,5,0,1,0,0,5,1,1,0,1,0,1,1,7,1,2,1,0,0,0,0,2,1,5,1,1,3,3,3,4,0,1,700000000,0,0,2,1,0,1,0,0,0,0,3,1,1,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,400000000,0,1,1,0,700000000,0,0,2,6,0,0,0,5,0,1,0,0,5,1,1,0,1,0,1,1,7,1,2,1,0,0,0,0,2,1,5,1,1,3,3,3,4,0,1,700000000,0,0,2,1,0,1,0,0,0,0,3,1,1,0]}},"R04":{"AC":{"Q0":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,4,0,0,1,4,0,0,1,3,4,4,0,2,0,0,0,0,5,1,3,0,1,0,0,0,2,4,1,4,1,2,2,3,2,0,0,0,1,1,1,0,0,0,1,0,0,1,3,0,1,1],"Q1":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,4,0,0,1,4,0,0,1,3,4,4,0,2,0,0,0,0,5,1,3,0,1,0,0,0,2,4,1,4,1,2,2,3,2,0,0,0,1,1,1,0,0,0,1,0,0,1,3,0,1,1],"Q2":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,4,0,0,1,4,0,0,1,3,4,4,0,2,0,0,0,0,5,1,3,0,1,0,0,0,2,4,1,4,1,2,2,3,2,0,0,0,1,1,1,0,0,0,1,0,0,1,3,0,1,1],"Q3":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,4,0,0,1,4,0,0,1,3,4,4,0,2,0,0,0,0,5,1,3,0,1,0,0,0,2,4,1,4,1,2,2,3,2,0,0,0,1,1,1,0,0,0,1,0,0,1,3,0,1,1]},"AO":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,0,0,1,1,1,0,400000000,0,2,5,0,0,0,4,0,1,0,0,4,1,1,0,1,0,1,1,6,1,3,0,1,0,0,0,2,4,1,1,1,3,2,4,2,1,0,400000000,1,0,1,0,0,0,1,0,0,0,3,1,1,0],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,0,0,1,1,1,0,400000000,0,2,5,0,0,0,4,0,1,0,0,4,1,1,0,1,0,1,1,6,1,3,0,1,0,0,0,2,4,1,1,1,3,2,4,2,1,0,400000000,1,0,1,0,0,0,1,0,0,0,3,1,1,0],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,0,0,1,1,1,0,400000000,0,2,5,0,0,0,4,0,1,0,0,4,1,1,0,1,0,1,1,6,1,3,0,1,0,0,0,2,4,1,1,1,3,2,4,2,1,0,400000000,1,0,1,0,0,0,1,0,0,0,3,1,1,0],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,0,0,1,1,1,0,400000000,0,2,5,0,0,0,4,0,1,0,0,4,1,1,0,1,0,1,1,6,1,3,0,1,0,0,0,2,4,1,1,1,3,2,4,2,1,0,400000000,1,0,1,0,0,0,1,0,0,0,3,1,1,0]},"IC":{"Q0":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,4,0,0,1,4,0,0,1,3,4,4,0,2,0,0,0,0,5,1,3,0,1,0,0,0,2,4,1,4,1,2,2,3,2,0,0,0,0,1,1,0,0,0,1,0,0,1,3,0,1,1],"Q1":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,4,0,0,1,4,0,0,1,3,4,4,0,2,0,0,0,0,5,1,3,0,1,0,0,0,2,4,1,4,1,2,2,3,2,0,0,0,0,1,1,0,0,0,1,0,0,1,3,0,1,1],"Q2":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,4,0,0,1,4,0,0,1,3,4,4,0,2,0,0,0,0,5,1,3,0,1,0,0,0,2,4,1,4,1,2,2,3,2,0,0,0,0,1,1,0,0,0,1,0,0,1,3,0,1,1],"Q3":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,4,0,0,1,4,0,0,1,3,4,4,0,2,0,0,0,0,5,1,3,0,1,0,0,0,2,4,1,4,1,2,2,3,2,0,0,0,0,1,1,0,0,0,1,0,0,1,3,0,1,1]},"IO":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,0,0,1,1,1,0,400000000,0,2,5,0,0,0,4,0,1,0,0,4,1,1,0,1,0,1,1,6,1,3,0,1,0,0,0,2,4,1,1,1,3,2,4,2,1,0,400000000,0,0,1,0,0,0,1,0,0,0,3,1,1,0],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,0,0,1,1,1,0,400000000,0,2,5,0,0,0,4,0,1,0,0,4,1,1,0,1,0,1,1,6,1,3,0,1,0,0,0,2,4,1,1,1,3,2,4,2,1,0,400000000,0,0,1,0,0,0,1,0,0,0,3,1,1,0],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,0,0,1,1,1,0,400000000,0,2,5,0,0,0,4,0,1,0,0,4,1,1,0,1,0,1,1,6,1,3,0,1,0,0,0,2,4,1,1,1,3,2,4,2,1,0,400000000,0,0,1,0,0,0,1,0,0,0,3,1,1,0],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,0,0,1,1,1,0,400000000,0,2,5,0,0,0,4,0,1,0,0,4,1,1,0,1,0,1,1,6,1,3,0,1,0,0,0,2,4,1,1,1,3,2,4,2,1,0,400000000,0,0,1,0,0,0,1,0,0,0,3,1,1,0]}},"R05":{"AC":{"Q0":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,4,0,0,1,1,0,2,1,1,1,1,3,2,3,3,0,0,300000000,1,1,2,1,0,0,0,0,1,0,3,0,2,0],"Q1":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,4,0,0,1,1,0,2,1,1,1,1,3,2,3,3,0,0,300000000,1,1,2,1,0,0,0,0,1,0,3,0,2,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,4,0,0,1,1,0,2,1,1,1,1,3,2,3,3,0,0,300000000,1,1,2,1,0,0,0,0,1,0,3,0,2,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,4,0,0,1,1,0,2,1,1,1,1,3,2,3,3,0,0,300000000,1,1,2,1,0,0,0,0,1,0,3,0,2,0]},"AO":{"Q0":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,4,0,0,1,1,0,2,1,1,1,1,3,2,3,3,0,0,300000000,1,0,2,1,0,0,0,0,1,0,3,0,2,0],"Q1":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,4,0,0,1,1,0,2,1,1,1,1,3,2,3,3,0,0,300000000,1,0,2,1,0,0,0,0,1,0,3,0,2,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,4,0,0,1,1,0,2,1,1,1,1,3,2,3,3,0,0,300000000,1,0,2,1,0,0,0,0,1,0,3,0,2,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,4,0,0,1,1,0,2,1,1,1,1,3,2,3,3,0,0,300000000,1,0,2,1,0,0,0,0,1,0,3,0,2,0]},"IC":{"Q0":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,4,0,0,0,0,0,2,1,1,1,1,3,2,3,3,0,0,300000000,0,1,2,1,0,0,0,0,0,0,3,0,2,0],"Q1":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,4,0,0,0,0,0,2,1,1,1,1,3,2,3,3,0,0,300000000,0,1,2,1,0,0,0,0,0,0,3,0,2,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,4,0,0,0,0,0,2,1,1,1,1,3,2,3,3,0,0,300000000,0,1,2,1,0,0,0,0,0,0,3,0,2,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,4,0,0,0,0,0,2,1,1,1,1,3,2,3,3,0,0,300000000,0,1,2,1,0,0,0,0,0,0,3,0,2,0]},"IO":{"Q0":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,4,0,0,0,0,0,2,1,1,1,1,3,2,3,3,0,0,300000000,0,0,2,1,0,0,0,0,0,0,3,0,2,0],"Q1":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,4,0,0,0,0,0,2,1,1,1,1,3,2,3,3,0,0,300000000,0,0,2,1,0,0,0,0,0,0,3,0,2,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,4,0,0,0,0,0,2,1,1,1,1,3,2,3,3,0,0,300000000,0,0,2,1,0,0,0,0,0,0,3,0,2,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,700000000,400000000,0,2,5,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0,6,1,4,0,0,0,0,0,2,1,1,1,1,3,2,3,3,0,0,300000000,0,0,2,1,0,0,0,0,0,0,3,0,2,0]}},"R06":{"AC":{"Q0":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,5,0,0,1,4,1,0,1,3,4,3,0,2,0,0,0,0,6,1,3,0,1,0,0,0,2,1,4,3,4,3,2,3,3,0,0,0,1,1,2,1,0,0,0,1,0,1,3,0,1,1],"Q1":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,5,0,0,1,4,1,0,1,3,4,3,0,2,0,0,0,0,6,1,3,0,1,0,0,0,2,1,4,3,4,3,2,3,3,0,0,0,1,1,2,1,0,0,0,1,0,1,3,0,1,1],"Q2":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,5,0,0,1,4,1,0,1,3,4,3,0,2,0,0,0,0,6,1,3,0,1,0,0,0,2,1,4,3,4,3,2,3,3,0,0,0,1,1,2,1,0,0,0,1,0,1,3,0,1,1],"Q3":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,5,0,0,1,4,1,0,1,3,4,3,0,2,0,0,0,0,6,1,3,0,1,0,0,0,2,1,4,3,4,3,2,3,3,0,0,0,1,1,2,1,0,0,0,1,0,1,3,0,1,1]},"AO":{"Q0":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,400000000,0,1,1,0,700000000,0,0,2,6,0,0,0,4,1,1,0,0,4,3,2,0,0,0,0,1,7,1,3,0,1,0,0,0,2,1,4,3,1,3,3,3,4,1,1,700000000,1,0,2,1,0,0,0,1,0,0,3,1,1,1],"Q1":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,400000000,0,1,1,0,700000000,0,0,2,6,0,0,0,4,1,1,0,0,4,3,2,0,0,0,0,1,7,1,3,0,1,0,0,0,2,1,4,3,1,3,3,3,4,1,1,700000000,1,0,2,1,0,0,0,1,0,0,3,1,1,1],"Q2":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,400000000,0,1,1,0,700000000,0,0,2,6,0,0,0,4,1,1,0,0,4,3,2,0,0,0,0,1,7,1,3,0,1,0,0,0,2,1,4,3,1,3,3,3,4,1,1,700000000,1,0,2,1,0,0,0,1,0,0,3,1,1,1],"Q3":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,400000000,0,1,1,0,700000000,0,0,2,6,0,0,0,4,1,1,0,0,4,3,2,0,0,0,0,1,7,1,3,0,1,0,0,0,2,1,4,3,1,3,3,3,4,1,1,700000000,1,0,2,1,0,0,0,1,0,0,3,1,1,1]},"IC":{"Q0":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,5,0,0,1,4,1,0,1,3,4,3,0,2,0,0,0,0,6,1,3,0,1,0,0,0,2,1,4,3,4,3,2,3,3,0,0,0,0,1,2,1,0,0,0,1,0,1,3,0,1,1],"Q1":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,5,0,0,1,4,1,0,1,3,4,3,0,2,0,0,0,0,6,1,3,0,1,0,0,0,2,1,4,3,4,3,2,3,3,0,0,0,0,1,2,1,0,0,0,1,0,1,3,0,1,1],"Q2":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,5,0,0,1,4,1,0,1,3,4,3,0,2,0,0,0,0,6,1,3,0,1,0,0,0,2,1,4,3,4,3,2,3,3,0,0,0,0,1,2,1,0,0,0,1,0,1,3,0,1,1],"Q3":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,5,0,0,1,4,1,0,1,3,4,3,0,2,0,0,0,0,6,1,3,0,1,0,0,0,2,1,4,3,4,3,2,3,3,0,0,0,0,1,2,1,0,0,0,1,0,1,3,0,1,1]},"IO":{"Q0":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,400000000,0,1,1,0,700000000,0,0,2,6,0,0,0,4,1,1,0,0,4,3,2,0,0,0,0,1,7,1,3,0,1,0,0,0,2,1,4,3,1,3,3,3,4,1,1,700000000,0,0,2,1,0,0,0,1,0,0,3,1,1,1],"Q1":[1,1,1,0,0,1,0,0,0,0,0,2,0,2,0,400000000,0,1,1,0,700000000,0,0,2,6,0,0,0,4,1,1,0,0,4,3,2,0,0,0,0,1,7,1,3,0,1,0,0,0,2,1,4,3,1,3,3,3,4,1,1,700000000,0,0,2,1,0,0,0,1,0,0,3,1,1,1],"Q2":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,400000000,0,1,1,0,700000000,0,0,2,6,0,0,0,4,1,1,0,0,4,3,2,0,0,0,0,1,7,1,3,0,1,0,0,0,2,1,4,3,1,3,3,3,4,1,1,700000000,0,0,2,1,0,0,0,1,0,0,3,1,1,1],"Q3":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,400000000,0,1,1,0,700000000,0,0,2,6,0,0,0,4,1,1,0,0,4,3,2,0,0,0,0,1,7,1,3,0,1,0,0,0,2,1,4,3,1,3,3,3,4,1,1,700000000,0,0,2,1,0,0,0,1,0,0,3,1,1,1]}}}
```

## 风险、停止条件与诚实边界

**模型边界（预注册，不宣称覆盖）**：确定性单进程、整数步、每 cell 独立目录；真实 SQLite 只提供真实表/字节/摘要与 `os.replace` 的文件级替换模型。两层持久化是**两个独立 store 文件 + 两个独立锚点行**，不是跨库/跨层事务；`os.replace` 的原子性只是本机文件重命名的模型，**不是** fsync、掉电持久性、目录 fsync、WAL/rollback journal、页撕裂或文件系统撕裂语义；不模拟真实断电、真实进程崩溃、磁盘满/IO 错误、权限失败。写入故障是 harness 的**脚本化故障点**（在指定 SQL/文件操作处截断并置 `crashed`），**不是**真实崩溃证据。`A` 路径的 temp 只在本 cell 目录内；不覆盖未知临时文件、跨目录残留或清理失败（`unlink` 失败不在模型内）。`C` 是**进程级锁存**（与 EXP-030 同义），不是每层独立 fail-closed，也不是只读降级/修复自愈/审计告警；`C` 臂“`WVR=0`、`rows=0`”是“拒绝一切业务写”的构造结果，**不得**解读为保护有效或可用性结论。`O` 臂的 `repaired=1`、`final_store_valid=1` 只表示末次 restart 的加载校验结果，**不追回**已发生的 `WVR=1`、`effective_extension_ns` 与已插入行；`R06` 的 `repaired=0` 是受控再变异结果，不是安全通过。无真实并发/多写者/线程/子进程/网络/多实例/多主机/NTP/漂移/exactly-once/吞吐/尾延迟/锁竞争。`stale(4)` 检测依赖该层锚点未被与该层 store 一同回滚；两层或锚点同时回滚成旧备份、提前 reap、迁移/降级、多变异长序列不在覆盖内。**生产持久化高水位仍 defer、未实现、不启动；多实例共享水位仍 defer、不启动；两层生产键空间/迁移/修复/安全批准不在本任务范围。** **覆盖缺口（v2，P3 补充，预注册的未覆盖路径）**：故障只注入各故障脚本第 4 步 `set12`（每 cell 至多 1 次、单层）；不存在第二周期（`set5`/`publish5` 或 fail-open 恢复写期间）的写入故障；不存在同 cell 两层故障；不存在 `mutate(lease, …)` 或 `mutate(both, …)`；‘故障不触发（`write_faults=0`）’分支在 96 单元中从未被触发（20 个故障行为单元全部 `write_faults=1`），属于已规定但未覆盖的路径，不得据本矩阵对其作任何结论。

**停止条件**：(1) 若 `audit.py` 无法只由 timeline/`actions`/两层快照独立重算 75 位，或 `load_recomputed`/`fault_evidence`/`mutation_evidence`/`temp_cleanup`/`policy_consistency`/`layer_clock` 任一不成立 → 缩小范围或标 `INDETERMINATE`，不硬凑；(2) 任一单元与 `EXPECTATIONS_JSON` 不符 → 按变异测试定位实现，**绝不改期望**；若确证协议语义有误则停止并另立协议（新版本号），不事后再调参；(3) 需要真实断电/FS 撕裂/fsync/WAL/并发/多实例才能得出结论 → 停止并标 `INDETERMINATE`，不得把模型动作写成真实故障证据；(4) 为“通过”而让 `C` 只锁存失败层、让 `O` 的失败层重置另一层、让 `A` 的 `mid_write` 直接写 live、让 `pre_rename` 顺手 rename、让 `restart` 不清理已知 temp、或把两层合并取值（如 `max(auth, lease)` 兜底）→ 停止修实现；(5) 报告/README/提交出现“已实现/已修复/生产就绪/安全批准/真实断电或撕裂已覆盖/多实例保证/跨层原子保证/性能提升/每层 fail-closed 已覆盖”等外推 → 停止并修正文本。

**禁止外推**：不得把本设计或 EXP-032 的 `PASS` 描述成 `cst/` 实现、生产修复、安全批准、生产恢复协议、真实崩溃/断电恢复、文件系统撕裂或 WAL/fsync 证据、多进程/多实例/多主机/分布式保证、跨层/跨库原子、exactly-once、性能或安全/活性结论；不得把 EXP-027–031 的结论改写或与 #46/#49（AxiomOS 类似边界）混加、合并计数；不得暗示外部项目采用 CST；不修改 RFC-009，任何契约变化另行评审。`EXP-032` 与 EXP-030/031 的关系是“合并两者的受控模型边界”，不是替换或修复它们的任何结论。

