# EXP-020 · vLLM 原生 KV Offload 策略接口验证

**状态：事前协议 / 尚未运行 vLLM 实际引擎实验。** 本文先冻结接入边界、正确性约束、对照组和测量口径。没有安装 vLLM、没有下载模型、没有运行上游仓库代码，也没有把模拟结果称为引擎实测。

## 0. 研究问题

能否不 fork vLLM、不接管它的 KV Cache Manager，仅通过其 out-of-tree `CachePolicy` 插件接口，把 CST 的状态价值决策接入真实推理服务的 CPU KV offload 层，并在保持引用计数、异步传输和 retention lease 语义的前提下，降低完整请求路径成本？

本实验只研究 **CPU offload tier 的 chunk 淘汰决策**。不把它扩大成通用 KV 传输、跨节点调度或 OS 内核接口，也不宣称 CST 替代 vLLM 的 Cache Manager。

## 1. 为什么选择原生 CachePolicy，而不是重写 Connector

vLLM v0.35.0 已提供 out-of-tree `CachePolicy`：可通过 `cache_policy_module_path` 加载自定义策略，无需 fork 或修改 vLLM。工厂类 `CachePolicyFactory` 会在内置策略查找失败后，从模块路径加载指定类。

- [v0.35.0 CachePolicy 基类](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/v1/kv_offload/cpu/policies/base.py)
- [v0.35.0 CachePolicyFactory](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/v1/kv_offload/cpu/policies/factory.py)
- [v0.35.0 LRU 实现](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/v1/kv_offload/cpu/policies/lru.py)
- [v0.35.0 ARC 实现](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/v1/kv_offload/cpu/policies/arc.py)

基类要求策略实现 `get`、`insert`、`remove`、`on_request_finished`、`evict`、`clear`。此外提供 `on_store_miss`、`on_request_access`、`on_retention_changed`、`mark_evictable`、`mark_non_evictable` 等生命周期回调。

`ChunkStatus` 暴露以下状态：`ref_cnt`、`lease_cnt`、`chunk_id`、`ready_time`、`last_demand_time`、`ever_used`。其中 `ref_cnt=-1` 表示尚不可读；`ref_cnt=0` 表示当前没有传输引用；`lease_cnt>0` 表示存在 retention lease。

这给 CST 一个很窄、可验证的落点：只决定**哪些已可淘汰的块先被淘汰**，不碰数据内容、传输正确性、GPU buffer 分配或请求调度。

## 2. 必须遵守的运行时契约

| 接口 / 状态 | vLLM 契约 | CST 适配器必须满足 |
|---|---|---|
| `evict(n, protected)` | 精确淘汰 n 个；无法满足时返回 None；返回 None 时不得改变任何策略状态 | 原子选择；绝不淘汰 protected；只从已标记可淘汰集合选择 |
| `mark_evictable` | 引用计数变为 0 时回调 | 加入候选索引，不推断数据一定有效 |
| `mark_non_evictable` | 引用计数从 0 增加时回调 | 立即从候选索引移除 |
| `ChunkStatus.is_ready` | ref_cnt >= 0 才可读 | 不把未就绪块当作可复用状态 |
| `on_request_finished` | 请求完成时按 prefix 顺序提交一次访问；区分 insertion-only 与 reused keys | 新写入不伪装成命中；只把真实复用计入需求历史 |
| retention 回调 | 首个 lease 建立或最后一个 lease 释放时回调 | 独立维护 retained / unretained 候选；对齐内置策略的优先级与回退行为 |
| `remove` | 清理失败 store 的条目 | 删除索引和预测状态，防止失败产物继续参与决策 |
| `clear` | 清除所有块和策略自适应状态 | 清空所有预测、索引、历史与计数，不能留下旧代次状态 |

特别约束：内置 LRU / ARC 优先淘汰未 retained 的候选，只有数量不足时才回退到 retained 候选。retention 是“优先保留”而不是绝对 pin；适配器必须复现这一语义，不能自行把 lease 变成永久不可淘汰，也不能绕过 vLLM 的引用计数保护。

## 3. 接入架构与职责边界

```text
vLLM Scheduler / Cache Manager
        |
        | 现有回调：insert / request access / ref-count / retention
        v
CST CachePolicy (out-of-tree plugin)
        |
        | 只返回淘汰候选，不读写 KV payload
        v
vLLM OffloadingConnector / CPU tier
        |
        +---- CPU primary tier
        |
        +---- optional FS secondary tier
```

不在本轮做的事情：

- 不 fork vLLM，不修改其调度器、Cache Manager、Connector 或 CUDA / HIP kernel。
- 不在 CST 策略里自行复制 KV 数据或管理 DMA。
- 不把 vLLM 的 block hash 当作跨模型、跨 tokenizer 或跨租户的授权证明。
- 不把缓存淘汰策略等同于 checkpoint 恢复、跨节点一致性或 exactly-once 外部副作用。

