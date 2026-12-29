# EXP-029：多次重启与恢复/再变异边界

本实验执行 R01–R06 × N/M/D/F × Q0–Q3 的 96 个确定性单元，每个单元固定两次 restart，并由独立审计器重算冻结的 41 元组。D 在损坏加载后 fail-open，后续写入可用 `gen=max(gen,anchor)+1` 写回有效 store；F 首次拒绝后锁存，后续 restart 仍重新校验但不放行业务。R06 在第一次 restart 后再次注入 corrupt，用于测量修复后再变异边界。

```sh
/Users/jason.chen/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3 -m experiments.exp029 --protocol-check
/Users/jason.chen/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3 -m experiments.exp029 --out experiments/exp029/results --runs 2
python -m unittest tests.test_exp029 -v
```

归档固定于 Python 3.12.14 / SQLite 3.53.1。其他 SQLite 版本的实时运行只断言结构不变量；冻结文件摘要前缀只针对归档。禁止事后修改 `protocol.md` 中的期望，少于两轮强制判为 `INDETERMINATE`。

`PASS` 仅表示预注册的 96 个单元复现。该实验不是安全批准、生产恢复协议或修复建议，也不能外推到断电、文件系统撕裂、多进程、多主机或网络故障。
