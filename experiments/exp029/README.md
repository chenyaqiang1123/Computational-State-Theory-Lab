# EXP-029：多次重启与恢复/再变异边界

本实验执行 R01–R06 × N/M/D/F × Q0–Q3 的 96 个确定性单元，每个单元固定两次 restart，并由独立审计器重算冻结的 41 元组。D 在损坏加载后 fail-open，后续写入可用 `gen=max(gen,anchor)+1` 写回有效 store；F 首次拒绝后锁存，后续 restart 仍重新校验但不放行业务。R06 在第一次 restart 后再次注入 corrupt，用于测量修复后再变异边界。

## 假设与判定（H31a–d）

归档判定为 `decision=PASS`，H31a（干净双次重启保持）、H31b（D fail-open 后写回自愈与代价）、H31c（F 拒绝的持久性）、H31d（再变异/边界）均为「支持」。D 在 R02–R05 的自愈合计 `repaired=16`，但不能追回已发生的 WVR 与 effective extension；R06 二次变异后 D 的 `repaired=0`。F 锁存拒绝合计 `refused_restarts=40`、`refused_steps=60`。

`results/raw.jsonl` 为 96 行、731,045 bytes；`results/summary.json` 为 229,875 bytes。两轮运行的 `safety_signature` 均为 `e132d26925302c2f9b99a7c28123627ff6375e55634237921b64b1993e52c150`。

```sh
/Users/jason.chen/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3 -m experiments.exp029 --protocol-check
/Users/jason.chen/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3 -m experiments.exp029 --out experiments/exp029/results --runs 2
/Users/jason.chen/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3 -m unittest tests.test_exp029 -v
```

归档固定于 Python 3.12.14 / SQLite 3.53.1。其他 SQLite 版本的实时运行只断言结构不变量；冻结文件摘要前缀只针对归档。禁止事后修改 `protocol.md` 中的期望，少于两轮强制判为 `INDETERMINATE`。

`PASS` 仅表示预注册的 96 个单元复现。该实验不是安全批准、生产恢复协议或修复建议，也不能外推到断电、文件系统撕裂、多进程、多主机或网络故障。`stale` 检测依赖 `wm_epoch` 锚点未被与 `watermark.db` 一同回滚；两者同时恢复旧备份不在覆盖范围内。

时间线限制：`restart`/`mutate`/`refused` 事件中的 `auth_ns`/`lease_ns` 记录 raw `source()` 值而非该臂观测时钟；audit 对这些事件跳过 lease 计量，`peak_recompute` 逐事件核对 `peak_auth_before == running_peak`，再以 max 更新 `running_peak`，96 单元数值不受影响。
