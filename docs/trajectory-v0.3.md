# CSM v0.3：执行状态与任务轨迹分离

计算状态描述“现在有哪些可恢复的数据”；任务轨迹描述“哪些操作已经请求、哪些结果已经得到确认”。两者的丢弃规则不同：可重算的内存状态可以释放，已经发出的外部操作意图和回执不能被当成普通缓存淘汰。

本模块用标准库 SQLite（嵌入式关系数据库）实现本地事务记录。它与 `TieredStore`（分层状态存储）分离：关闭任务日志连接后，数据库文件和已提交记录保留；关闭分层存储实例则显式清理其临时载荷。

## 1. 最小事件模型

| 记录 | 含义 | 恢复行为 |
|---|---|---|
| Intent（操作意图） | 调用方计划执行某个外部操作，并提交了请求参数 | 尚不能判断外部操作是否发生 |
| Receipt（确认回执） | 调用方确认已获得该次尝试的结果 | 保存调用方提供的事实，不自动联系外部系统核验 |
| Checkpoint manifest（检查点清单） | 绑定已验证的状态引用与同一任务已提交的事件边界 | 返回清单；本模块不自动恢复载荷或重放操作 |

动作身份是 `(tenant, task, step, attempt)`，分别表示租户、任务、步骤与尝试序号。幂等键在同一租户和任务内唯一。相同身份、幂等键及请求重复提交时返回原记录；任何内容冲突都拒绝，不覆盖历史。

回执本身也不可覆盖。确认接口要求回执显式包含 `outcome="succeeded"`（已确认成功）或 `outcome="failed"`（已确认终态失败）；`unknown`（未知）、`pending`（等待中）、`timeout`（超时）及缺少结果的回执均拒绝。失败必须是调用方核实的外部终态，不能仅凭通信超时推断。`ready`（没有待核对结果）不代表任务成功或所有状态仍可获取。

## 2. 恢复时保留不确定性

外部操作调用不在 SQLite 事务中。以下两种情况可能留下完全相同的本地记录：

- 意图已提交，进程在真正调用外部系统前退出。
- 外部系统已完成操作，进程在记录回执前退出。

因此，只要存在没有回执的意图，`recover` 就返回 `needs_reconciliation`（需要核对外部结果），并附待核对记录。**它不自动重试、不推断操作失败、不承诺 exactly-once（外部效果恰好一次）。** 应由应用查询外部结果，或利用外部系统自身提供的幂等接口核对，再提交确认回执。

日志不能阻止调用方忽略结果并再次产生副作用。租户和任务参数只约束本地记录选择，不是调用方身份认证。

## 3. 检查点规则

新的检查点必须同时满足：

1. 当前任务不存在任何未确认意图。
2. `through_sequence` 指向同一租户、同一任务已经提交的最后一个事件，而且该事件必须是回执。
3. 每个状态引用包含租户、任务、逻辑身份、状态版本、产生者版本、依赖版本列表、字节长度和摘要。
4. 引用声明 `verified=True`，属于当前任务，且同一逻辑身份不出现多个版本。
5. 同名检查点内容不可变；相同内容重复提交返回原清单，内容冲突则拒绝。

`verified_state_ref`（已验证状态引用）帮助函数会针对提供的字节计算摘要和长度。直接传入的引用则是调用方关于已验证字节的声明；日志只检查引用结构及归属，不能独立证明这些字节仍可获得。检查点也不使临时文件变成可靠持久化数据。真实的恢复系统需要另外保存载荷或完整重建输入，并检验它们与清单一致。

任务后续产生新意图后，已有检查点仍作为历史记录保留，恢复状态仍会返回需要核对。重复读取或提交完全相同的历史检查点不会消除新意图的不确定性。

## 4. 使用示例

```python
from csm.trajectory import TrajectoryLog, verified_state_ref

scope = {"tenant": "demo", "task": "task-17"}
with TrajectoryLog("trajectory.sqlite") as log:
    action = log.intent(**scope, step="publish", attempt=1,
                        idempotency_key="publish-task-17-attempt-1",
                        request={"destination": "example", "version": "v1"})
    assert log.recover(**scope)["status"] == "needs_reconciliation"

    # 应用自行执行或核对外部操作；以下回执仅为本地演示数据。
    confirmed = log.confirm(**scope, step="publish", attempt=1,
                            receipt={"source": "demo", "outcome": "succeeded"})
    state = verified_state_ref(**scope, identity="context", version="v1",
                               producer_version="worker-v1", data=b"context bytes",
                               dependencies=("input-v1",))
    log.checkpoint(**scope, name="after-publish", state_refs=[state],
                   through_sequence=confirmed["receipt_sequence"])

with TrajectoryLog("trajectory.sqlite") as reopened:
    recovered = reopened.recover(**scope)
    assert recovered["status"] == "ready"
    assert recovered["checkpoint"]["name"] == "after-publish"
```

## 5. 事务与验证范围

每次记录意图、确认回执、提交检查点都在单个本地事务中完成。意图事件与动作索引同时提交；回执事件与动作更新同时提交；异常导致整次事务回滚。启用 WAL（预写日志）和 SQLite 的完整同步设置，但本轮没有测试磁盘失效、掉电、网络文件系统或分布式提交。

```bash
python -m unittest discover -s tests -p 'test_trajectory.py' -v
```

测试包含关闭后重新打开、子进程在提交意图后直接退出、未知结果不自动重试、幂等重复、请求与回执冲突、跨租户和跨任务边界、检查点字段与事件边界、未确认意图阻止检查点，以及注入写入失败后的事务回滚。

当前没有通用任务重放、外部工具调用、数据库迁移、分布式一致性或自动清理已提交轨迹。该模块是验证“状态与轨迹具有不同生命周期和可靠性约束”的工程基线。