## 4. 真实引擎数据回放路径

vLLM v0.35.0 的 `timed_trace` 数据集可以直接消费 JSONL：

`{timestamp, input_length, output_length, hash_ids}`

`TimedTrace` 会把每个 hash id 展开为进程内 memoized token chunk，使相同 hash 产生相同 token 序列，从而保留前缀共享结构；并支持按原始 timestamp 进行 self-timed 请求回放。

- [v0.35.0 TimedTrace 实现](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/benchmarks/datasets/datasets.py)
- [v0.35.0 bench serve 参数](https://docs.vllm.ai/en/v0.35.0/cli/bench/serve/)

这意味着 EXP-014D 的百炼轨迹可以作为真实 vLLM 引擎的请求到达和前缀共享输入，而不只是离线模拟。百炼轨迹的 hash chunk size 是 16；Mooncake 的公开轨迹需要按其原始 chunk size 配置，不能混用。

**可重复性风险：** v0.35.0 的 token 展开代码用 Python `hash(key)` 生成随机种子。跨进程比较必须固定 `PYTHONHASHSEED`，并记录 Python 版本、tokenizer 身份、模型 revision、vLLM tag、数据文件 SHA-256 和所有 benchmark 参数；否则不同服务进程可能为相同 hash id 生成不同 token 内容。必须先做跨进程 token 展开一致性测试，再允许正式跑分。

## 5. 实验阶段

### Phase A — 接口与语义一致性

先完成 v0.35.0 源码级接口审计和独立契约测试，不启动模型：

1. 原子淘汰：候选数不足时返回 None，且策略索引、分数、ghost/history 全部不变。
2. 引用保护：所有 protected / ref_cnt 非零 / 未就绪块均不能被淘汰。
3. lease 转换：0→1、1→0 变化后，候选索引和淘汰优先级一致。
4. 失败写入：remove 后不再留下可命中、可淘汰或可训练的幽灵条目。
5. 请求语义：插入不算复用；同一请求只计一次访问；多 KV group 顺序一致。
6. reset：clear 后旧历史、旧请求上下文和旧 generation 均不能影响新状态。
7. 并发请求：请求访问、完成、pin/unpin、store failure 交错时不丢候选、不重复淘汰、不破坏 prefix 顺序。

Phase A 任一正确性约束失败，不进入性能实验。

### Phase B — 真实引擎接入

以 vLLM v0.35.0 为固定版本，先在单机、单 KV cache group、固定 block size、单模型和单 offload tier 下验证 out-of-tree policy 装载和运行时回调。实际环境必须具备 vLLM offloading 支持的加速器与驱动组合；没有合适硬件时，停在 Phase A，不用 CPU 模拟冒充 GPU offload 实测。

先使用 CPU primary tier；只有单层行为正确后，才增加 FS secondary tier。vLLM 文档指出，Tiering 的 secondary tier 经 CPU primary 中转；当前多节点 worker 的 secondary tiers 有明确限制，不能把单机结果外推为多节点能力。

### Phase C — 预注册对照实验

对照组固定为：

1. LRU：vLLM 内置最近最少使用。
2. ARC：vLLM 内置自适应替换缓存。
3. CST：out-of-tree 自定义 CachePolicy。

每个策略使用相同的 vLLM 版本、模型与 tokenizer revision、GPU、CPU offload 容量、block size、并发上限、请求到达时间、输入输出长度、trace 文件和随机种子。每个策略至少 5 次独立重复，执行顺序随机化；保留每次原始结果，不只保留平均值。

首批负载：四类百炼轨迹（对话、API、深度推理、代码生成）和 Mooncake 对话 / 工具型轨迹。每条轨迹保留原始 SHA-256；不得将同一轨迹的相邻时间窗口误当作独立样本。按时间顺序切分校准段与留出段，决策只能使用当前时刻之前可观测的信息。策略公式、平滑参数、观察窗口和停止规则必须在留出段运行前单独冻结。

### Phase D — 指标与通过判据

**主指标：** 在相同请求集合上，按实测成本换算的总成本 / 1,000 输入 token。成本必须拆分为 GPU 重新 prefill、CPU / secondary-tier 读取、写入、传输、排队、策略自身 CPU 时间和额外元数据驻留；不能继续使用 EXP-014D 的人为写价 3 作为真实硬件成本。

**服务指标：** TTFT P50/P95/P99、TPOT、ITL、E2E latency、吞吐、队列时延、GPU 利用率、CPU 利用率、offload hit / miss、读写字节、读写时延、backpressure。

**状态指标：** time-to-first-demand、idle-before-evict、chunk lifetime、ever-used eviction、retained eviction、failed / partial store、load error、reset / invalidation。各 tier 命中率必须按“到达该 tier 的查询数”计算，不能把不同层级的条件命中率直接相加。

**元数据预算：** CST 策略额外 RSS 不得超过 CPU tier 容量的 1%；超过则判定该策略未满足部署约束。

**成功门槛：** 先要求 Phase A 所有正确性测试 100% 通过；再要求留出集聚合总成本相对 LRU 和 ARC 均至少降低 5%，任一负载类别成本回退不超过 2%，TTFT P99 回退不超过 2%，吞吐回退不超过 2%。五次重复的配对置信区间必须支持主指标改善。否则记录失败或不确定，不调整阈值后重算本轮结论。

## 6. 现阶段已经识别的限制与风险

1. **自定义 CachePolicy 是实验性扩展接口。** vLLM 文档明确提示接口可能变化。必须 pin v0.35.0，不能把 latest preview API 当作稳定承诺。
2. **淘汰策略不等于状态治理。** 它不能判断模型版本、租户权限、KV layout 是否语义兼容，也不提供外部副作用的 exactly-once。
3. **物理成本需要实测。** `ChunkStatus` 给出 chunk_id 与生命周期时间，但没有把每个块的真实字节数、每次迁移的端到端代价直接交给策略。首轮固定 block size、单 group，成本通过独立测量校准。
4. **可观测性是有条件且不完整的。** v0.35.0 的 `self_describing_kv_events` 是 opt-in；Tiering 的 CPU promotion 只有在本地请求先观察到 primary-tier HIT 时才保证 self-describing，pending-removal / re-promotion race、外部 promotion 仍可能产生 placeholder。FS / object-store secondary tier 文档只承诺 BlockStored 事件。不能只靠 KV event stream 重建跨 tier 的完整状态生命周期；消费者必须处理未知 hash 的 removal，并对 chunk mode 的重叠块引用计数。
5. **多层访问有条件分母，生命周期指标也有采样边界。** Tiering 的后层查询只统计未命中前层的请求；必须逐层报告 queries、hits、bytes、time。vLLM 的 chunk lifetime / idle-before-evict 等指标只在 capacity eviction 时记录；failed / partial store 与 cache reset 不会形成同样的生命周期记录，因此需用独立故障轨迹补齐。
6. **缓存正确性优先于策略收益。** 对任何 load failure、代次不匹配、未完成 store 或 reset 后旧结果，必须沿用 vLLM 自身错误恢复路径；CST 不得“猜测命中”。

## 7. vLLM v0.35.0 上游测试覆盖审计

已只读检查固定 tag 下的测试文件和测试名称；没有运行这些测试。

| 上游测试文件 | 已覆盖内容 | CST 适配器仍需补充 |
|---|---|---|
| [test_factory.py](https://github.com/vllm-project/vllm/blob/v0.35.0/tests/v1/kv_offload/cpu/policies/test_factory.py) | 注册、动态模块路径加载、manager 实例化；明确展示外部策略可以忽略 retention | 验证 CST 模块在独立 server worker 进程可加载；导入失败必须明确报错 |
| [test_lru.py](https://github.com/vllm-project/vllm/blob/v0.35.0/tests/v1/kv_offload/cpu/policies/test_lru.py) | 24 个随机种子，对照旧 heap reference，逐操作比较淘汰结果与内部状态；包含 pin、lease、请求顺序和 reset | 将相同操作流用于 CST 与独立参考模型，增加失败写入和不完整候选反例 |
| [test_manager.py](https://github.com/vllm-project/vllm/blob/v0.35.0/tests/v1/kv_offload/cpu/test_manager.py) | retention 优先级、全 retained 时的回退、淘汰原子性、重复 pin、请求结束顺序、旧完成事件、跨 KV group 顺序、unfinished prefix、ARC ghost 命中、reset 后旧请求等 | 为 CST 的候选索引、预测状态、并发交错和清理后 generation 增加相同强度的反例 |

**重要发现：** 上游 `test_factory.py` 中的 `test_external_policy_can_ignore_retention` 明确证明，外部 CachePolicy 可以选择不实现 retention 优先级。这不是 API 强制约束。CST 本轮主动选择与内置 LRU / ARC 一致的 best-effort 语义：先淘汰未 retained 块，候选不足时才回退 retained 块；不能把这个策略选择误写成 vLLM 对所有插件的硬性保证。

固定 tag 的 `tests/v1/kv_offload/cpu/policies/` 目录只包含 `test_factory.py` 和 `test_lru.py`，没有独立 `test_arc.py`。ARC 的关键行为由 `test_manager.py` 中的参数化及专门测试覆盖。后续 CST 对照必须以实际测试函数为准，不以文件名推断覆盖范围。

## 8. CPUOffloadingManager 源码审计：实现策略时不可忽略的细节

固定 v0.35.0 的 `cpu/manager.py` 后，发现几个直接影响 CST 适配器设计的事实：

1. **chunk_id 是有界物理槽位，不是永久对象 ID。** 新槽位按 `0..num_chunks-1` 分配；淘汰或失败 store 后槽位进入 free list，后续会分配给另一个 key。因此 per-key 历史不能只按 `chunk_id` 永久累积，否则会把旧 key 的热度继承给新 key。
2. **可以用槽位数组把额外元数据限制在 O(cache_capacity)。** 适配器可按 `chunk_id` 存储有限状态，并在每次 `insert` 时重置该槽位的统计；`remove` / `clear` 同步清理。建议用紧凑数组或 packed struct，而不是为每个历史 key 保留无界 Python dict。该设计仍需测量实际 RSS，不能只用理论字段大小替代。
3. **访问观测与请求提交是两个阶段。** `on_request_access` 在请求进行中观察新出现的 key；`on_request_finished` 在请求所有 prepare_store 完成后按 KV group 和 token position 归并提交。请求可能分批执行；不能把每次 batch 观察都当作一次独立命中。
4. **内部搬运不等于外部复用。** manager 会从 `reused_keys` 中排除本请求刚插入的 key，避免 tiering cascade 等内部传输被算成第二次缓存命中。CST 的训练标签必须遵循 `reused_keys` / `insertion_only_keys`，不能只按回调次数计频。
5. **prepare_store 会把原始输入 keys 全部传给 protected。** 即使某些 key 已经驻留，也必须避免在同一次 prepare_store 中将其淘汰。自定义 `evict` 不能只保护 ref_cnt 非零的 key。
6. **失败 store 会走 remove + free-slot；reset 会清空策略并增加 generation。** 旧请求上下文的完成事件会由 manager 的 generation 检查拒绝；CST 自身的槽位统计和请求状态也必须防止旧代次污染。
7. **mark_evictable / mark_non_evictable 的顺序由 manager 控制。** load 开始时 0→1 先调用 mark_non_evictable；load 完成后 1→0 调用 mark_evictable；store 完成时 -1→0 也调用 mark_evictable。策略不能把“已分配”误判为“可读”或“可淘汰”。

这使 Phase A 的测试顺序更明确：先做槽位复用和 generation 污染反例，再做并发请求的 prefix 顺序、失败 store、retention 和原子淘汰。只有这些通过，才值得实现价值评分。

## 9. 需求事件覆盖审计：自定义策略看不到所有 demand

进一步追踪 v0.35.0 的调用链，发现一个影响模型选择的关键边界：

- 普通 CPU cache load 路径在 `_prepare_load` 中调用 `_mark_demand`，随后通过 `_record_request_cache_access` 调用 `CachePolicy.on_request_access`。
- 但 manager 还暴露独立的 `on_demand(keys, at)` 路径，只更新 `ChunkStatus.ever_used / last_demand_time`，**不会回调 CachePolicy**。
- 该路径被 KVCR pin request 和 P2P session demand 使用。也就是说，外部 peer / KVCR 需求可以更新 ChunkStatus，却不会进入自定义策略的逐次访问计数。

因此，out-of-tree CachePolicy 不能假设 `on_request_access` 是所有 demand 的完整事件流。第一阶段必须明确限定为普通单机 CPU offload request load；不能把结果外推到 KVCR / P2P / 跨节点需求。模型可直接读取 `ever_used` 与 `last_demand_time`，但若要用完整访问次数或间隔分布，则需要上游增加 `CachePolicy.on_demand` 回调，或在独立的 manager adapter 中显式转发该事件。不能通过 monkey patch 或私有字段旁路来假装接口完整。

源码锚点：[CPU manager 的 on_demand](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/v1/kv_offload/cpu/manager.py)、[Tiering manager 转发](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/v1/kv_offload/tiering/manager.py)、[KVCR pin demand](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/v1/kv_offload/tiering/kvcr/manager.py)、[P2P session demand](https://github.com/vllm-project/vllm/blob/v0.35.0/vllm/v1/kv_offload/tiering/p2p/session/server.py)。

## 10. 本阶段结论

vLLM v0.35.0 已提供一个足够窄的原生接入点，允许 CST 在不 fork 推理引擎的情况下替换 CPU KV offload 的淘汰策略。更重要的是，`ChunkStatus` 已显式暴露 readiness、传输引用、retention lease、首次可读时间、最近需求时间和是否曾被需求等状态变量；这为验证“状态价值决策是否能进入真实引擎生命周期”提供了实际接口。

但这**尚不证明 CST 比 LRU / ARC 更优**。本 PR 只冻结接口审计和后续实验协议；Phase A 的独立契约测试和 Phase B 的真实引擎接入完成之前，不报告性能结论，不提交上游 vLLM PR。
