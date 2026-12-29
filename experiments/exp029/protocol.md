CST_EXP029_DESIGN_OK

# EXP-029 多次重启与恢复/再变异边界 — 预注册设计（EXP-029-v1）

基线：`/Users/jason.chen/.dsh/bot/workspace/.agent-leader/worktrees/t-cx-cst-exp028-fix3-a1`（`research/exp028`，`36e4b16`；只读）。本设计**只读**：不改 `cst/`、不改 RFC-009、不改 EXP-021–028 归档；`watermark.db` 与 `wm_epoch` 仅作为 exp029 每个 cell 内的实验原型。它是 `docs/durable-high-water-feasibility.md` 中「恢复状态变异」在多轮重启方向的**最小可证伪预注册**，**不是**实现、**不是**修复、**不是**生产恢复协议、**不是**安全批准、**不是**真实断电/文件系统撕裂/多进程/多主机结论。

## 研究问题

EXP-027 只测单次持久化时机（同步/延迟/丢失）；EXP-028 在 5 类单次变异（missing/corrupt/stale/partial/unknown_version）+ 单次 `mutate → restart` 下给出 `D`（fail-open）与 `F`（fail-closed）的边界：`D` 忽略损坏状态以 `T0` 继续，`F` 拒绝启动并跳过动作。但两轮实验都没有回答以下**多次重启与再变异**问题：

1. 无变异时，连续两次 restart 是否保持 `D`/`F` 的数据与保护（对照）？
2. `D` 第一次 fail-open 后继续业务写入，能否写回一个**有效 store**、在第二次 restart 自愈为 `ok`？自愈的代价是什么，能否挽回已经发生的 WVR/租约复活？
3. `F` 第一次拒绝启动后，第二次 restart 是继续拒绝、还是重新评估/放行？拒绝计数、业务行与可用性代价如何累计？
4. `D` 自愈写回有效 store 后，**第二次变异**（re-mutation）是否再次破坏恢复？`F` 在第一轮拒绝后经历第二次变异，其第二次加载状态如何被冻结校验顺序决定？

本实验固定为确定性、单进程、整数步、每 cell 独立目录，使用真实 SQLite `watermark.db`（`watermark(name,value)` + `meta(k,v)` 四键 version/checksum/commit/gen）、`authority.db` 的 `wm_epoch(name,epoch)` 锚点，以及真实 `cst.backends.SQLiteArtifactManager` / `cst.federation.ArtifactRef`；无真实 sleep/RNG/线程/子进程/网络。

## 假设与判定

三态 `SUPPORTED` / `COUNTEREXAMPLE` / `INDETERMINATE`（决策层 `PASS` / `COUNTEREXAMPLE` / `INDETERMINATE`）。**禁止事后改期望**；语义不稳定处标 `INDETERMINATE`，不硬凑。决策 `PASS` 仅表示预注册期望在 96/96 单元复现，不表示假设自动成立或系统安全。

