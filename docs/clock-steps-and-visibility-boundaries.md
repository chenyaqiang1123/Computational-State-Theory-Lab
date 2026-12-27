# 时钟步进、TTL 租约与撤销可见性边界备忘

本文综合 EXP-023/024 的受控时钟发现，供 RFC-009 读者及后续设计、评审引用。它是一份研究边界备忘，不是安全性结论、修复说明、P3 重开依据或 P1 原生集成证据。

## 范围

本文只讨论单可信主机时钟上的受控注入阶跃（backward/forward jumps）、真实 `SQLiteArtifactManager` 的 TTL 租约，以及 EXP-021 语义下 authority、`visible_at_ns` 和 Q3 单事务栅栏共用该时钟时的行为。实现中的租约区间是 `issued_ns <= now < expires_ns`；`acquire` 会先 reap，`restore` 则检查区间而不删除行（[cst/backends.py:257-314](../cst/backends.py#L257)）。

不在范围内的有真实 NTP 行为或连续漂移、多主机或多进程、分布式时钟共识、跨库原子、exactly-once、生产安全、吞吐和尾延迟。EXP-021 的虚拟时钟禁止回退；EXP-022 使用受控时间戳且单调前进，没有覆盖时钟漂移或回跳（[EXP-021 README:52-61](../experiments/exp021/README.md#L52)，[EXP-022 README:26-29](../experiments/exp022/README.md#L26)）。EXP-023 只测 TTL 租约；EXP-024 才把租约、authority、撤销可见性和发布谓词合流到同一个时钟（[EXP-023 README:24-31](../experiments/exp023/README.md#L24)，[EXP-024 protocol:3-15](../experiments/exp024/protocol.md#L3)）。

## 可用证据

| 证据 | 范围 | 归档结果及边界 |
|---|---|---|
| EXP-021 | 两个本地 SQLite 域，延迟撤销与 Q0--Q3 发布策略 | 13 个场景、49 条预注册判定 `PASS`；Q3 的零 `WV/FR/MI/DP` 含构造保证，虚拟时钟回退是 fail-stop（[README:3-25](../experiments/exp021/README.md#L3)，[README:52-61](../experiments/exp021/README.md#L52)）。 |
| EXP-022 | 单 SQLite 事务域中的真实本地进程并发和 fencing | 归档 `PASS`，但仅适用于受控时间戳；明确不建立时钟共识、跨库原子或性能结论（[README:3-15](../experiments/exp022/README.md#L3)，[README:26-29](../experiments/exp022/README.md#L26)）。 |
| EXP-023 | 真实 `SQLiteArtifactManager`、12 个基础场景及 5 个进程内高水位配对臂 | 归档 decision=`COUNTEREXAMPLE`，17 行中 16 行匹配。S11-M 冻结期望 `rejected=3`，实际四次 restore 均拒绝、`observed=4`；这是预注册计数错误，**不能写成 PASS**，归档未重跑，ERRATUM 保留 `COUNTEREXAMPLE`（[README:17-22](../experiments/exp023/README.md#L17)，[ERRATUM:3-21](../experiments/exp023/ERRATUM.md#L3)）。H23a/H23b/H23c 的基础结果仍匹配。 |
| EXP-024 | 共用时钟下 18 场景 × Q0--Q3，合流租约、撤销和发布 | 两次确定性运行共 72/72 单元匹配，decision=`PASS`，且 `S24_disproved=true`。这里的 `PASS` 是风险预测被复现，绝非安全批准（[README:3-8](../experiments/exp024/README.md#L3)，[protocol:39-53](../experiments/exp024/protocol.md#L39)）。 |

## 关键结果

1. **回拨延长有效租约，但回拨到签发前会被拒。** EXP-023 S03 的 `effective_extension_ns=500,000,000`，S10 为 `900,000,000`；S04 回拨到 issue 之前，原始时钟臂拒绝 restore，而 S04-M 的高水位对照放行（[EXP-023 protocol:31-45](../experiments/exp023/protocol.md#L31)）。EXP-024 在合流场景中再次量得 S04 `400,000,000 ns`、S05 `700,000,000 ns`（[EXP-024 protocol:59-70](../experiments/exp024/protocol.md#L59)）。
2. **过期但未 reap 的行可被回拨“复活”。** EXP-023 S05 `resurrected=1`、S11 `resurrected=2`，所以 `S23_disproved=true`；S11 同时量得 `effective_extension_ns=1,500,000,000`（[README:17-22](../experiments/exp023/README.md#L17)，[protocol:33-40](../experiments/exp023/protocol.md#L33)）。EXP-024 S08 也有 `lease_resurrected=1`。显式或 acquisition-triggered reap 会阻断租约复活：EXP-023 S06/S07 分别由显式 reap/acquire-reap 删除旧 token；EXP-024 S09 为 `reaped=1`、`lease_resurrected=0`（[EXP-023 protocol:34-35](../experiments/exp023/protocol.md#L34)，[EXP-024 protocol:65-70](../experiments/exp024/protocol.md#L65)）。
3. **前跳会提前制造过期和回收。** EXP-023 S08 前跳到过期之后，旧租约被拒并 reap，随后签发新租约；S09 是未越过 expiry 的对照（[EXP-023 protocol:36-37](../experiments/exp023/protocol.md#L36)）。EXP-024 S08 的前跳产生 `DW=1`，S07 则展示前跳跨过 `visible_at_ns` 后撤销可见；两者的操作顺序及指标定义见 [EXP-024 protocol:22-35](../experiments/exp024/protocol.md#L22)。
4. **EXP-024 S04 Q3 `WVR=1` 暴露的是时间前提，不是 SQL 原子性失败。** 回拨让曾经满足 `visible_at_ns <= now` 的撤销重新不可见；Q3 在同一事务中用同一个回拨后的 `now` 检查可见性，于是放行已经可见过的撤销。单事务内的判断仍一致，失效的是“撤销一旦可见便保持可见”所隐含的时钟单调性前提（[README:21-26](../experiments/exp024/README.md#L21)，[protocol:10-15](../experiments/exp024/protocol.md#L10)）。
5. **EXP-024 S09 表明 reap 不保护 authority 栅栏。** 该场景已经 `reaped=1`、`lease_resurrected=0`，但 Q3 仍为 `WVR=1`：租约行被清理不改变 `visible_at_ns <= now` 因回拨而翻转的事实（[README:4-8](../experiments/exp024/README.md#L4)，[protocol:23-24](../experiments/exp024/protocol.md#L23)）。
6. **租约有效不等于撤销检查。** EXP-024 S02 Q1 有 `WV=1`：租约仍有效，但撤销已可见，Q1 仍发布。这是 EXP-021 已知的租约门控边界，而非新安全退化；H24d 明确预注册 Q1 忽略可见撤销、仅因租约缺失或无效而阻断（[EXP-024 protocol:19-20,43-44](../experiments/exp024/protocol.md#L19)，[EXP-021 README:16-21](../experiments/exp021/README.md#L16)）。
7. **若干零值是构造保证。** EXP-024 S07/S04-M 中 Q3 的零 `WV` 来自同事务、同一个 `now` 谓词以及预置的 fence 和 receipt；S06/S12 的零 `DP` 来自 `q3_idempotency` 部分唯一索引和 `INSERT OR IGNORE`（[EXP-024 README:21-24](../experiments/exp024/README.md#L21)）。EXP-021 对相同机制已有同样限定：这不是独立测得的收益，也不证明一般或跨域原子性（[EXP-021 README:16-26](../experiments/exp021/README.md#L16)）。

## 对设计与 RFC-009 的含义

RFC-009 已规定使用一个可信主机时钟，并指出现存租约区间内的 backward jump 会延长有效时长，而下一次成功 acquire 或显式 `reap_expired()` 才清除过期及无日期 token（[RFC-009:30-35](../rfcs/009-version-fenced-dependencies.md#L30)）。EXP-023/024 没有改变这项契约，而是用冻结场景和数值矩阵量化了这一句限制，并显示它会与 authority 可见性合流。

Q3 的 `visible_at_ns <= now` 谓词若要支持“撤销一旦可见便保持可见”，需要 `now` 对该语义单调。若原始时钟允许回拨，后续设计可以研究在时间源或可见性水位层处理，例如单调高水位或单调可见性水位；这些只是方向，尚未实现，也未验证为通用修复。reap 只清租约，不保护 authority 栅栏。因此回归和边界设计可能需要分别考虑租约有效区间与撤销可见性两层单调性。

本备忘不修改 `cst/` 核心，也不修改 RFC-009。是否需要 RFC 勘误或扩写，由维护者另行决定。

## 高水位包裹的收益与代价

所有六个 EXP-024 `-M` 臂均为 `WVR=0`；高水位臂还保持 `lease_resurrected=0`、`revocation_invisible_again=0`、`effective_extension_ns=0`（[EXP-024 README:3-8](../experiments/exp024/README.md#L3)，[protocol:68-70](../experiments/exp024/protocol.md#L68)）。EXP-023 的配对臂同样把 extension/resurrection 压为零，但其 S11-M 仍受上述计数 ERRATUM 约束，不能据此改称整个实验 PASS。

代价同样可见。S10-M（与 EXP-023 S04-M 同类）把回拨到签发前的拒绝变为放行：`rejected` 从 1 变 0，EXP-024 Q1 的 `MI` 从 1 变 0；这不是单向安全收益，而是 pre-issuance 语义被包裹时钟改变。S08-M 因高水位已越过 expiry 而保留过期行，`reaped=0`（[EXP-024 README:7-8](../experiments/exp024/README.md#L7)，[protocol:65-70](../experiments/exp024/protocol.md#L65)）。真实回拨期间，包裹还会把观测时间维持在历史高点。

该高水位只是进程内注入包裹，状态在重启时丢失，而且本身不 reap 过期行；它不是已实现修复，也不是安全批准（[EXP-023 README:28-30](../experiments/exp023/README.md#L28)，[EXP-024 protocol:50-53](../experiments/exp024/protocol.md#L50)）。

## 禁止外推

不得从本备忘声称真实 NTP 或漂移行为、分布式时钟共识、多主机/多进程保证、跨库原子、exactly-once、生产安全、吞吐或尾延迟；不得把高水位称为已实现修复；不得把 EXP-024 的 `PASS` 或任何 `WVR=1` 描述为安全通过；不得暗示外部项目采用 CST。

本备忘也不是 P3 重开或 P1 原生集成的证据。EXP-023 的归档 decision 始终是 `COUNTEREXAMPLE`，S11-M 的计数 ERRATUM 必须如实保留；EXP-024 的 `PASS` 只表示预注册风险被复现。现有 P3 决策的准确表述仍是：受控本地证据尚未证明通用协调器优于持有相同业务信息的手写编排，未被证伪不等于无用（[P3 决策:55-66](p3-federation-decision.md#L55)）。
