# CST Lab — Computational State Theory / 计算状态理论实验室

**研究计算状态何时应保留、压缩、移动或重新计算，并用可运行代码与反例验证。** 主线为持续研究版本，使用 Python 3.10+。完整测试依赖见 requirements-dev.txt。

运行状态说明“算到哪里”，任务轨迹记录“怎样到达”。本项目把状态的语义合法性、表示、位置、重建方式与外部效果的确认边界一起纳入研究。学术线明确模型、先行研究和可证伪假设；工程线先交付单进程参考实现和真实转换测量，再接入实际框架。

## 最新实验发现

[EXP-016 · 状态价值预测](experiments/exp016/README.md) 用 767 个智能体会话做合成调度，另回放百炼与 Mooncake 六条历史轨迹。在 `p=0.549, B=8, 16` 并发的主场条件下，预测均方误差下降 10.07%，含预算预留的策略仍比短间隔规则多花 1.58%；`p=10` 时该比较反转为少花 0.26%。逐窗核对发现，选块损失超过提前修复带来的节省。[训练、推理和智能体的研究启示](docs/exp015-016-research.md) 区分运行复用价值和轨迹证据价值。

[EXP-015 · 物理成本](experiments/exp015/README.md) 保留直接读写与内存文件系统九轮测量。固定开销项降低留出误差，但内存路径出现负截距。压缩选择正确 3/4，两项严格判据都未通过。测得的写读比只用于条件回放。