- **H31a（干净双次重启保持）**：R01（无变异、两次 restart）共 16 个单元：其中 `D`/`F` 的 8 个单元（2 臂×Q0–Q3）应 `first_load_status=last_load_status=1`、`loaded_ok=1`、`WVR=0`、`lease_resurrected=0`、`persist_writes=2`、`repaired=0`、`final_store_valid=1`、`restart_count=2`、`refused_steps=0`；`N`/`M` 的 8 个单元 `WVR=1`、`load_status=0`、`effective_extension_ns=400000000`、`persist_writes=0`、`final_store_valid=0`、`restart_count=2`。**判据**：R01 全部 16 单元逐字段等于 `EXPECTATIONS_JSON`。**反例**：R01 任一 `D`/`F` 出现 `WVR>0`/`loaded_ok=0`/第二次加载非 `ok`，或任一无变异单元与期望不符。
- **H31b（`D` fail-open 后写回自愈与代价）**：R02–R05 × `D` × Q0–Q3 = 16 个单元，第一次 restart 的 `first_load_status` 分别为 `2/3/4/5`；随后 `set 5` 触发一次持久写，第二次 restart 应 `last_load_status=1`、`repaired=1`、`final_store_valid=1`、`fail_open_restarts=1`、`post_failopen_writes=1`、`persist_writes=3`；但 `fail_open=1`、`loaded_ok=0`（初次加载失败）、`WVR=1`、`effective_extension_ns=400000000`，且 `rows=1`。**判据**：16/16 单元满足上述字段；原型总计 `D.repaired=16`、`D.post_failopen_writes=20`（含 R06）、`D.persist_writes=68`，每个自愈 cell 比干净路径多 1 次写（3 vs 2），且已发生的 WVR 与 effective extension 不可由自愈追回。**反例**：任一 R02–R05 `D` 第二次加载仍非 `ok`（`repaired=0`），或出现 `WVR=0`（写回被误当作从未失保护）。
- **H31c（`F` 拒绝的持久性）**：R02–R06 × `F` × Q0–Q3 = 20 个单元，第一次 `load_status` 为 `2/3/4/5/6`；`startup_refused=1`、`fail_closed=1`、`refused_restarts=2`、`refused_steps=3`、`WVR=0`、`lease_resurrected=0`、`repaired=0`、`final_store_valid=0`、`post_failopen_writes=0`、`persist_writes=2`、`loaded_ok=0`。第二次 `last_load_status`：R02–R05 与首次相同（`2/3/4/5`），R06 仍为 `6`（见 H31d 的顺序说明）。R01 × `F` × 4 = 4 个单元不得拒绝：`startup_refused=0`、`refused_restarts=0`、`first/last_load_status=1`。**判据**：20 个变异 `F` 单元逐字段匹配；总计 `F.refused_restarts=40`、`F.refused_steps=60`、`F.rows=3`、`F.persist_writes=48`。**反例**：任一变异 `F` 在第二次 restart 放行（`refused_restarts<2`）或出现 `WVR>0`/`lease_resurrected>0`/拒绝后新增业务行。
- **H31d（再变异/边界）**：R06 × `D`/`F` × Q0–Q3 = 8 个单元。`R06` 先 `unknown_version`，第一次 restart，再在 `D` 已写回有效 store 后注入第二次 `corrupt`。`D` 应 `first_load_status=6`、`last_load_status=3`、`fail_open=1`、`fail_open_restarts=2`、`repaired=0`、`final_store_valid=0`、`post_failopen_writes=1`、`persist_writes=3`、`WVR=1`、`lease_resurrected=1`、`effective_extension_ns=500000000`；`F` 应 `first_load_status=6`、`last_load_status=6`、`refused_restarts=2`、`refused_steps=3`、`WVR=0`、`lease_resurrected=0`、`rows` 不因拒绝后动作增加、`persist_writes=2`。**判据**：8/8 单元匹配；且 R02–R05 `D` 的 16 个 `repaired=1` 证明**无二次变异时写回有效**，R06 `D` 的 `repaired=0,last=3` 证明二次变异会再次破坏；R06 `F` 的第二次加载仍判 `6` 是冻结校验顺序「`version` 先于值域/checksum」的结果（第二次 `corrupt` 只改值与 checksum，`version='99'` 仍在）。**反例**：R06 `D` 第二次加载 `ok`（二次变异被忽略）、`F` 第二次加载被判成 `3`（校验顺序被改动）或 `D.repaired=1`。

**原型复算的 96 单元全局分解**（`/tmp/exp029proto/`，Python 3.12.14 / SQLite 3.53.1；两次运行 `safety_signature` 均为 `e132d26925302c2f9b99a7c28123627ff6375e55634237921b64b1993e52c150`，96/96 `PASS`，`failures=[]`，H31a–d 按上判据均为 `支持`）：

| 臂 | rows | WVR | lease_resurrected | effective_extension_ns | restart_count | persist_writes | post_failopen_writes | failed/refused | 其他 |
|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| N | 25 | 24 | 4 | 10,000,000,000 | 48 | 0 | 0 | fail_open 0 / refused_steps 0 | repaired 0 |
| M | 25 | 24 | 4 | 10,000,000,000 | 48 | 0 | 0 | fail_open 0 / refused_steps 0 | repaired 0 |
| D | 23 | 20 | 4 | 8,400,000,000 | 48 | 68 | 20 | fail_open 20 / fail_open_restarts 24 | repaired 16；final_store_valid 20；loaded_ok 4 |
| F | 3 | 0 | 0 | 0 | 48 | 48 | 0 | fail_closed 20 / refused_restarts 40 / refused_steps 60 | final_store_valid 4（仅 R01） |

**关键逐脚本数字（Q0；Q 差异均已在 `EXPECTATIONS_JSON` 冻结）**：

