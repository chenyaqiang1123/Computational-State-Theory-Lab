# 上游问题的复核材料

2026-12-21 核对了八份公开问题单的作者、正文与编号。下表记录提交时的证据范围。最新处理情况以项目链接为准，发帖本身不能作为对方认可结论的证据。

| 项目 | 公开问题单 | 可复核的事实与待确认项 |
|---|---|---|
| DeepSeek 3FS | [#507](https://github.com/deepseek-ai/3FS/issues/507) | [项目协作者确认](https://github.com/deepseek-ai/3FS/issues/507#issuecomment-7898857581)实际块略大于 112 KiB，无聚合。逻辑片略大于 28 KiB，直接读写对齐后为 32 KiB。[边界复算](../exp014a/README.md)。 |
| MiniMax MFlashKV | [#38](https://github.com/MiniMax-AI/MFlashKV/issues/38) | 请求补充槽位已预留、读取部分失败时的就绪判定和重试示例。未在设备上注入故障。 |
| Kimi Mooncake | [#6687](https://github.com/kvcache-ai/Mooncake/issues/6687) | 请求明确相同时间戳的可见顺序和不足整块的尾部处理，影响[轨迹回放](README.md)。 |
| Qwen Code | [#21647](https://github.com/QwenLM/qwen-code/issues/21647) | [自动分诊](https://github.com/QwenLM/qwen-code/issues/21647#issuecomment-7889896010)确认诊断日志把缺失值显示为零。[候选补丁与测试](observation.md)保留在本项目。 |
| 小米 MiMo | [#30](https://github.com/XiaomiMiMo/MiMo-V2-Flash/issues/30) | 配置有 9 个全局层，结构简图推算为 8 个。需确认首层例外。 |
| Google Gemini | [#1691](https://github.com/google-gemini/cookbook/issues/1691) | 示例总量已包含缓存输入，建议更正相反的说明。 |
| OpenAI Cookbook | [#3557](https://github.com/openai/openai-cookbook/issues/3557) | 请求区分用量字段，写明命中率分母与折扣。下文复算了社区给出的反例。 |
| Anthropic Claude | [#1061](https://github.com/anthropics/claude-cookbooks/issues/1061) | [社区 PR #1062](https://github.com/anthropics/claude-cookbooks/pull/1062)分开计时，核对时尚未合入。原示例已用当前时间区分前缀，撤回预热串用的推测。 |
| 智谱 GLM | 未发帖 | [索引复用证据](evidence.md)来自不同模型与实验条件。未发现可独立定位的问题。 |

## 相同的请求命中率，为什么成本方向相反

[社区在 OpenAI #3557 的回复](https://github.com/openai/openai-cookbook/issues/3557#issuecomment-7896985317)给出两组合成请求。我们以四次 900 词元的无缓存输入为基线，成本为 3,600 个原价词元。改写后四次输入为 1,792、1,024、896、688，合计 4,400。若缓存输入半价，命中 H 个词元的成本为 4,400 − 0.5H。**要抵消新增的 800 个词元，必须命中 1,600 个词元，超过这一数值才省钱。**

| 唯一命中的请求 | 请求命中率 | 命中词元占比 | 按原价折算的输入词元 | 相对基线的成本变化 |
|---|---:|---:|---:|---:|
| 1,024 个词元全部命中 | 25% | 23.27% | 3,888 | +8.00% |
| 1,792 个词元全部命中 | 25% | 40.73% | 3,504 | −2.67% |

进一步用 [Qwen 的缺失观测问题](observation.md)做敏感性检验。若最长请求的缓存量缺失，其余三次均明确为零，命中量范围为 0 至 1,792。节省率落在 −22.22% 至 +2.67%，跨过盈亏平衡点。把缺失静默补零会把最坏情况当成确定结果。此时应报告区间并补齐观测。

该计算只检验合成输入成本，没有使用生产账单，也未计入输出、写入、存储和延迟。复算命令为 `python -m experiments.exp014c.crosschecks`，查看 [结果](results/crosschecks.json) 中的 `openai.request_mix`。下列五份保留本次新增问题的技术说明，实际帖文按各项目的表单组织。

## deepseek-ai/3FS

[项目](https://github.com/deepseek-ai/3FS)

**[Docs] Clarify the V4.1-Flash EC fragment size in §6.2 of the 3FS paper**

In [§6.2, p. 10](https://github.com/deepseek-ai/3FS/blob/1ef19c8e60e3f6f5efdaa95c640c5ca7969bfc03/docs/3fs_paper.pdf), V4.1-Flash stores 112 KiB of CSA per 128-token block, with one chunk per block and 4+2 EC. The following paragraph describes each data and parity fragment as larger than 32 KiB.

Using the public [metadata length calculation](https://github.com/deepseek-ai/3FS/blob/1ef19c8e60e3f6f5efdaa95c640c5ca7969bfc03/src/client/kvcache/KvCacheBlobMeta.h#L292-L298) and [ISA-L block size](https://github.com/deepseek-ai/3FS/blob/1ef19c8e60e3f6f5efdaa95c640c5ca7969bfc03/src/erasure_coding/IsalErasureCodeHelper.h#L92-L94), I get the following nominal payloads before any extra packing or I/O alignment.

```python
for kib, k in [(440, 10), (630, 10), (112, 4)]:
    print(((kib * 1024 + k - 1) // k) / 1024)  # 44, 63, 28 KiB
```

Does the deployed V4.1-Flash path aggregate or pad blocks before EC, or does the 32 KiB observation refer to physical I/O or only to the V4 configurations? A short note distinguishing logical payload, EC fragment length and storage I/O size would help readers reproduce the bandwidth and repair-cost estimates. This is a question about the published sizing assumptions. I have not measured the production backend.

## MiniMax-AI/MFlashKV

[项目](https://github.com/MiniMax-AI/MFlashKV)

**[Docs] PureLRU and IoLink example for failed fills after slot reservation**

The [PureLRU guide](https://github.com/MiniMax-AI/MFlashKV/blob/839b4521682330b5d88a4cdbbef593831fce250f/README.md#L58-L70) explains that reservations appear in the directory immediately. The [IoLink result contract](https://github.com/MiniMax-AI/MFlashKV/blob/839b4521682330b5d88a4cdbbef593831fce250f/API_IOLINK.md#L27-L35) permits partial success and requires checking each request. Could you add a short integration example for the failed-fill path?

This sequence illustrates the boundary.

1. Seed an empty pool and reserve key K via `access_lru`. It misses and is assigned a slot.
2. Its fill completes with `NvmeError` or `NotCompleted` while another key succeeds. Do not consume K.
3. After stream completion, look up K again. A slot reservation can still be present even though K has no usable payload.

Is the recommended pattern to keep a caller-owned per-slot readiness flag tied to the key or generation, mark it ready only after all constituent reads succeed, and retry or reseed on failure? A two-key test with one failed fill and an eviction before retry would also clarify how to avoid publishing a late completion for a reassigned slot.

This is a question about composing two documented interfaces. I reviewed the public code and did not run a GPU or inject errors on an SSD.

## XiaomiMiMo/MiMo-V2-Flash

[项目](https://github.com/XiaomiMiMo/MiMo-V2-Flash)

**[Docs] Clarify the released Flash checkpoint’s global/SWA layer pattern for KV capacity planning**

The [architecture summary](https://github.com/XiaomiMiMo/MiMo-V2-Flash/blob/162287a0d5455e4ec997db63d0420244b96d3a8a/README.md#L149-L155) describes eight repetitions of five sliding-window layers followed by one global layer. That implies 40 local and 8 global layers.

In the published [config.json](https://huggingface.co/XiaomiMiMo/MiMo-V2-Flash/blob/main/config.json), I count 39 local and 9 global layers. The [model loader](https://huggingface.co/XiaomiMiMo/MiMo-V2-Flash/blob/main/modeling_mimo_v2_flash.py) treats 1 as SWA.

```python
import json

with open("config.json") as f:
    cfg = json.load(f)
p = cfg["hybrid_layer_pattern"]
print(len(p), sum(p), [i for i, flag in enumerate(p) if flag == 0])
# 48 39 [0, 5, 11, 17, 23, 29, 35, 41, 47]
```

Is the first global layer an intentional exception to the repeating pattern? If so, a note alongside the conceptual 5:1 ratio would help serving implementations. For a 262,144-token context, one additional global layer contributes 12.5% more full-context positions than an eight-global-layer estimate. The SWA and global KV head counts also differ, so this is not a claim about total runtime allocation or measured memory savings.

## google-gemini/cookbook

[项目](https://github.com/google-gemini/cookbook)

**Caching quickstart says cached tokens are excluded from total_token_count, but the example includes them**

In [quickstarts/Caching.ipynb](https://github.com/google-gemini/cookbook/blob/4236ed1d47fba0f47971193eeaf76c24cf31543e/quickstarts/Caching.ipynb#L355-L384), the text before `response.usage_metadata` says that the total excludes the cached portion. The saved output in the next cell gives a different result.

- Effective prompt = 322,707 tokens, including 322,698 cached tokens.
- New prompt portion = 9 tokens. Candidates = 215 tokens.
- Reported total = 322,922 = 322,707 + 215. Subtracting the cached portion would give just 224.

This also matches the [GenerateContent usage metadata reference](https://ai.google.dev/api/generate-content#UsageMetadata). Could the note clarify that cached content is a subset of prompt tokens and is already counted once in the total? The cached portion can be subtracted from the prompt count to get the uncached input for pricing. Tool-use and thinking tokens may also contribute to the total in other calls.

This can be checked directly against the committed notebook output without making a paid request.

## anthropics/claude-cookbooks

[项目](https://github.com/anthropics/claude-cookbooks)

**[BUG] Speculative caching benchmark starts the TTFT timer after waiting for cache warming**

### Affected Notebook/File

[misc/speculative_prompt_caching.ipynb](https://github.com/anthropics/claude-cookbooks/blob/6456e20168a6041444f863c702f8b742497b27a1/misc/speculative_prompt_caching.ipynb#L299-L322)

### Bug Description

In the speculative demo, the user submits a question, the coroutine waits for `cache_task`, and only then starts the timer. The displayed 20.87 s vs 1.94 s comparison measures the foreground API call. It omits any wait after submission that the user actually experiences. Correction after [the follow-up](https://github.com/anthropics/claude-cookbooks/issues/1061#issuecomment-7898936084). Each demo embeds a timestamp before the SQLite source. The prefixes normally differ. The measurement issue is independent of prefix reuse.

### Steps to Reproduce

1. Inspect the order of the submission message, `await cache_task`, and `start_time` in the speculative function.
2. In a local timing test, replace the warm-up with a 5 s sleep, keep the 3 s typing delay and simulate a 1 s foreground response. The current timing reports about 1 s, whereas submit-to-first-text is about 3 s.
3. Record a monotonic timestamp immediately at submission in both demos. Keep another just before the foreground call. Report both durations and the residual warm-up wait. Show the warm-up request's cache creation/read counters to distinguish pre-existing hits.

The saved 90.7% API-call improvement is arithmetically consistent. The residual wait cannot be recovered from the saved output. This report concerns the measurement boundary, independent of the SDK version.
