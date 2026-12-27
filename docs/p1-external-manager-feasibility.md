# P1 外部 manager 原生集成可行性备忘

状态：**决策前可行性备忘；doc-only；不承诺实现；P1 未实现。** 基准：commit `d2d6a74`，2026-12-27。

证据标注：**已核**表示已核对本仓库文件或本机只读环境；**未核/待核**表示仅转述仓库已有上游审计，或仍需在目标环境安装和实测。本文没有独立联网核实上游，也没有安装、下载或运行外部 manager。

## 问题

P1 原文是：“integrate one external workflow or inference manager (Temporal, Flink, CRIU or vLLM) using its native API; no fake adapter counted as production integration”（[v1.0 workplan:8](v1.0-workplan.md#L8)，已核）。本文只回答这些候选的原生接入点、最低验收证据、环境前置条件和当前可行性，不改变该要求，也不实现 adapter。

P3 已选择选项 B：只发布 conformance profile，并冻结 `cst/federation.py` 为参考实现与 oracle（[P3 决策:7](p3-federation-decision.md#L7)）。选项 D 才是 profile 加一个真实 manager 的最小原生 adapter，且须作为独立 P1 工作；取得对照证据前不等于重启 coordinator（[P3 决策:46-48](p3-federation-decision.md#L46)）。P3 重审触发条件 1 还要求至少一个真实生产 manager 通过原生 API 完成 P1，并提供相对直接编排的代码量、故障检出和开销对照（[P3 决策:58-66](p3-federation-decision.md#L58)）。因此，本备忘本身不满足触发条件。

## 候选与证据

### 真实原生集成判据

满足 P1 至少须同时满足以下五条；任一缺失都不能把本地 mock 或协议草案称为生产集成：

1. 调用真实上游发布的原生 API、类、CLI 或插件入口，而不是自写同名 mock、JSON 文件或进程内假状态。
2. CST 的策略、contract 或 evidence 确实由上游进程/引擎加载、执行或消费，并由上游测试、事件历史或原始日志证明。
3. 固定上游版本，保存可证伪的成功与失败证据；能力声明必须与真实语义一致，未知能力视为不支持（[RFC-008:20](../rfcs/008-manager-capability-and-evidence.md#L20)；[RFC-009:9-11](../rfcs/009-version-fenced-dependencies.md#L9)）。
4. CST 只做控制面校验、证据和租约协调，不接管 KV、tensor、进程镜像、事件历史等 manager-owned 数据面（[RFC-008:5](../rfcs/008-manager-capability-and-evidence.md#L5)）。
5. 在同一故障集上与直接编排配对比较集成代码量、故障检出和运行/控制面开销（[RFC-008:41-46](../rfcs/008-manager-capability-and-evidence.md#L41)；[P3 决策:62](p3-federation-decision.md#L62)）。

“最小可验收集成”是：一个真实 manager、一个原生接口、一个最小可复现实验或集成测试，并保留版本 pin、复现命令、原始日志、失败反例和直接编排对照。以下代码量均为**估计、未实测，不是承诺**：vLLM Phase A 策略适配器与契约测试约 150–400 LOC；Temporal worker/client、adapter 与测试约 200–500 LOC；Flink MiniCluster/job 与 savepoint 适配约 300–800 LOC；CRIU 因内核和特权条件无法可靠估计。环境、兼容性和测量成本可能高于代码成本。

| 候选 | 原生接入点与证据 | 环境、依赖、凭据、数据/GPU | 本机 + 现有 CI | 证据级别 |
|---|---|---|---|---|
| vLLM | v0.35.0 out-of-tree `CachePolicy` 经 `cache_policy_module_path`/`CachePolicyFactory` 加载；实现 `get`、`insert`、`remove`、`on_request_finished`、`evict`、`clear` 等。仓库记录 `test_factory.py`、`test_lru.py`、`test_manager.py` 为上游测试锚点（[EXP-020:13-24](../experiments/exp020-vllm/README.md#L13)，[136-148](../experiments/exp020-vllm/README.md#L136)）。 | Phase A 需 vLLM 与 Python 依赖；Phase B 需受支持加速器/驱动；Phase C 需模型/tokenizer revision、轨迹、固定参数与每策略至少 5 次重复（[EXP-020:83-125](../experiments/exp020-vllm/README.md#L83)）。需批准模型/数据下载与 GPU；具体兼容组合待核。 | 不可行：无 vLLM、torch、GPU；CI 无 GPU/服务。仓库明确尚未安装 vLLM、下载模型或运行引擎（[EXP-020:3](../experiments/exp020-vllm/README.md#L3)）。 | 接口审计已核于仓库；上游安装与运行未核。 |
| Temporal | Python SDK 的 workflow/activity/worker/client，真实 server 的事件历史与 replay；外部 I/O 放 Activity（[生态审计:4-11](standards-and-ecosystem-prior-art-2026-12-20.md#L4)）。需把 history/workflow/run 与 CST evidence 显式映射，不能宣称 exactly-once。 | 需 Python SDK 和本地 dev server、自托管 server 或云服务；云端可能需 namespace/API key/mTLS，均待核。本地 server 需二进制或镜像下载；无 GPU/模型要求。 | 不可行：无 SDK/server，且本机无 Docker。若获批下载，四者中最可能先跑通真实 server 进程；但 dev server 不自动等于 P3 所称“真实生产 manager”。 | 语义摘要已核于仓库；版本、API 签名、server 运行未核。 |
| Flink | checkpoint/savepoint、state backend、state handle 与 operator UID；canonical savepoint 可支持部分 backend 切换和演化（[生态审计:13-20](standards-and-ecosystem-prior-art-2026-12-20.md#L13)）。 | 需 JVM、Flink 发行包/MiniCluster；本地集群通常无凭据/GPU，部署条件待核。 | 不可行：本机有 `/usr/bin/java`，但无 Flink；仓库无版本 pin 或 API 审计。CI 还需下载与服务启动。 | 概念已核于仓库；具体发行版/API/运行未核。 |
| CRIU | 原生 `criu check`、`dump`、`restore`；通过 procfs/ptrace 捕获并重建 Linux 进程树和内核资源（[生态审计:22-28](standards-and-ecosystem-prior-art-2026-12-20.md#L22)）。 | 必须是 Linux，并满足内核、ptrace/namespace 和特权条件；可能需要特权容器或自托管 runner。无 GPU/模型要求。 | 硬阻断：本机为 macOS arm64 且无 `criu`；GitHub-hosted runner 的内核/特权是否足够待核。 | 机制摘要已核于仓库；内核与特权实测未核。 |
| RocksDB / EXP-011 模板 | `rocksdict==0.3.29` 调用 RocksDB 原生 Checkpoint，配合独立 binding、子进程、SQLite 条件发布与 TTL lease（[EXP-011:3-10](../experiments/exp011.md#L3)）。 | CI 在 Linux x86_64、Python 3.10≤v<3.13 条件安装（[requirements-dev.txt:3-4](../requirements-dev.txt#L3)）。 | 已有真实原生 API 落地，可作方法学模板；但 RocksDB 是嵌入式存储，不是 P1 列举的 workflow/inference manager，EXP-011 也明确未运行四类外部服务。 | 仓库实现与测试已核；**不算 P1**。 |

vLLM 还存在必须保留的边界：`evict(n, protected)` 数量不足时返回 `None` 且不得改变状态（[EXP-020:28-39](../experiments/exp020-vllm/README.md#L28)）；retention 是 best-effort 优先级，不是 API 强制 pin（[EXP-020:146](../experiments/exp020-vllm/README.md#L146)）；`chunk_id` 是可复用物理槽位（[EXP-020:154](../experiments/exp020-vllm/README.md#L154)）；KVCR/P2P 的 `on_demand` 不回调自定义 policy，首轮只能限定普通单机 CPU offload request-load（[EXP-020:164-174](../experiments/exp020-vllm/README.md#L164)）。自定义接口是实验性的，必须 pin v0.35.0（[EXP-020:129](../experiments/exp020-vllm/README.md#L129)）。这些均只是仓库已有源码审计，未在本机运行验证。

## 环境与依赖

本机只读实测（已核）：Darwin arm64、Python 3.13.12；`jsonschema`、`rfc3339_validator`、`rocksdict`、`temporalio`、`vllm`、`torch`、`criu` 均不可导入；`docker`、`criu`、`nvidia-smi` 均不存在；`/usr/bin/java` 存在。因此当前解释器连基础测试依赖也未就绪，更没有真实 external manager runtime。

CI 已核事实：`.github/workflows/ci.yml` 使用 `ubuntu-latest` 和 Python 3.10/3.12 矩阵（[ci.yml:9-18](../.github/workflows/ci.yml#L9)），仅安装 `requirements-dev.txt` 后运行 unittest（[ci.yml:19-20](../.github/workflows/ci.yml#L19)），之后复现既有实验和示例（[ci.yml:21-51](../.github/workflows/ci.yml#L21)）。依赖只有 `jsonschema`、`rfc3339-validator` 和条件化 `rocksdict`（[requirements-dev.txt:1-4](../requirements-dev.txt#L1)）；没有 manager service、GPU、Docker service 或额外下载步骤。

待核项如下：任务背景中的 Ubuntu 24.04 与实际未 pin 的 `ubuntu-latest` 不一致，须确认 runner 镜像和架构，后者也决定 `rocksdict` 条件是否成立；须实测 vLLM v0.35.0 对 Python 3.10/3.12、torch/CUDA 与目标硬件的可安装性；须核 Temporal SDK/dev server 的版本、下载和 CI 启动方式；须核 Flink 发行版/JVM/MiniCluster 条件；须核 CRIU 所需内核能力与 GitHub-hosted runner 特权。

未来若启动，新增依赖、权限与审批清单为：vLLM 的固定版本及依赖树、GPU/驱动、模型/tokenizer/轨迹下载与算力；Temporal SDK、server 二进制/镜像、可选 namespace/API key/mTLS；Flink JVM、发行包与 CI 资源；CRIU Linux 内核能力、root/ptrace、特权容器或自托管 runner。任何凭据只能走批准的 secret 管理。除 RocksDB 外，这些都会要求修改依赖和/或 CI，与本次 doc-only 范围冲突。

## 可行性判断

**当前全部不可行（P1 实现层面）**；当前只可完成桌面调研与协议设计。

| 条件排序 | 当前判断 | 启动条件与停止点 |
|---|---|---|
| 1. vLLM | 证据最充分，首选；同时 GPU/真实引擎门槛最高。 | 批准固定 v0.35.0、依赖和下载；先过 Phase A 全部契约测试。任一正确性约束失败即停止，不进入性能实验；无受支持硬件则停在 Phase A，不以 CPU 模拟冒充 GPU 实测（[EXP-020:95-101](../experiments/exp020-vllm/README.md#L95)）。 |
| 2. Temporal | 最可能先跑通真实 server 进程，资源门槛最低。 | 先批准 SDK/server，再验证事件历史与 CST evidence 映射；若只能证明 dev server 而无法满足“生产 manager”边界，记录局限并停止 P3 重审主张。 |
| 3. Flink | 条件可行但优先级低，集成和运维成本较高。 | 先完成版本/API 审计和 MiniCluster smoke；若无法形成窄的 state handle/operator UID 映射或对照成本不合算则停止。 |
| 4. CRIU | 当前硬阻断，不推荐首选。 | 只有获批 Linux 特权环境且 `criu check` 通过才继续；否则停止。 |
| 模板：RocksDB | 已落地，但不算 P1。 | 只复用其版本 pin、真实 API、独立证据、失败反例和复现结构，不改变 P1 定义。 |

依据是四个 P1 候选都缺少至少一个不可省略条件：重依赖/二进制下载、真实服务、GPU/驱动或 Linux 特权；workplan 又要求 clean CI、可复现数据、明确 authority model、manager-native compatibility checks 和 measured overhead（[v1.0 workplan:13](v1.0-workplan.md#L13)）。在本次不改代码、依赖和 CI 的约束下，不能产生满足判据的新证据。用 fake adapter 绕过条件会直接违反 P1。

## 建议与下一步

将当前 P1 降级为“外部接口可行性备忘”并 defer 实现；本次不改代码、测试、依赖或 CI。默认不更新 README/docs 索引、P3 决策、EXP-020 状态或 workplan 的 P1 原文，以免暗示 P1 已完成。若维护者要求索引，只能增加明确标注“可行性备忘 / 未实现”的一行。

需用户/运维批准项按优先级为：

1. vLLM：安装固定 v0.35.0 及依赖，批准模型/tokenizer/轨迹下载，提供并确认 GPU/驱动环境；先 Phase A，再 Phase B。
2. Temporal：安装 Python SDK 和真实 dev/self-hosted server，批准二进制/镜像及 CI 服务启动；先做最小 workflow/activity 与 evidence 映射。
3. Flink/CRIU：分别为发行包/JVM 资源、Linux 特权/内核/自托管 runner 另行审批；当前不启动。

未来启动顺序是：冻结版本与直接编排 baseline → 运行最小原生 smoke 和失败反例 → 保存上游日志/evidence → 在相同故障集测三项 P3 对照 → 仅在边界和结果可复现时讨论重审。三项对照分别是：adapter/coordinator 与直接编排的集成代码量；同一故障集中的新增检出、漏检和误拒；配对的运行时间、P50/P95/P99 及元数据/控制面开销。完成“能加载”并不满足触发条件 1；P3 其余四条触发器独立存在（[P3 决策:63-66](p3-federation-decision.md#L63)），完成最小原生集成本身不足以重开 coordinator，且 EXP-022 PASS 明确“不构成重开 P3 理由”（[EXP-022:29](../experiments/exp022/README.md#L29)）。缺任一对照、版本无法固定、结果不可复现、或 CST 没有可测新增检出时，停止并记录负结果。

## 风险与停止

在真实集成完成前，不得声称“已接入”或“P1 完成”；不得声称跨库原子、分布式一致性、exactly-once、生产就绪、吞吐或 P99 收益；不得把 conformance profile 说成标准（[P3 决策:35](p3-federation-decision.md#L35)）；缺少直接编排对照时不得宣称维护或安全收益；不得暗示 vLLM、Temporal、Flink、CRIU 或其他外部项目采用或认可 CST；不得把 EXP-011/EXP-022 当作 P1 完成；不得用 mock 冒充原生加载；不得把“未来可做”写成“已经做”。EXP-020 候选模型仍是未冻结的设计草案，不是实验协议，不得据此报告收益（[candidate-model:3](../experiments/exp020/candidate-model.md#L3)）。

停止条件包括：无法调用真实上游入口；无法固定版本或保留原始证据；上游 contract 测试失败；缺少所需硬件、服务、权限或下载许可；真实语义无法映射而只能伪造能力；无法构造直接编排对照；或成本/故障检出没有支持继续的证据。负结果应保留，不可通过放宽口径改写为成功。

现有文档不一致或易误读点必须显式保留：

- workplan 的 P1 是未来要求，单独阅读容易被误读成已完成；其原文仍在 [v1.0 workplan:8](v1.0-workplan.md#L8)。
- 主 [README 发现段:7-25](../README.md#L7)与[实验索引入口:88](../README.md#L88)均未列 EXP-020；只有 [experiments/README:19](../experiments/README.md#L19)正确标注其为“事前协议与未冻结模型草案；尚未运行引擎实验”，且 [EXP-020:180](../experiments/exp020-vllm/README.md#L180)明确尚不证明 CST 比 LRU/ARC 更优。
- P3 触发条件 1 尚未被 EXP-022 满足；EXP-022 只覆盖受控时间戳、真实本地进程和单 SQLite 事务域，并明确“不足以重启 P3”（[EXP-022:26-29](../experiments/exp022/README.md#L26)）。
- CI 只能据仓库称为 `ubuntu-latest`，不能称已固定 Ubuntu 24.04（[ci.yml:10](../.github/workflows/ci.yml#L10)）。
- vLLM `CachePolicy` 是实验性接口；v0.35.0 的安装、兼容性和真实运行均未核，不得把源码审计等同实测（[EXP-020:129](../experiments/exp020-vllm/README.md#L129)）。

## 参考

仓库依据（均已核）：[v1.0 workplan:8,13](v1.0-workplan.md#L8)；[P3 决策:7,29,46-48,56,58-66](p3-federation-decision.md#L7)；[RFC-008:5,20,41-46](../rfcs/008-manager-capability-and-evidence.md#L5)；[RFC-009:9-11](../rfcs/009-version-fenced-dependencies.md#L9)；[EXP-011:3,37-45](../experiments/exp011.md#L3)；[EXP-020 vLLM:3,13-24,83-148,154,164-180](../experiments/exp020-vllm/README.md#L3)；[EXP-022:26-29](../experiments/exp022/README.md#L26)；[生态审计:4-28,37-52](standards-and-ecosystem-prior-art-2026-12-20.md#L4)；[CI:9-51](../.github/workflows/ci.yml#L9)；[开发依赖:1-4](../requirements-dev.txt#L1)。

上游链接来自仓库已有审计，本文**未独立联网核实**：[vLLM CachePolicy](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/v1/kv_offload/cpu/policies/base.py)、[CachePolicyFactory](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/v1/kv_offload/cpu/policies/factory.py)、[Temporal durable execution](https://docs.temporal.io/durable-execution)、[Flink checkpoints 与 savepoints](https://nightlies.apache.org/flink/flink-docs-stable/docs/ops/state/checkpoints_vs_savepoints/)、[CRIU checkpoint/restore](https://criu.org/Checkpoint/Restore)、[RocksDB Checkpoints](https://github.com/meta/rocksdb/wiki/Checkpoints)。