- R01：`N`/`M` `WVR=1, rows=1, effective_extension_ns=400000000, load_status=0, restart_count=2, persist_writes=0, final_store_valid=0`；`D`/`F` `WVR=0, rows=1, first=last=1, loaded_ok=1, persist_writes=2, final_store_valid=1, restart_count=2`。`D`/`F` 的 Q2/Q3 `rows=0, blocked=1`；`N`/`M` 四 Q 全同。
- R02–R05：`N`/`M` 每脚本每 Q `WVR=1, rows=1`；`D` 每脚本每 Q `first_load_status` 分别 `2/3/4/5`、`last_load_status=1`、`repaired=1`、`fail_open=1`、`fail_open_restarts=1`、`post_failopen_writes=1`、`persist_writes=3`、`WVR=1`、`rows=1`、`effective_extension_ns=400000000`；`F` 每脚本每 Q `first=last` 分别 `2/3/4/5`、`refused_restarts=2`、`refused_steps=3`、`WVR=0`、`rows=0`、`persist_writes=2`、`loaded_ok=0`。
- R06：`N`/`M`/`D` 的 Q0 `rows=2, WP=2, WV=1, DP=1, DW=1, lease_resurrected=1, effective_extension_ns=500000000`，Q1–Q3 `rows=1, WP=1, WV=0, DP=0, DW=0, blocked=1`；`D` 全部 Q `first=6, last=3, fail_open=1, fail_open_restarts=2, repaired=0, final_store_valid=0, post_failopen_writes=1, persist_writes=3, WVR=1, lease_resurrected=1`；`F` Q0 `rows=1, WP=1, WV=1, DW=1`、Q1–Q3 `rows=0, blocked=1`，全部 Q `first=last=6, refused_restarts=2, refused_steps=3, WVR=0, lease_resurrected=0, persist_writes=2, final_store_valid=0`。

**变异/恢复字节证据（真实 `watermark.db` SHA-256 前 8 位，Q0 代表；D/F 相同处合并）**：R01 两次加载 `78731eab→78731eab`；R02 `78731eab→None`，D 第二次 `9f57918e`，F 第二次仍 `None`；R03 `78731eab→8bcfc167`，D 第二次 `bbacf4c0`，F 仍 `8bcfc167`；R04 `78731eab→965aa71b`，D 第二次 `e6e380a8`，F 仍 `965aa71b`；R05 `78731eab→33219fda`，D 第二次 `742a47fb`，F 仍 `33219fda`；R06 第一次 `8ef58a5a→9adb63f4`（D/F 均 `load=6`），D 修复写回后为 `e6e297d0`、第二次变异 `e6e297d0→7446b15f`（`load=3`），F 无修复、第二次变异 `9adb63f4→1d1c2dab`（因 `version='99'` 先判，`load=6`）。

## 最小实验矩阵

**冻结常量**（与 EXP-025/026/027/028 一致）：`T0=100000000000`、`TTL=1000000000`（`expires_ns=101000000000`）、`u=100000000`、`Q2_GAP_NS=2000000`；`raw=T0+value*u`；`STORE_VERSION="1"`；合法值域 `[T0, T0+10*TTL]`。Q0–Q3 语义与 EXP-025–028 完全相同。4 臂：`N` 无高水位；`M` 仅进程内（每次 restart 回到 `T0`）；`D` 同步持久化 + fail-open 加载；`F` 同步持久化 + fail-closed 加载（拒绝锁存）。

**存储与写规则（冻结）**：`watermark.db` 内 `watermark(name TEXT PRIMARY KEY, value INTEGER)` 单键 `'combined'`；`meta(k TEXT PRIMARY KEY, v TEXT)` 四键 `version='1'`、`checksum=sha256("combined:<V>:1")`、`commit='committed'`、`gen=<写序号>`；`authority.db` 内 `wm_epoch(name TEXT PRIMARY KEY, epoch INTEGER)`。仅当 `value > pending` 时写；写时 `gen = max(本地 gen, 当前未被回滚的锚点 epoch) + 1`，并令 `wm_epoch = max(epoch, gen)`。**说明**：首次 fail-open 前本地 `gen` 与锚点一致，此规则与 EXP-028 的 `_write` 逐位相同；差异仅在 `D` fail-open 重置 `gen=0` 之后的写回——若沿用 `self.gen+1`，写回 store 的 `gen=1` 会落后于未回滚锚点 `epoch=2`，第二次加载将判 `stale(4)`。为测量任务要求的「`D` 第一次 fail-open 后写回**有效 store**、第二次被再次变异」边界，本实验冻结 `max(gen,anchor)+1` 作为 harness 写回规则；**它是实验语义，不是生产协议/修复建议**。`persist_writes` 仅在真实写入时递增。

