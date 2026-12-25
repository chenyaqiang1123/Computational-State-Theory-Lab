# EXP-020 · CST 候选淘汰价值模型（未冻结）

**定位：设计草案，不是实验协议，不得据此报告收益。** 只有在 vLLM v0.35.0 Phase A 正确性契约完成、实际可观测字段确认后，才选择其中一个模型并冻结参数。

## 1. 从资源约束推导决策

CPU offload 容量是有限的。一次淘汰不是单纯判断“哪个块最久没用”，而是在容量约束下选择哪些状态值得继续驻留。

对每个可淘汰 chunk (i)，定义：

- (B_i)：物理占用字节数。
- (H)：决策预测窗口。
- (N_i(H))：未来窗口内可能发生的有效 demand 次数。
- (C^{prefill}_i)：没有可复用状态时重新 prefill 的关键路径成本。
- (C^{load}_i)：从 CPU tier 恢复该状态的关键路径成本，必须扣除与计算重叠的部分。
- (R_i)：状态失效、版本不兼容或身份不匹配风险；合法性不满足时直接禁止复用，不做软惩罚。

单个状态在窗口内的预期净收益：

[
V_i(H)=E[N_i(H)]cdot(C^{prefill}_i-C^{load}_i)
]

在容量 (C) 下，理想保留问题为：

[
max_{x_iin{0,1}}sum_i x_iV_i(H)
quad	ext{s.t.}quad
sum_i x_iB_ile C
]

当所有 chunk 大小相同时，按 (V_i) 排序即可；大小不同时，这是 0-1 背包问题，按 (V_i/B_i) 排序只是启发式，不是一般情况下的最优解。首轮 vLLM 集成固定单 KV group 和 block size，先避免把容量模型和策略模型混在一起。

## 2. 真正难的是预测未来 demand，而不是排序

vLLM 的 `ChunkStatus` 提供 `ready_time`、`last_demand_time`、`ever_used`，但不提供完整访问次数。普通请求 load 可通过 `on_request_access` / `on_request_finished` 观察；KVCR / P2P 的独立 `on_demand` 不会回调 CachePolicy。因此第一阶段只能研究普通单机 request-load 路径。

候选预测器：

### A. Gamma-Poisson 先验基线

若某个 chunk 在驻留时长 (T_i) 内观察到 (n_i) 次 demand，假设 demand 到达率 (lambda_i) 服从 Gamma 先验：

[
lambda_isimoperatorname{Gamma}(alpha,eta)
]

则后验均值为：

[
E[lambda_imid n_i,T_i]=rac{alpha+n_i}{eta+T_i}
]

未来窗口内期望 demand 数：

[
E[N_i(H)]=Hrac{alpha+n_i}{eta+T_i}
]

优点是简单、可解释、容易做在线更新；缺点是 Poisson 平稳到达假设对突发、会话型和工作集切换负载可能不成立。它应作为可证伪的简单基线，而不是默认正确的模型。

### B. 带右删失的更新间隔 / 生存模型

每个 chunk 的“下一次 demand 等待时间”在容量淘汰时被右删失：被淘汰并不代表未来永不再访问，只代表当前驻留结束。若把淘汰当成“永不复用”，会系统性低估长尾状态价值。

可按 demand 间隔、最近空闲时长、驻留年龄、已复用次数分桶，使用历史完整驻留与右删失样本估计未来窗口内的复用概率。策略需在 `evict` 时记录容量淘汰，在 `remove` 失败写入和 `clear` reset 时不能伪造自然寿命结束。

该模型更符合 CST 的生命周期观点，但数据结构、冷启动、跨负载校准和估计方差更复杂。先验证简单模型，再决定是否值得引入。

## 3. 评分必须使用“未被重叠隐藏的成本”

`C^{load}` 不能直接等于 CPU→GPU 传输总时长。若传输与计算重叠，只有未被隐藏、实际延长关键路径的部分才是用户可感知成本。类似地，`C^{prefill}` 不能直接用理论 FLOPs 代替实际调度下的增量 TTFT。

因此至少要分别记录：

- GPU 重新 prefill 的增量时间 / 算力占用；
- CPU→GPU 实际传输时间；
- 与 prefill / decode 重叠的传输时间；
- 传输未被隐藏、延长 TTFT 的时间；
- 并发和队列压力下的 P95 / P99 变化。

若这些量不能在同一实验环境下测得，则只能报告块命中和字节统计，不得声称总成本下降。

## 4. 有效性是硬门槛，不是收益项

模型版本、KV layout、tokenizer、租户域、权限、数据完整性、generation / lease 状态必须先满足复用条件。任何一项不满足，状态不进入候选集合；不能用高预测收益抵消错误复用风险。

Retention lease 按 vLLM 内置语义处理：优先淘汰未 retained 块，只有数量不足才回退 retained 块。它不是身份授权，也不是永久 pin。

## 5. 元数据预算设计

vLLM 的 `chunk_id` 是 `0..num_chunks-1` 的物理槽位索引，淘汰或失败 store 后会进入 free list 并被其他 key 复用。因此 per-key 统计不能永久挂在 chunk_id 上。

优先考虑按物理槽位维护有界数组：

- 每个槽位保存当前 owner / generation；
- demand 计数和上一次已观测 demand 时间；
- 可选的平均间隔或生存分桶状态；
- 每次 insert 重置该槽位；
- remove / clear 同步清理；
- 不保留无界 key 历史。

`ChunkStatus` 已有 `ready_time`、`last_demand_time` 和 `ever_used`，避免重复存储。额外 RSS 必须实测，并受 EXP-020 预设的 CPU tier 容量 1% 上限约束。

## 6. 候选模型选择顺序

1. 先用 Gamma-Poisson 作为最小可解释候选，与 LRU、ARC、简单频次和 GDSF 类成本基线比较。
2. 若突发 / 长尾场景下预测残差明显偏斜，再评估右删失生存模型。
3. 若模型无法稳定优于简单时间间隔规则，保留负结果，不继续增加模型复杂度。
4. 若完整成本没有改善，即使命中率上升也不判定成功。

本草案不固定 (alpha,eta,H)、成本单位、负载分桶或预测阈值；这些必须在 Phase A 后基于独立校准数据预先冻结，不能用留出集调参。
