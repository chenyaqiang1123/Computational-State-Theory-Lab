# P3 federation layer 决策备忘

基准：commit `149b8f7`，2026-12-27。本备忘记录负结果，不表示 federation 已被证伪或无用。

## 决策摘要

选择 **B：只发布 conformance profile**。`cst/federation.py` 保留但冻结为参考实现与 conformance oracle：不删除、不产品化，也不扩展为通用协调器。冻结范围包括分布式租约、持久计划进度、跨库原子提交、通用工作流调度以及把 `recover()` 包装成生产 API。现有实现仅用于复现实验、验证 profile 和检验新 adapter。

## federation layer 的定义与范围

federation layer 是薄控制面组合层，不是数据面。各 artifact manager 继续拥有字节、身份、版本、兼容性、租约、完整性和 restore；effect authority 拥有外部效果结果；workflow manager 拥有执行顺序与 checkpoint 边界。CST 只校验复合计划和依赖闭包，检查能力、新鲜证据与未决效果，按序取得租约并调用 manager-owned restore，最后报告部分失败（[RFC-007:5-11](../rfcs/007-federated-recovery-contract.md#L5)；[RFC-008:5](../rfcs/008-manager-capability-and-evidence.md#L5)）。

`DependencyRef`、`ArtifactRef` 和 `RecoveryPlan` 描述带 manager/version/generation 栅栏的计划；`ArtifactManager` 保持 `validate/acquire/restore/release` 的窄接口；`WorkflowRequirements` 必须独立于待审计划；`ManagerCapabilities` 与 `ValidationEvidence` 明示能力和证据；lease 限定读取有效期；`EffectLedger` 记录但不执行外部效果。协调器不是任何 payload 或外部效果的真相源，也不能把 manager 的断言提升为全局保证。实现开头声明无 distributed commit（[cst/federation.py:1](../cst/federation.py#L1)）；RFC 进一步指出无持久计划进度与分布式共识，并限定它不是分布式原子事务（[RFC-007:29](../rfcs/007-federated-recovery-contract.md#L29)）。

## 证据盘点

| 证据 | 已观察结果 | 能支持的结论与限制 |
|---|---|---|
| EXP-008 | 文件 JSON manifest 与 SQLite BLOB 两个本地数据面；错误 tenant/version、损坏文件、未决 effect、环、缺 manager、restore 失败 6 类故障 fail closed（[结果:1-6](exp008-results.md#L1)）。 | 展示本地单进程 API composition，不是跨产品互操作；未测分布式租约、网络分区、并发 mutation 或 atomic commit。 |
| EXP-009/010 | 32 场景 × 5 组：25 个应拒绝、5 个应成功、2 个边界反例；A/G/C0 分别漏 16/6/2，B/C 漏 0，但五组都漏 2/2，且释放故障各残留 1 个持久租约（[exp009:29-45](../experiments/exp009.md#L29)）。3,000 条单线程计时中，C−B 在 4 KiB 为 +60.8 µs（+3.60%，95% CI −19.2…+106.4），1 MiB 为 +282.0 µs（+2.43%，95% CI −64.4…+522.7）；区间均含 0，未检验等效性（[exp009:47-71](../experiments/exp009.md#L47)）。C 为 338 行，B/G 共用 117 行（[exp009:73-75](../experiments/exp009.md#L73)）。 | 独立 requirements 有价值，但当前协调器相对同信息的手写 B 无额外检出收益，也无已证实时延优势。代码量不能外推多项目维护成本。 |
| EXP-011 | 5 个恢复场景：正常为 1 行且重复不新增，其余 4 个为 0 行；异常退出留下 1 个 SQLite 持久租约（[exp011:12-22](../experiments/exp011.md#L12)）。1 s TTL 回归验证到期前 1 ns 可读、到期拒绝、下次申请同事务清理、旧 token 不影响新读者，最终残留 0（[测试:37-72](../tests/test_sqlite_lease_expiry.py#L37)）。 | 独立清单与消费端单事务条件写入分别处理内容错配和提交时授权；未解决远端撤销、跨库原子提交或 exactly-once。 |
| EXP-021 | 两个本地 SQLite 域、13 个固定场景、49 条预注册判定 PASS。S05 的四策略窗口为 `ESC=300000000 ns`；S06 为 `800000000 ns`；另观察租约门控、非原子检查和重复发布（[README:3-14](../experiments/exp021/README.md#L3)）。 | 可见前窗口由 Δ 决定。Q3 的 `WV=FR=MI=DP=0` 依赖单事务谓词、预置 fence 和部分唯一索引，是构造/定义保证，不是独立测得收益（[README:16-26](../experiments/exp021/README.md#L16)）。`ESC` 按名义 `publish_ns`（协议 U 时点）计算；`WP` 未注入 requirements 违规分支（[README:43-50](../experiments/exp021/README.md#L43)）。 |

这些结果满足“保留可复现 oracle”的理由，却没有满足“通用协调器的安全或维护收益超过复杂度”的判据（[RFC-007:39-40](../rfcs/007-federated-recovery-contract.md#L39)；[RFC-008:41-46](../rfcs/008-manager-capability-and-evidence.md#L41)）。

## 尚未证明的边界

- 独立工作流生成的 checkpoint 清单；当前 requirements/清单由调用方或实验手填，清单同源或选错任务仍可能通过（[exp011:30-35](../experiments/exp011.md#L30)）。
- 真实外部 manager 的原生 API 集成及其相对直接编排的成本；EXP-011 未运行 Flink、Temporal、推理引擎或云服务（[exp011:3](../experiments/exp011.md#L3)）。
- 跨库原子性、持久计划推进、分布式一致性与 exactly-once。
- 真实并发、多写者、网络分区/丢包、远端撤销延迟、时钟漂移/反跳、崩溃与断电。
- adapter 身份认证、跨 tenant 授权和恶意/错误 authority；`tenant` 字段不是身份认证（[README:76](../README.md#L76)）。
- 相对先行工作的学术净收益与外部复用收益；H3 未验证，H4 只覆盖本地协议子集（[研究定位:45-50](research-position-v0.3.md#L45)）。

conformance profile 的候选差异仍属暂定，不构成原创性结论或被采纳标准。代码采用 [MIT](../LICENSE)，原创研究文档采用 [CC BY 4.0](../LICENSE-DOCS.md)，第三方论文与代码仍适用其各自许可。

## 选项对比

评分 1–5 是判断，不是测量；“维护复杂度”分数越低越好，其余越高越好。

| 方案 | 内容 | 证据强度 | 增量价值 | 维护复杂度↓ | 可证伪性 | 路线一致性 | 外部复用性 |
|---|---|---:|---:|---:|---:|---:|---:|
| A | 产品化并扩展 federation coordinator | 2 | 2 | 4 | 3 | 2 | 2 |
| **B** | **发布 conformance profile；冻结参考 oracle** | **5** | **4** | **2** | **5** | **5** | **5** |
| C | 删除/移出 coordinator，仅留示例与 ledger | 3 | 2 | 1 | 4 | 3 | 2 |
| D | profile + 一个真实 manager 的最小原生 adapter | 4 | 3 | 3 | 4 | 4 | 4 |

B 保留反例、契约和回归保护，又不把本地 Python 编排器变成产品承诺。D 可作为独立 P1 工作；在取得对照证据前不等于重启 coordinator。

## 结论与保留/冻结清单

- **保留 profile：** RFC-006/008/009、descriptor schema、严格 validator、能力/证据协议、独立 effect ledger、TTL lease 及 conformance tests。
- **保留 oracle：** `cst/federation.py`、相关 backend/capability/ledger 模块和 EXP-008/009/010/011/021 的证据链，用于复现和 adapter 检验。
- **冻结 coordinator：** 不增加 distributed lease、durable progress、cross-store atomic commit、general workflow scheduler 或 production API。
- **准确表述：** 在现有本地对照、故障集和受控时钟下，通用协调器尚未证实优于持有相同业务信息的手写编排，因此暂不为其复杂度付费。federation 未被证伪不等于无用。
- **不能声称：** 跨库原子提交、分布式一致性、exactly-once、生产就绪、吞吐或尾延迟收益、真实 manager 互操作、标准地位，或 openEuler、openFuyao、openYuanRong、3FS、openGauss、Temporal、Flink、CRIU、vLLM 等外部系统采用或认可 CST。

## 触发重审条件

以下任一条件成立才重新打开 P3，而不是默默扩张实现：

1. 至少一个真实生产 manager 通过原生 API 完成 P1，并给出相对直接编排的代码量、故障检出和开销对照。
2. 独立生成的清单使 coordinator 在 `wrong_bytes` 与释放时撤销反例上产生可复现的额外拦截。
3. 真实并发、多写者或远端撤销实验中捕获 manager-local validation 漏掉的跨 manager TOCTOU 风险，且配对开销置信区间不含 0。
4. 外部复用实测表明 profile 无法表达组合安全条件，或通用编排显著降低重复集成成本。
5. 接入具备权威回执与稳定 idempotency key 的外部效果服务后，独立 ledger 与组合推进显示可测量收益。

## 参考

- [RFC-006 — State Interoperability](../rfcs/006-state-interoperability.md)、[RFC-007 — Federated Artifact Recovery Contract](../rfcs/007-federated-recovery-contract.md)、[RFC-008 — Manager Capability and Evidence Protocol](../rfcs/008-manager-capability-and-evidence.md)、[RFC-009 — Version-fenced Dependencies](../rfcs/009-version-fenced-dependencies.md)
- [先行工作审计](prior-art-audit-2026-12-20.md)、[第四轮补充审计](prior-art-audit-2026-12-20-addendum.md)、[标准与生态审计](standards-and-ecosystem-prior-art-2026-12-20.md)
- [v1.0 research workplan](v1.0-workplan.md)