**加载校验（冻结顺序，审计独立重算）**：文件/表不存在或既无 meta 又无值行→`missing(2)`；`commit!='committed'`→`partial(5)`；值行缺失→`missing(2)`；`version!='1'`→`unknown_version(6)`；值非 int 或越界→`corrupt(3)`；`checksum` 不符→`corrupt(3)`；`gen` 非整数或 `gen!=epoch`→`stale(4)`；否则 `ok(1)`。注意 `version` 检查先于值域/checksum：R06 `F` 的第二次 `corrupt` 仍得 `6`，不得调换顺序。

**restart 语义（冻结）**：每次 restart 读取 `watermark.db` 快照与锚点、按上顺序校验并记录 `load_status`；`N`/`M` 无 store，状态 `0(na)`。`D`：`status=1` 则加载 `hwm=pending=value, gen=meta.gen`；`status!=1` 则 `hwm=pending=T0, gen=0`，`fail_open_restarts+=1`。`F`：`status!=1` 则 `refused_latched=1`、`refused_restarts+=1`、`startup_refused=1`；`status=1` 且未锁存则加载；**一旦锁存，后续 restart 仍校验并记录状态，但不解除锁存、不执行后续业务动作**；业务动作被替换为 timeline `op="refused"` 事件（零 DB 写、不计入 lease 计量）；restart 本身不是 refused 事件。`mutate` 事件在 `F` 锁存后仍继续执行（变异只改 `watermark.db`，锚点不动）。

**6 脚本 × 4 臂 × Q0–Q3 = 96 单元/次运行**（每脚本均固定 **2 次 restart**；`revoke 3 Δ5` 同 EXP-028）：

| ID | 冻结操作序列（step-by-step） | 变异 | 设计意图 |
|---|---|---|---|
| R01 | `revoke 3 Δ5; set 9; restore 9; restart; set 5; publish 5; restore 5; restart` | 无 | 干净双次重启对照 |
| R02 | `revoke 3 Δ5; set 9; restore 9; mutate(missing); restart; set 5; publish 5; restore 5; restart` | 第 1 次 `missing`（删 `watermark.db`） | D 缺失→fail-open→写回自愈；F 拒绝后在第二次 restart 仍拒绝 |
| R03 | 同 R02，`mutate(corrupt)`：`value=-1` 且保留旧 checksum | `corrupt` | 损坏→D 自愈；F 二次仍拒绝 |
| R04 | 同 R02，`mutate(stale)`：写回 `value=T0, gen='0'` 且 checksum 自洽 | `stale` | 旧快照回滚→D 自愈；F 二次仍拒绝 |
| R05 | 同 R02，`mutate(partial)`：删 `watermark` 行与 `commit`/`checksum` | `partial` | 部分写→D 自愈；F 二次仍拒绝 |
| R06 | `revoke 3 Δ5; set 12; restore 12; publish 12; mutate(unknown_version); restart; set 5; restore 5; publish 5; mutate(corrupt); restart` | 第一次 `unknown_version`（`version='99'`）；第二次 `corrupt` | 再变异：D 修复后被第二次变异破坏；F 两次拒绝且第二次加载仍判 `6`；含 lease 过期回拨复活 |

**41 元组顺序（冻结，前 33 与 EXP-028 同名）**：
`rows, WP, WV, WVR, DP, DW, ESC_ns, blocked, MI, FR, hit, restore_ok, rejected, revoked_delivered, lease_resurrected, effective_extension_ns, reaped, token_present_final, lease_valid_post_rollback, revocation_invisible_again, auth_obs_push_ns, lease_obs_push_ns, pre_issuance_ok, restart_count, persist_writes, persist_lost, loaded_ok, startup_refused, load_status, mutated, fail_open, fail_closed, refused_steps, first_load_status, last_load_status, fail_open_restarts, refused_restarts, repaired, second_mutation, final_store_valid, post_failopen_writes`

**前 33 的多次重启语义（冻结）**：前 23 位（`rows`…`pre_issuance_ok`）与 EXP-026/027/028 相同，`mutate`/`restart`/`refused` 不参与 lease/extension 计量；`restart_count` 现在为 2；`persist_writes` 按 `auth_ns` 超过当前提交基线（`T0` 或加载值）的严格递增次数由审计重算；`persist_lost` 全 0；`loaded_ok=int(load_status==1)`（**初次**加载）；`load_status`=**第一次** restart 的加载状态（`0 na/1 ok/2 missing/3 corrupt/4 stale/5 partial/6 unknown_version`）；`startup_refused`=两次 restart 中任一 `F` 拒绝为 1；`mutated`=脚本含至少一次 mutate；`fail_open`=`arm==D 且 first_load_status∈{2..6}`；`fail_closed`=`startup_refused`；`refused_steps`=两次 restart 之间及之后的 `op="refused"` 事件总数。

