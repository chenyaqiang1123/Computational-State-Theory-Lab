# 九家工程实践如何检验计算状态的价值

**判断**　先核对能否安全使用、能复用哪一部分、何时可见，再算省掉的计算和新增开销。公开材料支持分开测量这些量。尚无跨厂商统一最优策略的证据。各自的负载、计量单位和模型不同，不能合并为厂商排名。

[计算程序](crosschecks.py) · [派生数据](results/crosschecks.json) · [三组回放](README.md) · [上游复核材料](upstream.md)

除 Mooncake 轨迹由回放程序读取、3FS 的部分输入来自 [014A](../exp014a/README.md) 外，各项输入为按下文定位人工录入的公开数字。脚本可重复计算数值，不能代替重跑厂商集群。以下记录三类证据，分别为轨迹回放、公开数字复算、接口语义核对。每一项都保留结论边界。

## 1　DeepSeek 训练、预处理、推理与故障修复

[3FS 论文](https://github.com/deepseek-ai/3FS/blob/1ef19c8e60e3f6f5efdaa95c640c5ca7969bfc03/docs/3fs_paper.pdf) 的第 2、5.2、6.1、6.2 节与 [DeepInfer 部署问答](https://github.com/deepseek-ai/DeepInfer/blob/cdd32f0ce5827ccdb817745d961d27c5353ec61e/doc/inference_deployment_qa.md#L215-L245) 需要区分模型版本和存储对象。

| 状态 | 可以核对的量 | 无法由该量推出的结论 |
|---|---|---|
| Smallpond 中间结果 | 110.5 TiB 除以 30 分 14 秒得 3.655 TiB/分，与文中约 3.66 接近。双副本下客户端峰值写 230.05 GiB/s 对应服务端 460.1 GiB/s | 无去检查点对照，无法估计重算节省 |
| V4-Pro 训练检查点 | 一份约 10 TiB，若每 5 或 20 分钟全量一次，单作业摊销逻辑写入约 34.13 或 8.53 GiB/s | 集群约 3 TiB/s 的周期性突发不能直接当作单作业带宽。还需停顿、并发和故障分布才能定间隔 |
| 滑动窗口注意力状态 | 20 × 134 × 528 = 1,415,040 字节/序列。该状态保留在生产主机内存。解码器近似回放 128 个位置，精确路径需 2,560 个，位置比 5% | 两路径精度、代价和调度不同，不能宣称推理提速 20 倍 |
| V4.1-Flash 持久块 | 每 128 词元名义 112 KiB，4+2 纠删码，按[分片长度](https://github.com/deepseek-ai/3FS/blob/1ef19c8e60e3f6f5efdaa95c640c5ca7969bfc03/src/client/kvcache/KvCacheBlobMeta.h#L292-L298)及[编码函数](https://github.com/deepseek-ai/3FS/blob/1ef19c8e60e3f6f5efdaa95c640c5ca7969bfc03/src/erasure_coding/IsalErasureCodeHelper.h#L92-L94)得 28 KiB/片 | [3FS #507 回复](https://github.com/deepseek-ai/3FS/issues/507#issuecomment-7898857581)确认输入略大于名义值，无聚合，每片按 4 KiB 对齐到 32 KiB。六片合计分配 192 KiB，单次访问的实际流量未知 |
| 可解码的故障块 | [读取修复入口](https://github.com/deepseek-ai/3FS/blob/1ef19c8e60e3f6f5efdaa95c640c5ca7969bfc03/src/client/kvcache/KvCacheRead.cc#L1003-L1045)核对故障性质、概率、写带宽与截止时间。当前读取可用，修复只影响后续读和冗余 | 我们的实验约束是等大小修复次数，无法直接映射生产字节速率、冗余安全边界或线上收益 |

3FS 论文 SHA-256 为 `cb4eac527ab41f347bb55f63a93ed1ae3ee6718418e6ade718c9438fedd477f1`。以上是所列公开链路的复核。未取得生产流量、训练作业失败日志及近似回放的质量对照，不能宣称已验证全部内部系统。

## 2　MiniMax 把数据搬运与可用时间分开

[MFlashKV 论文](https://github.com/MiniMax-AI/MFlashKV/blob/839b4521682330b5d88a4cdbbef593831fce250f/docs/MFlashKV-MiniMax.pdf) 图 10、11、16。SHA-256 为 `294c3d5abba986c48e8318b8e4dc74e76677ad5f91efaff486263e66b1cf7359`。

- 最差层命中率从 85.2% 到 89.3%，相应未命中比例相对降低 27.70%。论文另报最忙层读取块数少约 30%，两者分母不同。无限容量仍有首次访问损失。
- 预填充尾部 512 个词元选中的块预热后，第一步命中率达 84%，第二步 90%。这是状态选择与提前搬运共同作用，不能分摊给某一项。
- 链式提交从 55.26 到 16.22 微秒，提交阶段快 3.41 倍。整批从 151.39 到 110.11 微秒，降幅 27.27%。若 66 个卸载层都能节省第 31 层的 16.0 至 75.2 微秒，则合计约 1.056 至 4.963 毫秒。后者是条件外推。
- [PureLRU 元数据](https://github.com/MiniMax-AI/MFlashKV/blob/839b4521682330b5d88a4cdbbef593831fce250f/README.md#L58-L70)在槽位预留时立即可见。[分批读写接口](https://github.com/MiniMax-AI/MFlashKV/blob/839b4521682330b5d88a4cdbbef593831fce250f/API_IOLINK.md#L27-L35)允许部分失败。需要区分目录里存在、载荷已完成、当前代次仍有效，给出失败后重试前的例子。尚未在 GPU 与 SSD 上注入故障。

## 3　Kimi 与 Qwen 的命中率分母

[Mooncake 轨迹](https://github.com/kvcache-ai/Mooncake/blob/250852ef483f08e80e26610ca5cf0bcff9287b87/FAST25-release/README.md) 的工具负载在同一时间戳内有 117,927 次重复的完整块引用，占 30.55%。普通对话为 3.92%。[回放结果](README.md)显示，按文件顺序逐行发布反而少命中 66,560 和 59,392 个词元。应报告同时到达和不完整尾块如何处理。上游讨论见 [Mooncake #6687](https://github.com/kvcache-ai/Mooncake/issues/6687)。

[Qwen Code 的压缩记录](https://github.com/QwenLM/qwen-code/blob/9c83204f06e64abe42ca49d96cbe1494875209ee/docs/design/chat-compression-cache-sharing.md#L73-L87) 中，主轮和压缩请求都命中 18,944 个输入词元。分母由 19,627 增至 20,409，命中率从 96.52% 降至 92.82%，未命中部分多 782 个。96.55% 是单独的模拟前缀对比。样本来自一次验证，不能外推为生产平均值。[流式请求](https://github.com/QwenLM/qwen-code/blob/9c83204f06e64abe42ca49d96cbe1494875209ee/packages/core/src/core/baseLlmClient.ts#L825-L838)可缺少用量，[日志](https://github.com/QwenLM/qwen-code/blob/9c83204f06e64abe42ca49d96cbe1494875209ee/packages/core/src/services/chatCompressionService.ts#L1489-L1498)用零补缺。用 Node.js 24.24.0 单独求值确认缺失与零输出相同。上游讨论见 [Qwen Code #21647](https://github.com/QwenLM/qwen-code/issues/21647)。

## 4　智谱 GLM 与小米 MiMo 的结构复用

[智谱 GLM-5.2 技术说明](https://huggingface.co/blog/zai-org/glm-52-blog) 说明每四层共享一次索引结果。[模型仓库](https://github.com/zai-org/GLM-5/blob/83c03d317378f86f0a012f7c4cd48b6243c7e69b/README.md#L35-L41) 的 1M 上下文计算量口径，与 [IndexCache 论文表 1](https://arxiv.org/html/2603.12201v1#S4.T1) 的 30B 模型实测应分开。后者保留四分之一索引器，10K、60K、120K、200K 上下文的预填充加速依次为 1.27、1.31、1.51、1.82 倍。200K 时单请求解码速率由 58 增到 86 词元/秒，约为 1.48 倍。论文还对质量作了评估，复用近似索引要保留质量约束。没有在公开实现中定位到需要修正的独立问题。

[MiMo-V2-Flash 概要](https://github.com/XiaomiMiMo/MiMo-V2-Flash/blob/162287a0d5455e4ec997db63d0420244b96d3a8a/README.md#L149-L155) 描述 8 组 5 个局部层加 1 个全局层。[配置](https://huggingface.co/XiaomiMiMo/MiMo-V2-Flash/blob/2f5a22fe08d2c3ecad8fcaf119d47c8fc848bcd1/config.json) 和[加载代码](https://huggingface.co/XiaomiMiMo/MiMo-V2-Flash/blob/a1a537e9331fc85a7b57b3ad327f43c43e22d7e7/modeling_mimo_v2_flash.py#L650) 给出的全局层编号从零开始为 0、5、11、17、23、29、35、41、47。假设局部窗口真正限制驻留位置数，忽略分页、填充和批次。全局和局部的键值头数分别为 4 和 8，每头键值维数合计 320。令 L 为长度、G 为全局层数，逻辑元素数为 `320 × (4GL + 8(48−G) min(128,L))`。在 262,144 词元时，G 为 9 比 8 多 12.43%。这是配置容量估算，不能拿来推断实测显存或否定厂商的总压缩比。

## 5　Google、OpenAI 与 Anthropic 的计量边界

| 项目和依据 | 复算结果 | 工程意义 |
|---|---|---|
| [Gemini 快速入门](https://github.com/google-gemini/cookbook/blob/4236ed1d47fba0f47971193eeaf76c24cf31543e/quickstarts/Caching.ipynb#L355-L384) 与[字段定义](https://ai.google.dev/api/generate-content#UsageMetadata) | 322,707 个提示词元含 322,698 个缓存词元。本例另外有 215 个候选词元，合计 322,922。若排除缓存仅为 224 | 示例文字与输出冲突。账单中的新输入只有 9 个，计数总量含缓存。其他请求还可能包含工具和思考词元 |
| [OpenAI Prompt Caching 201](https://github.com/openai/openai-cookbook/blob/e072c7cf5ba84d0a63ca509ecb797e194715c4e9/examples/Prompt_Caching_201.ipynb#L54-L94) | 按教程所述早期模型，输入从 900 到 1,100，若缓存价为原价 10%，命中词元占比 50% 和 70% 时节省 32.78% 和 54.78%。若缓存价为一半，只节省 8.33% 和 20.56% | 输入成本盈亏平衡点分别为 20.20% 和 36.36%。Responses 与 Chat Completions 的用量字段不同。已在 [OpenAI #3557](https://github.com/openai/openai-cookbook/issues/3557) 附上计算。未引用当前在线报价 |
| [Claude 推测预热示例](https://github.com/anthropics/claude-cookbooks/blob/6456e20168a6041444f863c702f8b742497b27a1/misc/speculative_prompt_caching.ipynb#L299-L322) | 20.87 秒到 1.94 秒对应 90.7% 的前台调用首词元时延降幅。等待后台预热发生在第二个计时器启动前 | 假设其他差异为零，提交后剩余等待 18.93 秒即抵消上述收益。若预热 5 秒、输入 3 秒、前台 1 秒，用户提交后需等 3 秒。此例为算术演示。原始输出没有记录该残余时间。[原代码](https://github.com/anthropics/claude-cookbooks/blob/6456e20168a6041444f863c702f8b742497b27a1/misc/speculative_prompt_caching.ipynb)每次在源码前嵌入当前时间，撤回两次运行共用前缀的推测。[社区 PR #1062](https://github.com/anthropics/claude-cookbooks/pull/1062)增加计时点，未提供新实测值 |

## 6　对计算状态理论的约束

先把“可找到、已就绪、允许复用、实际消费、能观测到收益”分别记录。相同状态可以同时有不同视角。对模拟修复，收益只来自后续可省的降级开销。对前台时延，只计算未被其他执行掩盖的等待。对账单，要分开记录创建、读取、保留与未命中计费。对模型内部近似共享，先检查质量约束。不能把节省的词元、字节、金额和毫秒直接相加。

对一项可选转换，优先比较同一批请求在执行与不执行两种路径下的实际代价差，并记录不确定性。缺少反事实的条目只能支持机制解释或算术核验。下一步仍须实测负载、设备及故障条件。

### 独立复核预热计时边界

在 Linux 与 Python 3.12.16 上，用下面的本地延时替身得到前台约 1.002 秒、提交到响应约 3.000 秒。具体值随调度波动。两个时钟读取同一个响应事件。此试验没有调用模型或量测厂商服务。

```python
import asyncio
import time


async def simulate():
    warm = asyncio.create_task(asyncio.sleep(5))
    await asyncio.sleep(3)
    submit = time.monotonic()
    await warm
    call = time.monotonic()
    await asyncio.sleep(1)
    end = time.monotonic()
    print(end - call, end - submit)


asyncio.run(simulate())
```
