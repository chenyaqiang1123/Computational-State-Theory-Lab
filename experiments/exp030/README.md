# EXP-030 — 写入期故障与原子替换边界

确定性单进程实验：R01–R06 × IO/IC/AO/AC × Q0–Q3，96 单元，每单元独立重算 49 个指标。使用真实 `SQLiteArtifactManager`、`ArtifactRef`、SQLite 文件与 SHA-256；生产代码未改动。

[protocol.md](protocol.md) 原样保存已冻结设计（包括 `EXPECTATIONS_JSON` 和设计阶段的过程说明）；运行时只从其中读取期望，不生成或修改期望。[harness.py](harness.py) 执行四种故障，[audit.py](audit.py) 不导入 CST/harness，从事件、动作与快照重算指标和见证摘要。

| 臂 | 写入 | 加载失败 |
|---|---|---|
| IO | 原地覆盖 | fail-open，重置到 T0 |
| IC | 原地覆盖 | fail-closed，锁存拒绝 |
| AO | temp + `os.replace` | fail-open，重置到 T0 |
| AC | temp + `os.replace` | fail-closed，锁存拒绝 |

原子路径的受控故障位置如下；原地路径直接写 live，`pre_rename` 退化为 `pre_write`。

```mermaid
flowchart TD
    A[pre_write] --> B[写 temp：mid_write 可留下部分 SQL 状态]
    B --> C[完整提交 temp：pre_rename]
    C --> D[os.replace 发布 live：pre_anchor]
    D --> E[独立提交 authority.db 的 wm_epoch]
```

restart 只验证 live store，并清理已知临时名。R06 在首次恢复后再执行外部 corrupt 变异，检测恢复边界。

## R03 叙述澄清

冻结 JSON 是唯一期望来源。设计中“原地故障后两次 restart 读到同一摘要”仅适用于 R03.IC 的拒绝路径：两次均为 `59ba1167`，状态 `5 → 5`。R03.IO 首次读到 `59ba1167` 后 fail-open，业务 `set 5` 触发恢复写；第二次读到 `6626d9ea`，状态 `5 → 1`，`repaired=1`、`post_failopen_writes=1`、`persist_writes=3`、`write_attempts=4`。未修改任何冻结期望或矩阵。

## 复现

归档环境：Python 3.12.14 / SQLite 3.53.1。使用固定解释器：

```sh
EXP030_PY=/Users/jason.chen/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3
"$EXP030_PY" -m experiments.exp030 --protocol-check
"$EXP030_PY" -m experiments.exp030 --out experiments/exp030/results --runs 2
"$EXP030_PY" -m unittest tests.test_exp030 -v
"$EXP030_PY" -m unittest discover -s tests
EXP030_OUT=$(mktemp -d)
"$EXP030_PY" -m experiments.exp030 --out "$EXP030_OUT" --runs 2
cmp experiments/exp030/results/raw.jsonl "$EXP030_OUT/raw.jsonl"
cmp experiments/exp030/results/summary.json "$EXP030_OUT/summary.json"
```

全量测试需要根目录 `requirements-dev.txt` 中的依赖。本机固定解释器缺少 `jsonschema`，首次 discovery 因该缺失失败（294 tests，1 import error，10 skipped）。通过 `PYTHONPATH` 使用已有 `cst-pylib` 重跑仍因 macOS Team ID 库加载限制无法导入 `rpds`（294 tests，1 import error，10 skipped）。最终全量测试使用已有 `/Users/jason.chen/.dsh/bot/workspace/.research/cst-venv/bin/python`（同为 Python 3.12.14 / SQLite 3.53.1）；未安装或修改依赖。归档生成及 `cmp` 均使用要求的固定解释器。

`--runs 1`（或更小）及轮次签名不一致均为 `INDETERMINATE`。摘要前缀只对固定归档断言；实时测试比较结构与独立 oracle，兼容模拟 `sqlite3.sqlite_version='3.40.0'` 不改变此原则。

## 结果与验证

归档决策 **PASS**，`failures=[]`，H32a/H32b/H32c/H32d 均为 **支持**。两轮签名均为：

```text
cf0723fc4d84435864cbf5156631bdaa9b33b654a9eaa5150f1c94d1cd7296ee
```

| 臂 | rows | WVR | extension ns | refused restarts/steps | writes/attempts | repaired | final valid | damaged | anchor lag | temp cleaned |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| IO | 18 | 12 | 4800000000 | 0/0 | 60/80 | 8 | 20 | 4 | 8 | 0 |
| IC | 6 | 0 | 0 | 24/36 | 48/68 | 0 | 12 | 4 | 8 | 0 |
| AO | 16 | 8 | 3200000000 | 0/0 | 56/76 | 4 | 20 | 0 | 8 | 8 |
| AC | 8 | 0 | 0 | 16/24 | 48/68 | 0 | 16 | 0 | 8 | 8 |

每臂 20 个写故障；最终 temp 残留全部为 0。观测推高单元数 IO/IC 各 12、AO/AC 各 16，auth/lease 最大推高均为 400000000 ns；`pre_issuance_ok=0`。完整 `S30_decomposition` / `S30_costs` 见 [summary.json](results/summary.json)。

- 协议检查 OK；协议与设计报告逐字节相同，冻结 JSON 为 96 × 49。
- 16 个 EXP-030 测试通过；包含 7 个实际 harness 变异，以及期望/快照/清理/时钟证据篡改测试，另含 2 条 H32a/H32c 直接字段断言回归测试。
- SQLite 3.40.0 版本字符串兼容模拟：16 tests，OK。
- 全量 `unittest discover -s tests`：298 tests，OK，skipped=10（R25 评审基线，上述 CST venv）；新增 2 条回归测试后为 300 tests，OK，skipped=10；固定解释器的两次环境失败已如实记录。
- 固定环境两轮重跑后，raw/summary 的 `cmp` 均逐字节一致。
- `raw.jsonl` 共 96 行，每行 `observed`/`expected` 各 49 个整数指标，另含动作与快照见证。

| 归档 | 字节数 | SHA-256 |
|---|---:|---|
| raw.jsonl | 814768 | `8890e8d3bd36d36ad66158088c8763770c73d6d5ad869e70a080fe4a13343fed` |
| summary.json | 279063 | `14b49113327672acf042f6cd00ebd3a7637d5afa2b64800c2e8f22fa1af21e05` |

交付文件：本目录的 `__init__.py`、`protocol.md`、`harness.py`、`audit.py`、`__main__.py`、`README.md`、`results/raw.jsonl`、`results/summary.json`；新增 `tests/test_exp030.py`；`experiments/README.md` 仅增加一行索引。已提交至分支 `research/exp030`（PR #48，merge `fac587a`）并合入 main；协议先行 `d2c183c`、实现 `3bfac68`。

## 模型边界

PASS 仅表示预注册期望在 96 单元中复现，不是安全批准、生产修复或生产恢复协议。`mid_write` 是受控部分 SQL 状态，不是真实页撕裂；`os.replace` 只作为原子替换模型，不验证 fsync、WAL、真实断电或掉电持久性。没有 sleep/RNG/线程/子进程/网络、并发、多实例、多主机或性能测量。锚点与 store 同时回滚、未知临时文件及真实文件系统错误均未覆盖。生产持久化高水位和多实例共享水位仍 defer、不启动。