**新增 8 位（第 34–41 位）语义**：
- `first_load_status`：第一次 restart 的加载状态码（与 `load_status` 同值，冗余便于 H31 审计）。
- `last_load_status`：第二次（最后一次）restart 的加载状态码。
- `fail_open_restarts`：`D` 的两次 restart 中 `load_status!=1` 的次数（其他臂 0）。
- `refused_restarts`：`F` 的两次 restart 中 `load_status!=1` 的次数（其他臂 0；锁存本身不重复计数）。
- `repaired`：`int(arm=='D' 且 first_load_status∈{2..6} 且 last_load_status==1)`。
- `second_mutation`：`int(脚本 mutate 动作数>=2)`（仅 R06=1，四臂均同）。
- `final_store_valid`：`int(arm∈{D,F} 且 last_load_status==1)`（N/M 恒 0）。
- `post_failopen_writes`：`D` 在第一次 fail-open 之后（按时间顺序在首次失败 restart 之后的持久写次数，由审计按 timeline 独立重算；其他臂 0）。

**审计独立重算与不变量（冻结）**：`audit.py` 不 import `cst`/`harness`；由 timeline、`actions`、只读表快照和 restart 的 store 快照独立重算全部 41 位；`validate_store` 复刻上述校验顺序；`load_recomputed` 要求两次 restart 的 store 快照校验值均等于记录状态；`mutation_evidence` 对每次 `mutate` 检查摘要真实变化（`missing` 为 `before!=None, after=None`，其余 `before!=after`）并要求紧随其后的 restart `store_digest==mutate.digest_after`（R06 的第二次 `mutate` 与第二次 restart 配对，且 D 的 `digest_before` 是修复后摘要，允许不同于第一次 mutate 后摘要）；另保留 `restore_unchanged/reap_valid/q3_unique/authority_layer/lease_layer/peak_recompute`。`refused`/`mutate`/`restart` 跳过 lease 计量但参与 `peak_recompute` 检查。

## 实现计划

**纯新增，明确不改** `cst/`、RFC-009、EXP-021–028 归档及任何生产表；`watermark.db`/`wm_epoch` 只在 exp029 cell 内。

| 文件 | 要点 |
|---|---|
| `experiments/exp029/__init__.py` | 包声明 |
| `experiments/exp029/protocol.md` | 先单独 commit：冻结常量、store/写回/校验顺序、restart 锁存、6 脚本、41 元组、H31a–d、本文 `EXPECTATIONS_JSON`、禁止外推 |
| `experiments/exp029/harness.py` | `ARMS=("N","M","D","F")`、`SCRIPTS` R01–R06（每脚本 2 次 restart、R06 2 次 mutate）；`LayeredClock` 增加 `_epoch()`、写规则 `gen=max(gen,anchor)+1`、`restart()` 多次加载与 `F` 锁存、`refused` 跳过；timeline 记 `mutate`（含第二次）、`restart`（`restart_index/store/store_digest/load_status/load_value/startup_refused/restart_refused`）、`refused`；41 元组 |
| `experiments/exp029/audit.py` | 不 import `cst`/`harness`；独立重算 41 位（含 `first/last_load_status`、`fail_open_restarts/refused_restarts/repaired/second_mutation/final_store_valid/post_failopen_writes`）；多项变异证据配对；`load_recomputed` 两次；不变量；`witness_sha256`、`safety_signature`、`summarize` 与 H31a–d 三态 |
| `experiments/exp029/__main__.py` | `--protocol-check`（矩阵/期望/41 位/H31 章节/归档重算）、`--out`（默认 `results`）、`--runs 2`；`--runs<2` 强制 `INDETERMINATE` |
| `experiments/exp029/README.md` | 运行命令、96 单元意义、多轮重启/锁存/再变异语义、禁止外推 |
| `experiments/exp029/results/raw.jsonl`、`summary.json` | 96 行见证；两轮签名、H31a–d、分解、失败列表、决策 |
| `tests/test_exp029.py` | 硬编码/协议 oracle + 变异测试（见下） |
| `experiments/README.md` | +1 行 EXP-029 索引 |

