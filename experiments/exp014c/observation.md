# 缺失观测与零命中如何区分

[Qwen Code #21647](https://github.com/QwenLM/qwen-code/issues/21647) 的[自动分诊](https://github.com/QwenLM/qwen-code/issues/21647#issuecomment-7889896010) 将该问题识别为诊断缺陷。此处提供候选修复和可执行对照。是否合入以 Qwen 仓库为准。

## 影响边界

[流式请求](https://github.com/QwenLM/qwen-code/blob/9c83204f06e64abe42ca49d96cbe1494875209ee/packages/core/src/core/baseLlmClient.ts#L825-L838) 可以成功产生文本而缺少用量。[压缩成功日志](https://github.com/QwenLM/qwen-code/blob/9c83204f06e64abe42ca49d96cbe1494875209ee/packages/core/src/services/chatCompressionService.ts#L1489-L1498) 将缺失值补为零。补丁只改变这一行的展示，不改路由、缓存键、计费和压缩结果。日志消费者需要允许 unknown 这一字符串。若上游适配器已把缺失值改成零，此处无法恢复信息。

| 服务端用量输入 | 当前日志 | 候选日志 |
|---|---|---|
| 缺少用量对象 | 0 | unknown |
| 有用量但无缓存字段 | 0 | unknown |
| 明确上报零 | 0 | 0 |
| 明确上报 18,944 | 18944 | 18944 |

## 如何估计总体命中率

以词元数为单位。若总输入 T 已知，缓存命中字段可观测的请求输入共 O，已观测命中 H，且 0 ≤ H ≤ O ≤ T、T > 0，则总体命中率在 **H/T 到 (H + T − O)/T** 之间。观测覆盖率为 O/T。只有 O > 0 才能计算已观测部分的命中率 H/O。若总量也缺失，就不能套用该范围。

构造示例中，1,500 个输入词元有 1,000 个具备可用统计，已知命中 720 个。观测覆盖率为 66.67%，已观测部分命中率为 72%，总体命中率范围是 48% 到 81.33%。强行把缺失当作零会把下界误报成点估计。若某种优化需要总体命中率超过 60% 才回本，这组数据不足以决定是否启用。上述数字为说明性构造，未取自 Qwen 生产数据。

## 可复现检查

[候选补丁](qwen-cache-log.patch) 在 Qwen 的现有测试文件中加入四组 Vitest 用例，检查日志、请求次数、压缩结果和回退行为。[独立程序](check-qwen.mjs) 在临时副本里核对原始文件的 Git 对象标识，正向应用补丁，解析两个 TypeScript 文件，执行补丁前后精确匹配的日志插值表达式，并检查补丁可逆。独立程序没有启动上游应用或执行完整 Vitest 套件。

使用 Node.js 24 与 Git，从 CST 仓库根目录运行。只需下载以下两个源文件。也可以直接传入对应版本的 Qwen Code 仓库路径。

```bash
set -eu
work=$(mktemp -d)
rev=9c83204f06e64abe42ca49d96cbe1494875209ee
dir=packages/core/src/services
mkdir -p "$work/$dir"
for file in chatCompressionService.ts chatCompressionService.test.ts
do
    curl -fL "https://raw.githubusercontent.com/QwenLM/qwen-code/$rev/$dir/$file" -o "$work/$dir/$file"
done
node experiments/exp014c/check-qwen.mjs "$work"
```

本地 Node.js 24.24.0 输出与上表一致。源文件有变动时程序会拒绝继续，需重新核对补丁上下文。

## 在 Qwen Code 源码上复现并验证

另取 [Qwen Code 9b531800](https://github.com/QwenLM/qwen-code/tree/9b531800a61877b5ea44652175085c72b4843d24) 的完整源码。压缩服务和主测试文件在这个版本上仍与候选补丁的两个原始 Git 对象一致。下面的实验运行包内服务测试，和百炼四组轨迹的回放互相独立。

| 阶段 | 压缩服务 | 重试 | 失败项 |
|---|---:|---:|---|
| 只加四个测试，保留原逻辑 | 295 / 297 | 14 / 14 | 缺用量对象、缺缓存字段均把未知记为 0 |
| 保留同一批测试，再改一行日志 | 297 / 297 | 14 / 14 | 无 |

用两份 JUnit 报告比对测试名，311 项完全相同，均无跳过。四个新用例均在实际压缩服务中调用模拟的模型接口。它们同时检查只请求一次、压缩成功、没有转入备用查询，并校验缓存日志。未调用线上模型、修改账单或测试整个客户端。补丁仍是 CST 里的候选，未向 Qwen 提交合并请求。

### 复现步骤

本轮采用 Linux x86-64、Node.js 24.24.0、pnpm 11.24.0、TypeScript 7.0.2 和 Vitest 3.2.7。以下命令从本项目根目录执行，只修改新建的临时检出。安装时限定工作区并跳过自动脚本，单独执行补丁和依赖构建。单次清理后全量构建遇到内存限制，进程以 137 退出。两个对照阶段先生成构建产物，单独运行核心包类型检查。修补后的类型检查和两个修改文件的 Prettier 格式检查均通过。分步增量构建在常规类型检查开启时也完成，构建后复跑同一批 311 项，全部通过。

```bash
set -eu
patch="$PWD/experiments/exp014c/qwen-cache-log.patch"
work=$(mktemp -d)
rev=9b531800a61877b5ea44652175085c72b4843d24
curl -fL "https://codeload.github.com/QwenLM/qwen-code/tar.gz/$rev" -o "$work/src.tgz"
tar -xzf "$work/src.tgz" -C "$work"
cd "$work/qwen-code-$rev"
export CI=1 GOMEMLIMIT=3150MiB GOMAXPROCS=2 GOGC=45
corepack pnpm --filter . --filter './packages/core...' --filter ./packages/network-policy --filter ./packages/browser-use install --frozen-lockfile --ignore-scripts
node_modules/.bin/patch-package
npm run build --workspace=@qwen-code/network-policy
npm run build --workspace=@qwen-code/browser-use
git apply --check "$patch"
git apply --include='*chatCompressionService.test.ts' "$patch"
run_pair() {
  (cd packages/core && npm run test -- src/services/chatCompressionService.test.ts src/services/chatCompressionService.retry.test.ts)
}
(cd packages/core && ../../node_modules/.bin/tsc --build --noCheck && node ../../scripts/copy_files.js)
if run_pair; then echo 'Unexpected baseline success'; exit 1; fi
cp packages/core/junit.xml "$work/before.xml"
git apply --include='*chatCompressionService.ts' "$patch"
git apply -R --check "$patch"
(cd packages/core && ../../node_modules/.bin/tsc --build --noCheck)
run_pair
cp packages/core/junit.xml "$work/after.xml"
python - "$work" <<'PY'
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

def report(file):
    rows = ET.parse(Path(sys.argv[1]) / file).findall(".//testcase")
    assert len(rows) == 311
    assert all(r.find("skipped") is None and r.find("error") is None for r in rows)
    names = {(r.get("classname"), r.get("name")) for r in rows}
    assert len(names) == 311
    return names, {r.get("name") for r in rows if r.find("failure") is not None}

before, failed = report("before.xml")
after, remaining = report("after.xml")
prefix = "ChatCompressionService.compress cache sharing > logs cached input for "
assert failed == {prefix + "'absent usage'", prefix + "'absent field'"}
assert before == after and not remaining
PY
(cd packages/core && npm run typecheck)
node_modules/.bin/prettier --check packages/core/src/services/chatCompressionService.ts packages/core/src/services/chatCompressionService.test.ts
export GOMEMLIMIT=3200MiB
(cd packages/core && ../../node_modules/.bin/tsc --build --noCheck && ../../node_modules/.bin/tsc --build && node ../../scripts/copy_files.js)
run_pair
```
