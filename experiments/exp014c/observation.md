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