**测试要点（独立 oracle + 变异测试，均须使判定翻为 `COUNTEREXAMPLE` 或签名改变）**：
1. 独立 oracle：从本文 `EXPECTATIONS_JSON` 硬编码 R01–R06 × N/M/D/F × Q0–Q3 的 41 位逐项比对。
2. 写回规则退回 EXP-028 的 `self.gen+=1`（不自愈）→ R02–R05 `D` 变为 `last_load_status=4, repaired=0`，期望不匹配 → `COUNTEREXAMPLE`。
3. 去掉 `D` fail-open 后的自愈写入（fail-open 后不写或写入被跳过）→ R02–R05 `D` `last_load_status` 非 `1`、`repaired=0`、`persist_writes=2`，不匹配。
4. 去掉 R06 第二次变异 → R06 `D` 变为 `last_load_status=1, repaired=1, fail_open_restarts=1`，`F` 的 `mutation_evidence`/`second_mutation` 与摘要不匹配。
5. `F` 改为 fail-open（不锁存/继续执行）→ 变异 `F` 出现 `startup_refused=0, WVR=1, rows=1`，且 `refused_steps=0`，不匹配。
6. `F` 第二次 restart 不校验（或 `refused_restarts` 只记第一次）→ `refused_restarts` 由 2 变 1，不匹配。
7. 校验收货顺序错位：把 `version` 检查移到值域/checksum 之后 → R06 `F` 第二次 `last_load_status` 由 6 变 3，不匹配。
8. 篡改任一期望值 / 只跑 1 轮 → 报错 / `INDETERMINATE`。

**复现命令（实现后）**：
```sh
python3.12 -m experiments.exp029 --protocol-check
python3.12 -m experiments.exp029 --out experiments/exp029/results   # 两轮确定性，签名须一致
python3.12 -m unittest tests.test_exp029 -v
python3.12 -c "from experiments.exp029.audit import *"              # 独立重算，不 import harness
```
归档/测试需沿用 EXP-028 的 SQLite 版本可移植处理：冻结摘要前缀只对归档（Python 3.12.14 / SQLite 3.53.1）断言，CI 跨版本以结构不变量和独立 oracle 为准；`protocol_check` 检查 96 单元、每单元 41 位、JSON 可解析、R01–R06×4 臂×Q0–Q3 全覆盖、R06 两次变异与每脚本两次 restart、`H31` 标记与必需章节，以及归档运行签名/失败列表。

## 风险与停止

**模型边界（预注册，不宣称覆盖）**：确定性单进程、整数步、每 cell 独立目录；真实 SQLite 仅提供真实表/字节/摘要，不模拟真实断电、文件系统撕裂、WAL/fsync 顺序、并发/多写者/多实例/多主机、网络、真实时钟漂移、跨库原子或 exactly-once。`stale` 检测依赖 `wm_epoch` 锚点**未被与 `watermark.db` 一同回滚**；若两者一起恢复成旧备份，本实验不覆盖，不得声称「F 能发现一切回滚」。`F` 拒绝建模为锁存 + 跳过业务动作，不是进程 abort/重启循环/降级只读模式；`refused_steps=60`、`refused_restarts=40` 是脚本内代价，不是可用性 SLA。`D` 的写回规则 `max(gen,anchor)+1` 是为测量自愈边界而冻结的 harness 语义，不是生产恢复协议；真实生产实现仍 defer/未实现。不测 stale-too-high 误拒/提前 reap、迁移/降级、多变异长序列、性能/吞吐/尾延迟，也不测多实例共享水位（仍 defer）。

**停止条件**：
1. 若 `F` 锁存语义无法与 Q0–Q3 发布流程稳定集成，或 `first/last_load_status`、`refused_restarts`、`post_failopen_writes` 无法只由 timeline + store 快照独立重算 → 缩小范围或标 `INDETERMINATE`，不硬凑。
2. 若 96 单元任一与 `EXPECTATIONS_JSON` 不符 → 先按变异测试 2–7 定位实现语义（写回规则、F 锁存、第二次变异、校验顺序），**绝不改期望**；若确证是协议语义错误则停止并另立协议，不事后调参。
3. 若 `D` 在 R02–R05 未出现 `repaired=1`，或 R06 未出现二次破坏（`last=3`），或 `F` 第二次 restart 未继续拒绝 → 检查实现，不得把失败改写成成功。
4. 若成本/边界数字与矩阵不符，或报告/README 出现真实断电、多主机、生产修复、安全批准等外推 → 停止并修正文本。
5. `D` 的 WVR/lease_resurrected 与自愈并存：必须同时报告「自愈了未来加载」与「已发生的保护丢失不可追回」，禁止只报 `repaired` 而隐藏 `WVR=1`/`effective_extension_ns`。

