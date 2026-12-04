# 八家 AI 团队近期技术文章

核查范围为 **2026 年 11 月 5 日至 12 月 4 日（北京时间，当日下午截稿）**。共选 23 项第一方资料，涵盖官方博客、研究团队署名的预印本和有明确版本的工程文档。表中日期沿用发布方页面日期，arXiv 采用 v1 的 UTC 提交日，仓库文档单独注明修订日。性能和评测数字均出自原文。

同期的 Agent 工程专题另收录了工具调用评测、长会话运行、记忆管理和多智能体协作等文章。在网站上可按机构或类型筛选，卡片标题直达发布方原文。[Agent 技术文章](https://scyolo.github.io/LitHub-Pavilion/#/industry?topic=agents) · [Google 专题条目](https://scyolo.github.io/LitHub-Pavilion/#/industry?topic=agents&org=google)

## DeepSeek

| 日期 | 类型 | 内容与阅读重点 | 原文 |
| --- | --- | --- | --- |
| 12 月 1 日 | 部署问答修订 | DeepSeek 把长输入的预填充与逐 token 解码分开部署。配套说明在 SM100 和昇腾 950 上分别测量这两个阶段，并解释 DSpark 怎样按置信度安排草稿验证。问答首版在 10 月就已存在，本项日期取本次文档提交，配套 README 的性能版本标作 11 月 28 日。 | [DeepSeek V4.1 Flash Inference Deployment Q&A](https://github.com/deepseek-ai/DeepInfer/blob/700814822b63fd04b73146b7deb346380cd90351/doc/inference_deployment_qa.md) · [同版测试配置](https://github.com/deepseek-ai/DeepInfer/blob/700814822b63fd04b73146b7deb346380cd90351/README.md) |
| 11 月 28 日 | 工程预发行说明 | DeepSeek Harness 的子智能体会话增加模型选择和图片附件。启用工作树后，可在工作区写入模式下暂存和提交修改。阅读时注意版本为 alpha。 | [DeepSeek Harness v0.2.3-alpha.3](https://github.com/deepseek-ai/deepseek-harness/releases/tag/dsh-v0.2.3-alpha.3) |
| 11 月 13 日 | 官方开发者文章 | 介绍如何经 Messages、Responses 和 Chat Completions 接入搜索、文件解析和网页阅读。服务端负责编排工具和组装上下文，普通搜索返回引用，深度搜索可在推理过程中继续查阅网页。 | [The full DeepSeek App experience, now via API](https://api-docs.deepseek.com/news/news261113/) |

## 字节跳动 Seed

| 日期 | 类型 | 内容与阅读重点 | 原文 |
| --- | --- | --- | --- |
| 11 月 30 日 | 音频模型技术介绍 | Seed Audio 1.5 可以结合文字、音频和视频参考为画面配声。单次最长输出从 **2 分钟延至 6 分钟**；可将对话按说话人拆轨，也可为音乐、环境声和音效指定时间戳，便于后期剪辑。 | [Introducing Seed Audio 1.5: Audio Creation for Professional Production](https://seed.bytedance.com/en/blog/introducing-seed-audio-1-5-audio-creation-for-professional-production) |
| 11 月 9 日 | 图像模型技术介绍 | Seedream 5.5 展示了在同一图像上连续进行 100 轮编辑时，如何按像素保留未编辑区域，以减轻反复修改后的色偏和细节流失。还支持直接输出有透明通道的 RGBA 图像。100 轮是发布方展示的场景。 | [More Realistic Images, More Stable Editing Across 100 Rounds \| Introducing Seedream 5.5](https://seed.bytedance.com/en/blog/more-realistic-images-more-stable-editing-across-100-rounds-introducing-seedream-5-5) |

**12 月补查。** 火山引擎已公开「语音合成大模型 3.0」接入文档，说明如何复刻音色、跨语种发声，以及如何为增量文本接入双向 WebSocket。文档只标 11 月 23 日更新，12 月 1 日是产品发布报道的日期，故作为补充材料。 [火山引擎接入说明](https://www.volcengine.com/docs/doubao-voice/seed-tts-3-0-intro?lang=zh) · [12 月 1 日发布报道](https://www.ithome.com/1/034/953.htm)

## 华为

| 日期 | 类型 | 内容与阅读重点 | 原文 |
| --- | --- | --- | --- |
| 12 月 3 日 | 昇腾工程案例 | 在 Atlas 800T A2 上微调 InternVL3-8B 时，配置已打开 FlashAttention，CUDA 条件判断却让 NPU 走了普通注意力。通过算子耗时和调用栈定位后，接入 `torch_npu`，单步从 **13.4 秒降到 7.6 秒**。原文还指出视觉编码器并未用上这项优化。 | [ms-swift+InternVL3-8B模型FA适配性能优化案例](https://www.hiascend.com/zh/developer/techArticles/20261203-1) |
| 12 月 2 日 | 昇腾工程案例 | 在 16K 序列、1,024 个锚点下，分块计算损失让 DSpark 草稿模型训练内存从 61G 降到 53G，耗时仅从 29.0 秒增至 29.2 秒。再叠加重计算和锚点并行可降至 32G，同一测量耗时增至 36.2 秒。表 6.3 给出了选择方案所需的时间与内存权衡。 | [DSpark草稿模型长序列训练优化方案](https://www.hiascend.com/zh/developer/techArticles/20261202-1) |
| 12 月 2 日 | 联合预印本，12 月 3 日修订 | 两位共同第一作者署名华为。DLA 存储多次循环的 KV 均值及低维差分，按需重建历史状态。在两款循环语言模型各三项任务上，相对论文的 LLA 对照，常驻内存平均低 **23.5%**。 | [DLA: Decomposed Latent Attention for Looped Language Models](https://arxiv.org/abs/2612.02990) · [v2 正文与机构](https://arxiv.org/html/2612.02990v2) |

## 腾讯

| 日期 | 类型 | 内容与阅读重点 | 原文 |
| --- | --- | --- | --- |
| 12 月 3 日 | 联合预印本与开源项目 | 腾讯、北大和港科大（广州）用 TraceMetis 将长智能体日志重组成可追溯的目标树。14 名用户盲评自己产生的 142 次会话，**78.7% 的树获评有助理解**。一名用户贡献了 52.3% 投票，这个数字衡量主观可理解性。 | [TraceMetis: Towards Agent Comprehensibility](https://arxiv.org/abs/2612.05953) · [腾讯项目](https://github.com/Tencent/TraceMetis) |
| 12 月 1 日 | 微信视觉联合预印本 | WeGen2 在原生像素空间中使用非对称混合 Transformer 处理理解与生成，总参数 61B，每个生成 token 激活 7B。在 OneIG-Bench 上，英文总分 0.552 对 Qwen-Image 的 0.539，中文为 0.545 对 0.548，对照结果随语言而变。 | [WeGen2: Native Pixel-Space Modeling for Unified Multimodal Creation](https://arxiv.org/abs/2612.01618) · [团队项目页](https://wechatcv.github.io/WeGen2/) |
| 11 月 30 日 | 元宝搜索工程说明 | 联合剪枝前馈层宽度、注意力头与层数。2.370B 版本为前 100 个候选重排，在五组检索评测上的 nDCG@10 乘 100 后平均为 71.59。基座成绩沿用既有报告，比较时需留意这一点。日期取官方仓库首次提交技术说明的日期。 | [Yuanbao-Reranker v1.5: Joint Pruning of FFN Width, Attention Heads, and Layers](https://github.com/Tencent/Tencent-Yuanbao-Reranker-v1.5) · [日期依据](https://github.com/Tencent/Tencent-Yuanbao-Reranker-v1.5/commit/b83f0b59) |

## MiniMax

| 日期 | 类型 | 内容与阅读重点 | 原文 |
| --- | --- | --- | --- |
| 12 月 4 日 | 研究博客与技术报告 | M4 有 **2.74 万亿总参数、每 token 激活 660 亿参数**，支持百万 token 上下文。68 层均使用 MSA2 注意力，MFlashKV 把大部分 KV 缓存移到 SSD，在高带宽显存中保留热块和索引。官网列于 12 月 4 日；技术报告在北京时间 12 月 3 日晚已提交。 | [MiniMax M4: The Intelligence Frontier Under Compute Constraints](https://www.minimax.io/blog/m4) · [固定版本技术报告](https://github.com/MiniMax-AI/MiniMax-M4/blob/8ec83a291b93a335f62850d78fb46895af75c4b7/docs/MiniMax_M4_Technical_Report.pdf) |
| 11 月 26 日 | 视频模型工程介绍 | 文章区分 H3 系列的旗舰、轻量和高速模型。H3-Highspeed 生成 5 秒视频平均约需 11 秒；30 秒指最长可生成的片段长度。 | [The H3 Family: Models, Community, and What's Next](https://www.minimax.io/blog/minimax-h3-family) |
| 11 月 11 日 | 图像模型技术介绍 | H3-Image 结合强化学习、采样步数压缩和部署优化。MiniMax 报告生成一张 4096 × 4096 图像用时不到 10 秒，模型最多可接受 16 张参考图。 | [MiniMax H3-Image: Bringing 4K Image Generation into the 10-Second Era](https://www.minimax.io/blog/minimax-h3-image) |

## OpenAI

| 日期 | 类型 | 内容与阅读重点 | 原文 |
| --- | --- | --- | --- |
| 12 月 3 日 | 对齐研究博客 | 固定测试用于追踪已知失效，部署观测用于检验模型在真实任务中是否也有这些行为，对抗审计主动暴露罕见问题。三种方法各回答一个问题；审计找出一种失效，不能据此估算它在生产环境的发生率。 | [How we measure alignment](https://openai.com/index/how-we-measure-alignment/) |
| 11 月 24 日 | 开发者工程实践 | 演示如何把 Grafana 告警、Kubernetes 运行状态、代码和部署历史交给 Codex 做故障诊断。文章给出从引用证据、提出可回滚变更，到工程师批准、检查恢复信号的完整例子。 | [Production monitoring with Codex](https://developers.openai.com/blog/production-monitoring-with-codex) |
| 11 月 19 日 | 生产系统复盘 | Performance Factory 为每个性能回归创建一条跨会话任务，保存定位证据、候选修复和上线验证。团队称三个多月跟踪了逾 1,700 起调查，其中逾 600 起定位到根因。 | [How OpenAI’s Performance Factory keeps ChatGPT fast](https://openai.com/index/how-openai-performance-factory-keeps-chatgpt-fast/) |

## Google

| 官网日期 | 类型 | 内容与阅读重点 | 原文 |
| --- | --- | --- | --- |
| 12 月 3 日 | Google Research 模型研究，北京时间 12 月 4 日 | MedGemma 2 在虚拟 FHIR 电子病历中执行多步检索、计算和医嘱任务。针对 MedAgentBench，对比相应尺寸的 Gemma 4，26B MoE 和 E4B 的准确率分别**相对提升 6% 和 9%**。这些数字来自模拟电子病历，未衡量临床患者结局。 | [Introducing MedGemma 2: Our most capable open model for health AI developers](https://research.google/blog/introducing-medgemma-2-our-most-capable-open-model-for-health-ai-developers/) |
| 12 月 2 日 | Gemini Audio 团队技术介绍，北京时间 12 月 3 日 | Google 报告 4 Live 对话的首段音频延迟为 **0.39 秒**，前代 3.8 Live 超过 1 秒；官网未给出这一数字的统计分位或硬件条件。翻译模型另测的是启动延迟，从超过 3 秒降至不足 2 秒。 | [Introducing Gemini 4 Live and Gemini 4 Live Translate](https://blog.google/innovation-and-ai/models-and-research/gemini-models/gemini-4-live-gemini-4-live-translate/) |
| 12 月 1 日 | Google DeepMind 科研工具，北京时间 12 月 2 日 | Citation Checker 先查文献条目是否真实，再查原文是否支持具体论断，并定位到 PDF 段落。17 篇论文、969 条引用中，Gemini 4 Argon 在**存在性检查**上取得 90.2% 精确率、70.1% 召回率。论断支持度是另一项任务。 | [Accurate scientific data curation and citation verification with Google Antigravity](https://deepmind.google/blog/scientific-data-curation-citation-verification-with-google-antigravity/) |

## Anthropic 与 Claude Code

| 日期 | 类型 | 内容与阅读重点 | 原文 |
| --- | --- | --- | --- |
| 11 月 25 日 | Anthropic 公共 API 工程 | Messages API 从 Python 迁到 Rust 时，两条实现复用同一次模型推理的输出，工程师借此识别服务行为差异。上线后每请求 CPU 用量约降 **70%**，首 token 延迟中位数约降 **20%**。指标适用于该公共 API 服务。 | [Migrating our Messages API to Rust](https://www.anthropic.com/research/migrating-api-to-rust) |
| 11 月 24 日 | Claude Code 工程指南 | Addy Osmani 介绍如何使用 `/ship` 跟进自己提交的 PR，包括失败检查、合并冲突和评审意见，并区分自动跟进与合并审批。按发文时的版本，Windows 支持发起 PR 和评审，自动跟进尚未启用。 | [A practical guide to shipping with Claude Code](https://claude.dev/blog/the-work-after-you-open-a-pr/) |
| 11 月 16 日 | Claude Code 团队实践 | 文章说明端到端、性质和差分测试各能发现什么。39 条可靠性规则按变更触发，通常实际运行 3 至 10 条；评审从基线分支读取 `REVIEW.md`，避免提交者同时修改自己的判定标准。 | [How the Claude Code team thinks about verification](https://claude.dev/blog/how-the-claude-code-team-thinks-about-verification/) |

**另一个近期线索。** 有媒体在 12 月 3 日报道 DeepSeek 的系统性风险管理政策，并给出官方域名 PDF。核查时该文件返回 HTTP 403，未取得可验证的政策正文。后续可在 DeepSeek 透明度中心核对。 [官方透明度中心](https://www.deepseek.com/transparency/) · [报道及原始链接](https://www.unite.ai/deepseek-requires-safety-margin-for-frontier-open-weight-releases/)