[DeepSeek 3FS #507 回复](https://github.com/deepseek-ai/3FS/issues/507#issuecomment-7898857581)确认 V4.1-Flash 的单片逻辑载荷略大于 28 KiB，按 4 KiB 对齐后占 32 KiB。六片合计分配 192 KiB。见[名义值与物理分配的差异](experiments/exp014a/README.md)及[上游问题跟进](experiments/exp014c/upstream.md)。

[EXP-014D · 百炼四种负载的修复检验](experiments/exp014d/README.md) 用 267,520 次测试请求模拟可解码块的读写取舍。逐窗更新在三类负载上优于固定等待，但对比相邻命中间隔不超过 8 批就修的规则，仅在代码生成上低 1.85%。两项跨负载检验均未通过。[Qwen Code 诊断缺陷验证](experiments/exp014c/observation.md) 给出了修补前后的服务测试结果。

[EXP-014C · 等待与修复](experiments/exp014c/README.md) 的对话回归样本中，修后未再读次数从 349 降至 58，额外成本下降 4.97%。合成留出集没能区分新旧策略，未通过推广判据。[九家项目的证据核验](experiments/exp014c/evidence.md) 区分就绪、复用、计费和实际等待时间。

[EXP-014B · 何时值得修复可解码的 KV 缓存块](experiments/exp014b/README.md) 回放 Mooncake 的 35,639 个真实请求并注入模拟故障。主场景下，相对累计命中 8 次再修复，CST 在对话上多花 2.65%，在工具型智能体上少花 1.39%。仅 CST 修复的对话块中，88.5% 在驱逐或段末前没有再读。当前策略未通过预设判据。

[EXP-014A · 核对 DeepSeek 3FS 论文与实践](experiments/exp014a/README.md) 复算图 7、图 8 和输入计费示例。公开曲线中，昨日同期命中率预测优于仅用保留时长的预测。另一个合成反例表明，在按读取机会修复的策略下，即使平均复用次数相同，修复净收益也可能一正一负。

[EXP-009 与 EXP-010](experiments/exp009.md) 比较手写编排和 CST 协调器。25 个应拒绝场景中，只做局部检查漏掉 16 个，只校验计划所声明的内容漏掉 2 个。给出独立工作流要求后，手写编排和 CST 都拦住了这 25 个。两者都漏掉了额外两个反例，分别是末次检查后失效和业务内容错配。3,000 条本地计时未证实 CST 的时延优势。当前保留协调器作为研究对照；[P3 决策](docs/p3-federation-decision.md)仅发布 conformance profile，并将 `cst/federation.py` 冻结为参考 oracle。

[EXP-011](experiments/exp011.md) 接入 RocksDB 原生检查点。独立清单拦住了相同版本和序列号下的内容错配。恢复后授权被撤销或操作转入待补偿时，消费端阻止了本地结果提交。异常退出后观察到的一份残留读取租约，在到期后由下一次申请清理。

## 这一版可以运行什么

| 能力 | 已实现行为 | 入口 |
|---|---|---|
| 跨管理器恢复 | 文件与 SQLite 状态、独立操作回执、按代次校验和故障注入；参考实现，非生产协调器 | [协调器](cst/federation.py)、[复现实验](experiments/exp009.md) |
| 状态转换 | RAM（内存）、原始文件、zlib 无损压缩文件、确定性重建配方之间转换 | [tiered.py](csm/tiered.py)、[接口说明](docs/engine-v0.3.md) |
| 状态合法性 | 版本/租户/依赖/有效期检查；借用保护；损坏和不一致重建拒绝 | [RFC-004](rfcs/004-state-transitions.md) |
| 任务轨迹 | 事务性意图与回执、幂等冲突检查、未确认效果阻止检查点 | [trajectory.py](csm/trajectory.py)、[RFC-005](rfcs/005-state-and-trajectory.md) |
| 联合演示 | 状态往返、日志重新打开、结果待核对、确认后绑定独立文件与检查点 | [state_lifecycle.py](examples/state_lifecycle.py) |
| 策略比较 | 6 种负载 × 12 个种子 × 9 个策略，保存 648 条原始记录 | [EXP-002R](experiments/exp002-robustness.md) |
| 实际转换测量 | 384 个 CPU/文件接口样本，分别计转换、恢复和载荷大小 | [EXP-003](experiments/exp003.md) |

## 快速运行

在仓库根目录安装测试依赖后运行以下命令。

```bash
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
python examples/state_lifecycle.py
python experiments/exp003.py --smoke
```

联合演示全部在本地使用明确标注的模拟回执，外部调用次数为 0。默认清理演示产物；需要检查独立载荷与数据库时，可用 `python examples/state_lifecycle.py --work-dir /path/to/demo-parent`，程序只创建新的私有子目录。

复现策略摘要：

```bash
python experiments/exp002_robustness.py > /tmp/cst-exp002r.json
python experiments/check_results.py experiments/exp002-robustness-results.json /tmp/cst-exp002r.json
```

完整实测可执行 `python experiments/exp003.py --write`，或用 `--work-dir` 指定待测卷。`--write` 会替换仓库内本实验的当前测量文件。毫秒数随环境变化，不作为固定快照的通过条件。

[CI（持续集成）](https://github.com/chenyaqiang1123/Computational-State-Theory-Lab/actions/workflows/ci.yml) 在 Python 3.10/3.12 上执行测试，逐项复现 EXP-001、EXP-002、准入消融、EXP-002R 摘要与原始记录，并运行 EXP-003 小规模正确性检查和联合演示。是否通过以对应提交的 Actions（自动化运行）结果为准。

## 结果怎样改变了研究方向

[EXP-017 至 019 · 状态排序与证据保留](experiments/exp017_019/README.md) 回放 500 个配对任务的 1,000 份公开智能体轨迹。在每会话 32 KiB 的容量模型中，保留完整文本恢复点再按需分配回执索引，证据覆盖率分别提高 6.02 和 11.93 个百分点，可复用整块各损失 0.87% 和 1.06%。同刻加权排序与专门保留返回码转换的策略均未通过跨组检验。

EXP-002R 中，当前价值评分在均匀异质负载上的模拟成本约为 LRU（最近最少使用）的 **0.539 倍**，在整体热点切换上却是 **2.137 倍**，短突发工作集上是 **3.384 倍**。因此它不能成为未经校准的默认策略。成本、大小、频率与老化的组合也已有 GDS/GDSF 等先行研究，不能据此宣称算法原创。

EXP-003 的 1 MiB 不易压缩数据，压缩后为 **1,048,902 字节**，比原始多 326 字节；周期性数据则能大幅压缩。较便宜状态的重算也可能比保存再恢复更低成本。转换路径应由语义与实际代价决定。

**EXP-003 实测文件系统是 tmpfs（内存文件系统）**，文件刚写入即读取。这证明参考路径可执行，不证明物理 SSD（固态硬盘）分层收益或整机内存下降。384 个样本全部恢复校验通过，但工作负载仍是受控合成计算，尚未测真实模型推理、KV 或沙箱任务。

## 必须保留的能力边界

- `TieredStore` 是单进程、同步、手工控制的临时状态存储；关闭实例会销毁其临时载荷，没有自动分层策略或进程重启恢复。
- 载荷预算不等于 RSS（进程驻留内存）；临时缓冲、Python 元数据、配方输入和文件页缓存未计入预算。租户字段检查也不是身份认证。
- `TrajectoryLog` 可重新打开已提交的本地事件与清单；它不保证引用的载荷仍在，也不提供外部操作恰好一次。`ready` 只表示没有未确认意图。
- 无损字节恢复不等于对任意后续程序的语义证明；近似转换、跨模型状态复用和分布式一致性均未实现。

## 研究与下一轮

[EXP-018B 与 EXP-019B 独立复验](experiments/exp018b_019b/README.md) 回放 Gemini 和 Qwen 的 1,000 份公开轨迹。32 KiB 的分配规则未通过跨组检验。逐轮保护原查询通过，但与跳过未知轮的简单规则相比，收益有限。另有 CPU 训练检查点实测，44 次全量恢复一致，异步阻塞较短但保存完成更慢。

- [研究定位和先行工作](docs/research-position-v0.3.md)：GDSF、Nectar、Checkmate、DTR、S-LoRA、Mooncake，以及 Arca、AgentSysBench、TensorCast、FlashStates 的关系和证据级别。
- [P3 federation layer 决策](docs/p3-federation-decision.md)：只发布 conformance profile，冻结协调器为参考 oracle。
- [时钟步进/撤销可见性边界备忘](docs/clock-steps-and-visibility-boundaries.md)：综合 TTL 租约、回拨、Q3 可见性谓词、EXP-025 双层单调性、EXP-026 重启边界、EXP-027 持久化时机、EXP-028 恢复状态变异、EXP-029 多次重启/再变异边界与 EXP-030 写入期故障与原子替换边界。 补充 EXP-031 两层独立持久化水位的单机受控原型，以及 EXP-032 两层独立持久化水位 × 写入期故障与原子替换边界；真实断电/撕裂/fsync/WAL/并发/多实例/多主机仍未覆盖，生产持久化仍 defer / 未实现，多实例仍 defer。
- [持久化高水位/重启后恢复可行性备忘](docs/durable-high-water-feasibility.md)：并入 EXP-027/028/029/030 单机受控实验原型的持久化时机、状态变异、多次重启与 EXP-030 写入期故障/原子替换证据；生产实现仍 defer、未实现。 补充 EXP-031 两层独立持久化水位的单机受控原型，以及 EXP-032 两层独立持久化水位 × 写入期故障与原子替换边界；真实断电/撕裂/fsync/WAL/并发/多实例/多主机仍未覆盖，生产持久化仍 defer / 未实现，多实例仍 defer。
- [C4b 范围备忘：真实网络、远端撤销与跨库原子](docs/c4b-network-crossdb-scope.md)：当前未实现/不可行的边界、未来前置条件与停止条件。
- [当前计划](docs/v1.0-workplan.md) 与 [早期验收计划](docs/roadmap-v0.4.md)：一个真实状态适配器、外部效果故障窗口验证、有界元数据下的策略比较。
- 语义起点：[RFC-001](rfcs/001-state-semantics.md)、[RFC-002](rfcs/002-state-equivalence.md)、[RFC-003](rfcs/003-dynamic-value.md)。历史 [v0.2 计划](docs/roadmap-v0.2.md) 保留。
- [版本记录](CHANGELOG.md) 与 [实验索引](experiments/README.md)。

## 协作与许可

初始 v0.1 导入按仓库所有者授权直接进入主线；后续采用特性分支 → 审查 → 测试 → 合并 → 版本标签。失败样本和负面结果与正面结果一并保留，不用新实验覆盖历史结论。

代码：[MIT](LICENSE)。原创研究文档：[CC BY 4.0](LICENSE-DOCS.md)。引用的第三方论文和代码仍适用其各自许可。