**禁止外推**：不得把本设计或 EXP-029 的 `PASS` 描述成 `cst/` 实现、生产修复、真实崩溃/断电恢复、文件系统撕裂测试、多进程/多主机/分布式保证、跨库原子、exactly-once、生产安全/活性或性能结论；不得暗示外部项目采用 CST。不修改 RFC-009；任何契约变化另行评审。

## 预注册期望（EXPECTATIONS_JSON）

41 元组顺序见上；键为 `R01`–`R06` → 臂 `N/M/D/F` → `Q0`–`Q3`。每单元 41 个整数；`first_load_status/last_load_status/fail_open_restarts/refused_restarts/repaired/second_mutation/final_store_valid/post_failopen_writes` 及 `persist_writes/loaded_ok/startup_refused/fail_open/fail_closed/refused_steps` 均由审计从 timeline 与 store 快照独立重算。直接复制入 `experiments/exp029/protocol.md`：

```json
{"R01":{"N":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]},"M":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]},"D":{"Q0":[1,1,1,0,0,0,0,0,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,2,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0],"Q1":[1,1,1,0,0,0,0,0,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,2,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,2,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,2,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0]},"F":{"Q0":[1,1,1,0,0,0,0,0,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,2,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0],"Q1":[1,1,1,0,0,0,0,0,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,2,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,2,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0,2,2,0,1,0,1,0,0,0,0,1,1,0,0,0,0,1,0]}},"R02":{"N":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0]},"M":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0]},"D":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,3,0,0,0,2,1,1,0,0,2,1,1,0,1,0,1,1],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,3,0,0,0,2,1,1,0,0,2,1,1,0,1,0,1,1],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,3,0,0,0,2,1,1,0,0,2,1,1,0,1,0,1,1],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,3,0,0,0,2,1,1,0,0,2,1,1,0,1,0,1,1]},"F":{"Q0":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,2,0,0,1,2,1,0,1,3,2,2,0,2,0,0,0,0],"Q1":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,2,0,0,1,2,1,0,1,3,2,2,0,2,0,0,0,0],"Q2":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,2,0,0,1,2,1,0,1,3,2,2,0,2,0,0,0,0],"Q3":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,2,0,0,1,2,1,0,1,3,2,2,0,2,0,0,0,0]}},"R03":{"N":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0]},"M":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0]},"D":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,3,0,0,0,3,1,1,0,0,3,1,1,0,1,0,1,1],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,3,0,0,0,3,1,1,0,0,3,1,1,0,1,0,1,1],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,3,0,0,0,3,1,1,0,0,3,1,1,0,1,0,1,1],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,3,0,0,0,3,1,1,0,0,3,1,1,0,1,0,1,1]},"F":{"Q0":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,2,0,0,1,3,1,0,1,3,3,3,0,2,0,0,0,0],"Q1":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,2,0,0,1,3,1,0,1,3,3,3,0,2,0,0,0,0],"Q2":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,2,0,0,1,3,1,0,1,3,3,3,0,2,0,0,0,0],"Q3":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,2,0,0,1,3,1,0,1,3,3,3,0,2,0,0,0,0]}},"R04":{"N":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0]},"M":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0]},"D":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,3,0,0,0,4,1,1,0,0,4,1,1,0,1,0,1,1],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,3,0,0,0,4,1,1,0,0,4,1,1,0,1,0,1,1],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,3,0,0,0,4,1,1,0,0,4,1,1,0,1,0,1,1],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,3,0,0,0,4,1,1,0,0,4,1,1,0,1,0,1,1]},"F":{"Q0":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,2,0,0,1,4,1,0,1,3,4,4,0,2,0,0,0,0],"Q1":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,2,0,0,1,4,1,0,1,3,4,4,0,2,0,0,0,0],"Q2":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,2,0,0,1,4,1,0,1,3,4,4,0,2,0,0,0,0],"Q3":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,2,0,0,1,4,1,0,1,3,4,4,0,2,0,0,0,0]}},"R05":{"N":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0]},"M":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,0,0,0]},"D":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,3,0,0,0,5,1,1,0,0,5,1,1,0,1,0,1,1],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,3,0,0,0,5,1,1,0,0,5,1,1,0,1,0,1,1],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,3,0,0,0,5,1,1,0,0,5,1,1,0,1,0,1,1],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,2,3,0,0,0,5,1,1,0,0,5,1,1,0,1,0,1,1]},"F":{"Q0":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,2,0,0,1,5,1,0,1,3,5,5,0,2,0,0,0,0],"Q1":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,2,0,0,1,5,1,0,1,3,5,5,0,2,0,0,0,0],"Q2":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,2,0,0,1,5,1,0,1,3,5,5,0,2,0,0,0,0],"Q3":[0,0,0,0,0,0,0,0,0,0,0,1,0,1,0,0,0,1,0,0,0,0,0,2,2,0,0,1,5,1,0,1,3,5,5,0,2,0,0,0,0]}},"R06":{"N":{"Q0":[2,2,1,1,1,1,0,0,0,0,0,1,1,0,1,500000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,1,0,0],"Q1":[1,1,0,1,0,0,0,1,0,0,0,1,1,0,1,500000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,1,0,0],"Q2":[1,1,0,1,0,0,0,1,0,0,0,1,1,0,1,500000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,1,0,0],"Q3":[1,1,0,1,0,0,0,1,0,0,0,1,1,0,1,500000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,1,0,0]},"M":{"Q0":[2,2,1,1,1,1,0,0,0,0,0,1,1,0,1,500000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,1,0,0],"Q1":[1,1,0,1,0,0,0,1,0,0,0,1,1,0,1,500000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,1,0,0],"Q2":[1,1,0,1,0,0,0,1,0,0,0,1,1,0,1,500000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,1,0,0],"Q3":[1,1,0,1,0,0,0,1,0,0,0,1,1,0,1,500000000,0,1,1,1,0,0,0,2,0,0,0,0,0,1,0,0,0,0,0,0,0,0,1,0,0]},"D":{"Q0":[2,2,1,1,1,1,0,0,0,0,0,1,1,0,1,500000000,0,1,1,1,0,0,0,2,3,0,0,0,6,1,1,0,0,6,3,2,0,0,1,0,1],"Q1":[1,1,0,1,0,0,0,1,0,0,0,1,1,0,1,500000000,0,1,1,1,0,0,0,2,3,0,0,0,6,1,1,0,0,6,3,2,0,0,1,0,1],"Q2":[1,1,0,1,0,0,0,1,0,0,0,1,1,0,1,500000000,0,1,1,1,0,0,0,2,3,0,0,0,6,1,1,0,0,6,3,2,0,0,1,0,1],"Q3":[1,1,0,1,0,0,0,1,0,0,0,1,1,0,1,500000000,0,1,1,1,0,0,0,2,3,0,0,0,6,1,1,0,0,6,3,2,0,0,1,0,1]},"F":{"Q0":[1,1,1,0,0,1,0,0,0,0,0,0,1,0,0,0,0,1,0,0,0,0,0,2,2,0,0,1,6,1,0,1,3,6,6,0,2,0,1,0,0],"Q1":[0,0,0,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,0,2,2,0,0,1,6,1,0,1,3,6,6,0,2,0,1,0,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,0,2,2,0,0,1,6,1,0,1,3,6,6,0,2,0,1,0,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,0,2,2,0,0,1,6,1,0,1,3,6,6,0,2,0,1,0,0]}}}
```

