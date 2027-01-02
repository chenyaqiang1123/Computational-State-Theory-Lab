# 实验索引

| 实验 | 目的 | 结果类型 |
|---|---|---|
| [EXP-001](exp001.py) | 异质重建成本的初始保留实验，说明如下 | 历史确定性模拟 |
| [EXP-002](exp002.md) | 变长对象、动态频率和准入消融 | 历史确定性模拟 |
| [EXP-002R](exp002-robustness.md) | 强基线、公平消融与失效边界，648 组 | 确定性模拟与逐种子原始记录 |
| [EXP-003](exp003.md) | 无损状态转换的实际时间与载荷大小，384 样本 | 当前主机微基准；tmpfs，不能外推 SSD |
| [EXP-007](exp007.md) | 状态描述和回执实验 | 本地微基准 |
| [EXP-008](../docs/exp008.md) | 文件与 SQLite 跨后端恢复 | 集成测试 |
| [EXP-009 / 010](exp009.md) | 五组编排对照与故障注入 | 3,000 条计时与 160 条功能记录 |
| [EXP-011](exp011.md) | RocksDB 原生检查点与有条件的结果提交 | 子进程退出、内容替换、授权和回执撤销 |
| [EXP-014A](exp014a/README.md) | DeepSeek 3FS 公开证据与 CST 保留和修复假设 | 论文曲线再分析、源码交叉核对和合成反例 |
| [EXP-014B](exp014b/README.md) | 可解码 KV 块的选择性修复与成本反转条件 | 真实请求回放、合成故障、配对比较和误判归因 |
| [EXP-014C](exp014c/README.md) | 等待一次命中与选择性修复 | 两组回归、一组合成留出和[跨项目证据](exp014c/evidence.md) |
| [EXP-014D](exp014d/README.md) | 百炼四种负载上更新修复决策 | 时间回放与逐窗对照 |
| [EXP-015](exp015/README.md) | 对齐、分片、压缩及介质读写成本 | 微基准、留出预测与失败判据 |
| [EXP-016](exp016/README.md) | 剩余读取预测与机会成本 | 新会话模拟调度、六条旧轨迹回归与事后归因 |
| [EXP-020](exp020-vllm/README.md) | vLLM 原生 CachePolicy 接入、状态生命周期契约与真实引擎验证协议；[候选价值模型](exp020/candidate-model.md) | 事前协议与未冻结模型草案；尚未运行引擎实验 |
| [EXP-021](exp021/README.md) | 延迟撤销跨存储与旧写者发布 | 双 SQLite 确定性反例与事务栅栏对照 |
| [EXP-022](exp022/README.md) | 真实多进程 SQLite 栅栏与租约死亡回收 | 并发发布、独立审计与三态判定 |
| [EXP-023](exp023/README.md) | 受控时钟回拨/前跳与 TTL 租约 | 12 场景、5 个单调配对臂与独立审计 |
| [EXP-024](exp024/README.md) | 同一受控时钟下撤销可见性、TTL 租约与 Q3 栅栏 | 18 场景、72 单元与独立审计 |
| [EXP-025](exp025/README.md) | 双层单调性缓解矩阵 | N/A/L/AL 四臂、160 单元与独立审计 |
| [EXP-026](exp026/README.md) | 重启与进程内高水位丢失边界 | R01–R06 × N/A/L/AL × Q0–Q3，96 单元与独立审计 |
| [EXP-027](exp027/README.md) | 持久化高水位原型边界 | R01–R05 × N/M/D/W × Q0–Q3，80 单元与独立审计 |
| [EXP-028](exp028/README.md) | 恢复状态变异与 fail-open/fail-closed 加载边界 | R01–R06 × N/M/D/F × Q0–Q3，96 单元与独立审计 |
| [EXP-029](exp029/README.md) | 多次重启与恢复/再变异边界 | R01–R06 × N/M/D/F × Q0–Q3，96 单元 × 41 元组与独立审计 |
| [EXP-030](exp030/README.md) | 写入期故障与原子替换边界 | R01–R06 × IO/IC/AO/AC × Q0–Q3，96 单元 × 49 元组与独立审计 |
| [EXP-031](exp031/README.md) | 两层独立持久化水位边界 | R01–R06×N/A/L/B×Q0–Q3，96 单元×61 字段与独立审计 |

模拟应精确复现；真实耗时应重测并记录环境，不能用固定毫秒快照判定正确性。所有实验保留失败或无收益的场景。

## EXP-001: Retention with heterogeneous reconstruction cost

Synthetic request traces; 100 equally sized objects; cache capacity 10 objects; 5,000 requests per trace; 20 seeds per workload. Hit cost 1; miss cost 10 or 100 abstract units. LRU admits every miss; the static cost policy preferentially retains expensive objects, using recency for equal costs. Both start empty. No bandwidth, write costs, concurrency, variable object sizes, quality, or energy measurements.

Hypothesis: cost-aware retention can outperform LRU when reconstruction costs vary, but static cost ranking may fail under workload shifts. These traces are illustrative, not representative production data. The phase-shift aggregate can hide a loss in the second half because the cost policy holds expensive objects no longer requested. Future experiments must evaluate phases separately, add frequency-aware baselines, varying sizes and real traces.
| [EXP-032](exp032/README.md) | 两层独立持久化水位 × 写入期故障与原子替换边界 | R01–R06 × IO/IC/AO/AC × Q0–Q3，96 单元 × 75 字段与独立审计 |