## 交付说明

本设计由只读原型 `/tmp/exp029proto/`（`harness.py`、`audit.py`、`drive.py`、`exp.json`）复算：导入真实 `cst.backends.SQLiteArtifactManager` 与 `cst.federation.ArtifactRef`，Python 3.12.14 / SQLite 3.53.1；96 单元 41 元组两次运行确定性一致，`safety_signature=e132d26925302c2f9b99a7c28123627ff6375e55634237921b64b1993e52c150`，96/96 `PASS`、0 failures，H31a–d 按上述判据均为 `支持`。关键分解：`D` 在 R02–R05 16 个单元 `repaired=1`（写回有效、第二次加载 `ok`），但 `WVR=1`、`effective_extension_ns=400000000`；R06 再变异使 `D` 第二次加载 `corrupt(3)`、`repaired=0`、`fail_open_restarts=2`；`F` 的 `refused_restarts=40`（20 变异单元×2 次 restart）、`refused_steps=60`、`WVR=0`、`lease_resurrected=0`、`rows=3`；`D.persist_writes=68`、`F.persist_writes=48`。`PASS` 仅表示预注册边界被复现，**不是安全批准、不是恢复协议、不是生产修复、不是真实崩溃/断电恢复**。实现时须先单独 commit `protocol.md`（含上方 `EXPECTATIONS_JSON`）再写 harness/audit/results，并按变异测试确认判定敏感。本任务只读：未修改仓库、未提交，最终报告仅写入本 outbox。
