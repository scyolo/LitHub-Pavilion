# 2026-12-07 大厂技术报告：Agent 应用开发专题

本轮针对「技术报告多、大厂技术文章少」的反馈补采。核查窗口为 **2026 年 12 月 7 日（北京时间）**，重点是 Agent 应用开发：开源框架、设计模式、工程实践与评测。共新增 **90 条第一方资料**，覆盖 18 家机构；所有链接在核验时返回 HTTP 200，发布日取发布方页面自带的 `datePublished`、Release 时间或仓库创建日，逐条记录在 `seeds/industry_report_provenance_20261207.json`。

## 范围与结果

| 口径 | 核查前 | 核查后 | 变化 |
| --- | ---: | ---: | ---: |
| 独立技术资料目录 | 204 | 294 | +90 |
| 技术资料机构 | 29 | 29 | 0 |
| 带「智能体」标签的条目 | 52 | 132 | +80 |
| 官方博客（blog） | 39 | 89 | +50 |
| 代码与权重（code_release） | 11 | 48 | +37 |
| 研究论文（paper） | 39 | 42 | +3 |

技术报告与系统卡数量不变（97 份技术报告、8 份系统卡、8 份模型卡），新增内容全部落在官方博客、代码仓库与论文三类，正是此前偏少的部分。

## 采集口径

- **只收第一方来源**：机构官网、官方博客、官方仓库与 Release、官方模型卡。没有收录媒体报道或二手总结。
- **日期取发布方口径**：文章取页面 `datePublished`；仓库没有发布日期时取 GitHub 仓库创建日（即开源日），并在 provenance 的 `date_used_basis` 写明；arXiv 取 v1 的 UTC 提交日。
- **每条都复核过**：URL 必须返回 200，记录 HTML SHA-256，页面标题与发布日与目录一致；`output/industry-agent-20261207/` 保留了页面正文快照与核验记录（本机忽略目录，不进仓库）。
- **目录仍是元数据索引**：不镜像全文，不进入 SQLite 论文库、静态论文快照或 CCF A/B 统计。

## 一、DeepSeek 开源技术框架与 Agent 工具链

用户反馈里点名的一类：DeepSeek 除了模型技术报告，还开源了训练与推理的基础设施组件，以及面向智能体开发的工具。这些仓库大多没有 arXiv 论文，只有 README、设计文档和发布说明，因此单独成节。

| 机构 | 日期 | 类型 | 条目 | 阅读重点 |
| --- | --- | --- | --- | --- |
| deepseek | 2025-02-24 | 代码与权重 | [Production-tested AI infrastructure tools for efficient AGI development and community-driven innovation](https://github.com/deepseek-ai/open-infra-index) | DeepSeek 开源周索引仓库：2025-02-24 起每日放出一个生产环境组件（FlashMLA、DeepEP、DeepGEMM、DualPipe/EPLB、3FS），并汇总 V3/R1 在线服务数据——单 H800 节点输入 73.7k、输出 14.8k tokens/s，成本利润率 545%。 |
| deepseek | 2025-02-25 | 代码与权重 | [DeepEP: an efficient expert-parallel communication library](https://github.com/deepseek-ai/DeepEP) | MoE 专家并行通信库：提供训练与推理的 all-to-all dispatch/combine 高吞吐算子、解码低延迟算子，支持 FP8 dispatch 与 NVLink/RDMA 跨节点传输，通信内核在运行时编译。 |
| deepseek | 2025-02-26 | 代码与权重 | [DeepGEMM: clean and efficient BLAS kernel library on GPU](https://github.com/deepseek-ai/DeepGEMM) | FP8/FP4/BF16 的 GEMM 算子库，覆盖稠密与 MoE 布局，并含融合通信的 Mega MoE；内核全部运行时 JIT 编译、安装时无需 CUDA 编译，README 记录 2025-04-18 在 H800 上达 1550 TFLOPS。 |
| deepseek | 2025-02-27 | 代码与权重 | [DualPipe: A bidirectional pipeline parallelism algorithm for computation-communication overlap in DeepSeek V3/R1 training](https://github.com/deepseek-ai/DualPipe) | V3/R1 训练使用的双向流水线并行调度：让前向与反向的计算-通信阶段完全重叠，同时减少流水线气泡；仓库给出 DualPipeV 的 V 型调度，以及与 1F1B、ZB1P 的气泡和显存对比。 |
| deepseek | 2025-02-27 | 代码与权重 | [EPLB: Expert Parallelism Load Balancer](https://github.com/deepseek-ai/EPLB) | 专家并行负载均衡器：按预估负载复制高负载专家并打包到各 GPU，提供分层次与全局两种策略，并尽量把同组专家放在同一节点以减少跨节点流量；专家负载预测方法不在仓库范围内。 |
| deepseek | 2025-02-27 | 代码与权重 | [profile-data: Analyze computation-communication overlap in V3/R1](https://github.com/deepseek-ai/profile-data) | 公开 V3/R1 训练与推理框架的 PyTorch Profiler 轨迹，用于查看 DualPipe 等计算-通信重叠策略的实现细节；仓库说明剖析时假设 MoE 路由完全均衡。 |
| deepseek | 2025-02-28 | 代码与权重 | [3FS: A high-performance distributed file system designed to address the challenges of AI training and inference workloads](https://github.com/deepseek-ai/3FS) | 面向 AI 训练与推理的分布式文件系统：分离式架构配合 CRAQ 强一致，180 个存储节点的聚合读带宽约 6.6 TiB/s，GraySort 基准在 25 个存储节点上达 3.66 TiB/min，并承载 KVCache 与检查点。 |
| deepseek | 2025-03-01 | 官方博客 | [Day 6: One More Thing, DeepSeek-V3/R1 Inference System Overview](https://github.com/deepseek-ai/open-infra-index/blob/main/202502OpenSourceWeek/day_6_one_more_thing_deepseekV3R1_inference_system_overview.md) | V3/R1 在线推理系统总览：预填充阶段用 EP32、解码阶段用 EP144，靠双微批与 5 级流水隐藏通信；统计 24 小时内 608B 输入 token 有 56.3% 命中 KV 缓存，单 H800 节点输入约 73.7k、输出约 14.8k tokens/s。 |
| deepseek | 2025-04-14 | 官方博客 | [The Path to Open-Sourcing the DeepSeek Inference Engine](https://github.com/deepseek-ai/open-infra-index/blob/main/OpenSourcing_DeepSeek_Inference_Engine/README.md) | 解释为何不直接开源内部推理引擎：引擎源自一年前的 vLLM 早期分支、与内部集群工具耦合、小团队维护带宽不足；改为把可复用组件拆成独立库回馈上游，并在新模型发布前同步推理工程。 |
| deepseek | 2025-05-14 | 研究论文 | [Insights into DeepSeek-V3: Scaling Challenges and Reflections on Hardware for AI Architectures](https://arxiv.org/abs/2505.09343) | ISCA'25 工业界论文：复盘 V3 在 2048 张 H800 上训练时的内存、算力与互联瓶颈，说明 MLA、MoE、FP8 混合精度与多平面网络拓扑的软硬协同，并讨论低精度计算单元等未来硬件方向。 |
| deepseek | 2025-08-21 | 官方博客 | [DeepSeek-V3.1 Release](https://api-docs.deepseek.com/news/news250821/) | V3.1 发布说明：一个模型支持 Think/Non-Think 两种模式与 128K 上下文，新增 Anthropic API 格式与 Beta 严格函数调用，后训练强化工具使用和多步智能体任务，SWE、Terminal-Bench 成绩提升。 |
| deepseek | 2026-04-27 | 代码与权重 | [Awesome DeepSeek Agent](https://github.com/deepseek-ai/awesome-deepseek-agent) | 把 DeepSeek 模型接入主流智能体与编程助手的官方指南合集，覆盖 Claude Code、Codex、Cline、OpenCode、OpenClaw、Qoder 等 23 款工具，每篇给出安装、配置与首次运行步骤。 |
| deepseek | 2026-09-10 | 代码与权重 | [deepseek-recipe](https://github.com/deepseek-ai/deepseek-recipe) | 把 Messages、Chat Completions、Responses 三种请求统一转成 Conversation，渲染为 DeepSeek V4/V4.1 提示词并编码成 token，再把输出转回对应格式；推理、工具执行与 HTTP 传输由调用方提供。 |
| deepseek | 2026-10-31 | 代码与权重 | [dsh-superagent-prototype: Towards a More Autonomous Agent System](https://github.com/deepseek-ai/dsh-superagent-prototype) | DeepSeek Harness 上的主动式编程智能体参考实现：监听 GitHub（可选飞书），被授权者提需求后开工作项、在独立会话与目录里执行，并以 PR 回到原对话；另有面板标出需要人工介入的事项。 |

## 二、Google 提出的 Agent 设计模式与协议

另一条点名需求：Google 关于「Agent 设计模式」的正式材料。这里要区分两份材料：Google Developers Blog 的《Developer's guide to multi-agent patterns in ADK》（2025-12-16）讲的是 **8 种多智能体模式**；Google Cloud 架构中心的《Choose a design pattern for your agentic AI system》列的是 **11 种模式**——单智能体，加上顺序、并行、循环、评审与批评、迭代改进、协调者、层次任务分解、蜂群这 8 种多智能体模式，再加 ReAct 与人在回路。两份清单口径不同、并不完全重合，现在都已收录。

Google Cloud Blog 的几篇旧文现在只剩 JavaScript 空壳（返回 200 但没有正文和日期），架构指南也换了域名（从 cloud.google.com/blog 迁到 docs.cloud.google.com/architecture），因此本节以 Google Developers Blog 的 sitemap 与架构中心文档为入口重新定位，条目都能取到页面自带的日期。

| 机构 | 日期 | 类型 | 条目 | 阅读重点 |
| --- | --- | --- | --- | --- |
| google | 2025-12-04 | 官方博客 | [Architecting efficient context-aware multi-agent framework for production](https://developers.googleblog.com/en/architecting-efficient-context-aware-multi-agent-framework-for-production/) | 把上下文当作一等系统来设计：单靠更大窗口挡不住成本与延迟上升、无关日志稀释信号等问题，文章介绍 ADK 的上下文栈如何支撑面向生产的多智能体框架。 |
| google | 2025-12-16 | 官方博客 | [Developer’s guide to multi-agent patterns in ADK](https://developers.googleblog.com/en/developers-guide-to-multi-agent-patterns-in-adk/) | Google 开发者博客用 ADK 拆解 8 个多智能体设计模式：从顺序流水线到人在回路，以 SequentialAgent 编排，并用 output_key 把结果写入 session.state 交给下一个智能体。 |
| google | 2026-03-18 | 官方博客 | [Developer’s Guide to AI Agent Protocols](https://developers.googleblog.com/en/developers-guide-to-ai-agent-protocols/) | 把 MCP、A2A、UCP、AP2、A2UI、AG-UI 放进同一张图：用 ADK 从会幻觉的裸模型起步逐层加协议，最终做出能查库存、调供应商智能体、下单付款并渲染仪表盘的餐厅供应链智能体。 |
| google | 2026-04-21 | 官方博客 | [Production-Ready AI Agents: 5 Lessons from Refactoring a Monolith](https://developers.googleblog.com/en/production-ready-ai-agents-5-lessons-from-refactoring-a-monolith/) | 复盘把单体脚本式销售调研智能体 Titanium 重构成 ADK SequentialAgent 的过程：拆成公司调研、检索规划、案例检索、筛选与邮件撰写五个节点，避免单点失败拖垮整条流程。 |
| google | 2026-05-12 | 官方博客 | [Build Long-running AI agents that pause, resume, and never lose context with ADK](https://developers.googleblog.com/en/build-long-running-ai-agents-that-pause-resume-and-never-lose-context-with-adk/) | 以横跨两周的新员工入职协调智能体为例，给出三个架构转变：持久化记忆 schema、事件驱动休眠门控与多智能体委派，取代把全部历史反复塞回提示词的无状态做法。 |
| google | 2026-07-01 | 官方博客 | [Why we built ADK 2.0](https://developers.googleblog.com/en/why-we-built-adk-20/) | ADK 2.0 的设计动机：让模型少做路由、调度与错误处理，改由结构化工作流运行时承担确定性执行，并以任务协作模型衔接智能体的探索性；工作流已先在 Python 上线，随后在 Go 发布。 |
| google | 2026-09-02 | 官方博客 | [4 engineering patterns behind the strongest AI Agents Challenge submissions](https://developers.googleblog.com/en/4-engineering-patterns-behind-the-strongest-ai-agents-challenge-submissions/) | 从 Google for Startups AI Agents Challenge 的数千份提交中提炼 4 个工程模式：双向 MCP、事件驱动并发、同级降级兜底与分层路由，并指出不少「多智能体」实为单模型多段提示。 |
| google | 2026-09-09 | 官方博客 | [The Anatomy of Harness Engineering: How to Evaluate, Iterate, and Guard AI Coding Agents](https://developers.googleblog.com/en/the-anatomy-of-harness-engineering-how-to-evaluate-iterate-and-guard-ai-coding-agents/) | 指出只看 Terminal-Bench、DeepSWE 等端到端基准的分数涨跌无法定位原因，主张用行为评测充当「集成测试」，按期望行为逐条度量编码智能体框架的改进与回归。 |
| google | 2026-10-15 | 官方博客 | [Three layers, one repo: a tour of google/adk-recipes](https://developers.googleblog.com/en/three-layers-one-repo-a-tour-of-googleadk-recipes/) | 介绍 google/adk-recipes 的三层结构：core 参考模式、plugins 垂直技能插件、contrib 可部署服务（覆盖五种语言）；每个配方带 manifest.yaml 与 AGENTS.md，供编码智能体读取使用。 |
| google | 2026-10-15 | 官方博客 | [Evaluating AI agents: moving past the vibe check](https://developers.googleblog.com/en/evaluating-ai-agents-moving-past-the-vibe-check/) | 主张用可重复的评测流水线取代在终端里试几句的「感觉检查」：智能体会陷入重试循环、重复触发工具却仍给出像样答案，必须在开发流程中按行为而非只看最终输出评测。 |
| google | 2026-11-13 | 官方博客 | [Choose a design pattern for your agentic AI system](https://docs.cloud.google.com/architecture/choose-design-pattern-agentic-ai-system) | Google Cloud 架构中心的智能体设计模式指南，共 11 种：单智能体、顺序、并行、循环、评审与批评、迭代改进、协调者、层次任务分解、蜂群、ReAct 与人在回路；文档按任务特征给出选型顺序。 |

11 种模式那一份是后补的：这份架构指南原在 cloud.google.com/blog，现在迁到 docs.cloud.google.com/architecture，页面只标 "Last reviewed 2026-11-13"，没有 datePublished，因此目录按版本日期收录并在 provenance 里写明依据。

## 三、Google 的 Agent 开发套件与智能体产品

与上一节配套的框架、协议与产品发布，按时间排列可以看出 ADK 从 2025 年 4 月开源到 2026 年 7 月发布 2.0 的演进。

| 机构 | 日期 | 类型 | 条目 | 阅读重点 |
| --- | --- | --- | --- | --- |
| google | 2025-03-25 | 代码与权重 | [A2A: an open protocol enabling communication and interoperability between opaque agentic applications](https://github.com/a2aproject/A2A) | A2A 协议的开源仓库：规范、ADR 与治理文档齐备，面向不透明智能体应用之间的通信与互操作；Apache-2.0，仓库主题标注已归属 Linux 基金会。 |
| google | 2025-04-01 | 代码与权重 | [ADK Python: an open-source, code-first Python toolkit for building, evaluating, and deploying AI agents](https://github.com/google/adk-python) | ADK 的 Python 实现：图式工作流运行时支持路由、扇出扇入、循环、重试、状态管理与人在回路，Task API 负责结构化委派；Apache-2.0，模型与部署均不绑定。 |
| google | 2025-04-01 | 代码与权重 | [ADK Recipes: agent recipes, reference patterns and vertical plugins built with ADK](https://github.com/google/adk-recipes) | ADK Recipes：可直接运行的小型智能体示例库，core 目录收录官方策展的规范模式，另有 contrib、plugins 与 tools，作为新项目的起点模板。 |
| google | 2025-04-09 | 官方博客 | [Announcing the Agent2Agent Protocol (A2A)](https://developers.googleblog.com/en/a2a-a-new-era-of-agent-interoperability/) | Google 发布开放协议 A2A（Agent2Agent），让不同厂商、不同框架构建的智能体相互通信协作；发布时有 50 多家技术伙伴及多家咨询与系统集成商参与贡献。 |
| google | 2025-04-09 | 官方博客 | [Agent Development Kit: Making it easy to build multi-agent applications](https://developers.googleblog.com/en/agent-development-kit-easy-to-build-multi-agent-applications/) | Google Cloud NEXT 2025 上开源的 ADK：以分层组合方式构建多智能体应用，覆盖构建、交互、评测、部署四个环节；同一框架也支撑 Agentspace 与客户互动套件中的智能体。 |
| google | 2025-04-17 | 代码与权重 | [Gemini CLI: an open-source AI agent that brings Gemini into your terminal](https://github.com/google-gemini/gemini-cli) | Gemini CLI 仓库：把 Gemini 接入终端的开源智能体，自带 Google 搜索 grounding、MCP 客户端与服务端、扩展机制，仓库含 evals 与集成测试目录，Apache-2.0。 |
| google | 2025-05-05 | 代码与权重 | [ADK Java: an open-source, code-first Java toolkit for building, evaluating, and deploying AI agents](https://github.com/google/adk-java) | ADK 的 Java 实现：以 code-first 方式在 JVM 上构建、评测与部署智能体，与 Python 版共用同一套文档站，Apache-2.0 开源。 |
| google | 2025-05-14 | 官方博客 | [AlphaEvolve: A Gemini-powered coding agent for designing advanced algorithms](https://deepmind.google/blog/alphaevolve-a-gemini-powered-coding-agent-for-designing-advanced-algorithms/) | Gemini 驱动的进化式编码智能体 AlphaEvolve：用自动评估器筛选候选程序，在 Borg 调度上持续回收约 0.7% 的全球算力，并改写矩阵乘法电路、发现新算法。 |
| google | 2025-05-20 | 官方博客 | [What's new with Agents: ADK, Agent Engine, and A2A Enhancements](https://developers.googleblog.com/en/agents-adk-agent-engine-a2a-enhancements-google-io/) | Google I/O 2025 的智能体栈更新：Python ADK 发布 v1.0.0 稳定版，Java ADK 首发 v0.1.0，Vertex AI Agent Engine 新增管理界面，A2A 协议同步增强。 |
| google | 2025-06-25 | 官方博客 | [Gemini CLI: your open-source AI agent](https://blog.google/innovation-and-ai/technology/developers-tools/introducing-gemini-cli-open-source-ai-agent/) | 开源终端智能体 Gemini CLI：Apache-2.0，个人 Google 账号即可免费调用 Gemini 2.5 Pro（100 万 token 上下文），限额为每分钟 60 次、每天 1000 次模型请求，内置 MCP 与 GEMINI.md 配置。 |
| google | 2025-08-06 | 官方博客 | [Jules, our asynchronous coding agent, is now available for everyone.](https://blog.google/innovation-and-ai/models-and-research/google-labs/jules-now-available/) | 异步编码智能体 Jules 结束公测：由 Gemini 2.5 Pro 生成编码计划，测试期累计产生逾 14 万条公开代码改进；新增 GitHub issue 集成与多模态输入。 |
| google | 2025-09-25 | 官方博客 | [Gemini Robotics 1.5 brings AI agents into the physical world](https://deepmind.google/blog/gemini-robotics-15-brings-ai-agents-into-the-physical-world/) | Gemini Robotics 1.5 与 Robotics-ER 1.5：前者是视觉-语言-动作模型，先思考再输出动作；后者推理物理世界并原生调用数字工具，两者配合支撑具身智能体的多步任务。 |
| google | 2025-10-06 | 官方博客 | [Introducing CodeMender: an AI agent for code security](https://deepmind.google/blog/introducing-codemender-an-ai-agent-for-code-security/) | 代码安全智能体 CodeMender：既即时修补新披露漏洞，也主动重写代码消除整类缺陷；六个月内已向开源项目上游提交 72 个安全修复。 |
| google | 2025-10-07 | 官方博客 | [Introducing the Gemini 2.5 Computer Use model](https://blog.google/innovation-and-ai/models-and-research/google-deepmind/gemini-computer-use-model/) | Gemini 2.5 Computer Use 专用模型：通过 computer_use 工具循环输入用户请求、环境截图与操作历史，输出点击、输入、滚动等 UI 动作，可在 AI Studio 与 Vertex AI 调用。 |
| google | 2025-11-13 | 官方博客 | [SIMA 2: A Gemini-Powered AI Agent for 3D Virtual Worlds](https://deepmind.google/blog/sima-2-an-agent-that-plays-reasons-and-learns-with-you-in-virtual-3d-worlds/) | DeepMind 的 SIMA 2：由 Gemini 驱动的虚拟 3D 世界智能体，从执行 600 多项语言指令的技能执行者，升级为能推理目标、与用户对话并自我改进的伙伴。 |
| google | 2025-11-18 | 官方博客 | [Introducing Google Antigravity, a new era in AI-assisted software development](https://antigravity.google/blog/introducing-google-antigravity/) | Google 发布智能体开发平台 Antigravity：在 IDE 之上加入浏览器控制与异步交互，让智能体自主规划并执行端到端软件任务；公测免费，Gemini 3 Pro 有较宽松限额。 |

## 四、Anthropic：Agent 工程方法的一手材料

Anthropic 的工程博客是「怎么把智能体做对」引用最多的一组材料，涵盖工作流与智能体的取舍、上下文工程、工具写法、多智能体系统与评测。

| 机构 | 日期 | 类型 | 条目 | 阅读重点 |
| --- | --- | --- | --- | --- |
| anthropic | 2024-11-25 | 官方博客 | [Introducing the Model Context Protocol](https://www.anthropic.com/news/model-context-protocol) | Anthropic 开源 Model Context Protocol：用统一开放标准替代逐个数据源的自定义集成，同时给出规范与各语言 SDK、Claude Desktop 的本地 MCP 服务器支持，以及 Google Drive、Slack、GitHub、Postgres 等预置服务器。 |
| anthropic | 2024-12-19 | 官方博客 | [Building effective agents](https://www.anthropic.com/research/building-effective-agents) | Anthropic 把智能体系统分为按固定代码路径编排的工作流与由模型自主决策的智能体，主张先用最简单的方案、只在必要时增加复杂度；附录给出工具设计经验，在 SWE-bench 智能体上花在优化工具的时间多于提示词。 |
| anthropic | 2025-02-22 | 代码与权重 | [Claude Code: an agentic coding tool that lives in your terminal](https://github.com/anthropics/claude-code) | Claude Code 官方仓库：终端里的编码智能体，用自然语言执行常规任务、解释代码与处理 git 工作流，提供 curl、Homebrew、WinGet 等安装方式，并承载插件目录与问题反馈。 |
| anthropic | 2025-06-11 | 代码与权重 | [Claude Agent SDK for Python](https://github.com/anthropics/claude-agent-sdk-python) | Claude Agent SDK 的 Python 绑定：安装后自带 Claude Code CLI，用异步 query() 迭代返回消息，以 ClaudeAgentOptions 配置系统提示与最大轮次，可让 Claude 直接调用工具读写文件、执行命令。 |
| anthropic | 2025-06-13 | 官方博客 | [How we built our multi-agent research system](https://www.anthropic.com/research/multi-agent-research-system) | Claude Research 由主智能体规划、并行子智能体搜索：内部评测中 Opus 4 主控配 Sonnet 4 子智能体比单智能体 Opus 4 高 90.2%；token 用量解释 BrowseComp 上 80% 的表现方差，多智能体耗 token 约为对话的 15 倍。 |
| anthropic | 2025-09-11 | 官方博客 | [Writing effective tools for agents — with agents](https://www.anthropic.com/research/writing-tools-for-agents) | Anthropic 总结面向智能体的工具写法：精选该实现的工具、用命名空间划清边界、返回有意义的上下文、为 token 效率优化返回、用提示工程打磨工具描述，并用 Claude Code 对着评测反复优化。 |
| anthropic | 2025-09-29 | 官方博客 | [Building agents with the Claude Agent SDK](https://claude.com/resources/articles/building-agents-with-the-claude-agent-sdk) | Claude Agent SDK 把驱动 Claude Code 的智能体运行时开放为库：给 Claude 一台计算机、自建智能体循环（收集上下文、执行动作、验证结果），并给出测试与持续改进智能体的实践建议。 |
| anthropic | 2025-09-29 | 官方博客 | [Effective context engineering for AI agents](https://www.anthropic.com/research/effective-context-engineering-for-ai-agents) | Anthropic 把上下文工程视为提示工程的延续：推理时持续筛选进入有限上下文窗口的高信噪比 token，范围涵盖系统指令、工具、MCP、外部数据与消息历史，并给出检索与智能体搜索的做法。 |
| anthropic | 2025-10-16 | 官方博客 | [Equipping agents for the real world with Agent Skills](https://www.anthropic.com/research/equipping-agents-for-the-real-world-with-agent-skills) | Agent Skills 把领域流程打包成含 SKILL.md（YAML frontmatter）的目录，智能体按需发现并加载其中的指令、脚本与资源，把通用智能体特化为专用智能体；文中以 PDF 表单填写技能说明构成与评测。 |
| anthropic | 2025-11-04 | 官方博客 | [Code execution with MCP: Building more efficient agents](https://www.anthropic.com/research/code-execution-with-mcp) | 把 MCP 服务器暴露成代码 API，让智能体按需读取工具定义、在执行环境里处理中间结果，避免工具定义与中间结果灌满上下文；文中示例把 token 用量从 15 万降到 2 千，节省 98.7%。 |
| anthropic | 2026-01-09 | 官方博客 | [Demystifying evals for AI agents](https://www.anthropic.com/research/demystifying-evals-for-ai-agents) | Anthropic 拆解智能体评测：区分任务、试次、评分器、轨迹与环境终态，主张先用 20–50 个来自真实失败的任务起步，并说明 pass@k 与 pass^k 回答的是不同问题。 |

## 五、OpenAI：Agents SDK、AgentKit 与 Codex 循环

OpenAI 的智能体材料偏产品与 SDK 文档，其中 Codex 智能体循环和「构建智能体的实践指南」对理解工程结构最有帮助。

| 机构 | 日期 | 类型 | 条目 | 阅读重点 |
| --- | --- | --- | --- | --- |
| openai | 2025-03-11 | 代码与权重 | [OpenAI Agents SDK](https://github.com/openai/openai-agents-python) | OpenAI 的轻量多智能体框架，与模型供应商无关，支持 Responses、Chat Completions 与 100 多个其他模型；核心概念是智能体、沙箱智能体、实时与语音智能体、交接、工具（函数/MCP/托管）、护栏与人机协同。 |
| openai | 2025-03-11 | 官方博客 | [New tools for building agents](https://openai.com/index/new-tools-for-building-agents/) | OpenAI 一次性发布 Responses API（兼取 Chat Completions 的简洁与 Assistants 的工具调用，内置网络搜索、文件搜索与计算机使用）、Agents SDK 与集成追踪观测，用于编排单智能体与多智能体工作流。 |
| openai | 2025-04-07 | 官方博客 | [A practical guide to building agents](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf) | OpenAI 面向产品与工程团队的 34 页智能体构建指南：先最大化单智能体能力再考虑拆分，多智能体分管理器模式与去中心化交接两类，护栏包含越狱防护、相关性校验、PII 过滤与安全分类。 |
| openai | 2025-04-13 | 代码与权重 | [Codex CLI: lightweight coding agent that runs in your terminal](https://github.com/openai/codex) | Codex CLI 的开源仓库（Apache-2.0）：在本地运行的编码智能体，用 curl、npm 或 Homebrew 安装，可读写代码、执行命令并处理 git 工作流，另有 IDE 扩展与云端 Codex Web 的入口说明。 |
| openai | 2025-07-17 | 官方博客 | [Introducing ChatGPT agent: bridging research and action](https://openai.com/index/introducing-chatgpt-agent/) | ChatGPT 智能体把 Operator 的网页操作与 deep research 的信息综合合成一个系统，在自有虚拟计算机上交替推理与行动，执行有后果的动作前请求许可，用户可随时接管或中断；Pro、Plus、Team 用户可选 agent mode。 |
| openai | 2025-10-06 | 官方博客 | [Introducing AgentKit](https://openai.com/index/introducing-agentkit/) | AgentKit 提供可视化编排多智能体工作流的 Agent Builder、嵌入聊天体验的 ChatKit 与统一连接器注册表，并扩展评测与强化微调；官方 2026-06-03 更新称 Agent Builder 与 Evals 自 2026-11-30 起停用。 |
| openai | 2026-01-23 | 官方博客 | [Unrolling the Codex agent loop](https://openai.com/index/unrolling-the-codex-agent-loop/) | OpenAI 拆解 Codex CLI 的智能体循环：把对话历史拼进提示，推理后要么给出助手消息要么请求工具调用，工具输出再拼回提示重新查询，直到模型不再调用工具；并讨论上下文窗口与首轮延迟等性能取舍。 |

## 六、国内大厂的 Agent 框架

阿里、字节、腾讯、华为、百度、智谱、月之暗面、MiniMax 与上海人工智能实验室的开源框架与平台。国内框架多数以仓库为主，日期取仓库创建日（即开源日），已在 provenance 中逐条注明。

| 机构 | 日期 | 类型 | 条目 | 阅读重点 |
| --- | --- | --- | --- | --- |
| zhipu | 2023-07-28 | 代码与权重 | [AgentBench: A Comprehensive Benchmark to Evaluate LLMs as Agents (ICLR'24)](https://github.com/THUDM/AgentBench) | 智谱与清华推出的「LLM 作为智能体」评测基准（ICLR'24）；当前仓库是函数调用版本，整合多任务多轮智能体强化学习框架 AgentRL，为 alfworld、dbbench、知识图谱、OS 交互与 webshop 提供容器化部署。 |
| shanghaiai | 2023-08-20 | 代码与权重 | [Lagent: A lightweight framework for building LLM-based agents](https://github.com/InternLM/lagent) | 上海人工智能实验室的轻量智能体框架，借 PyTorch 的分层思想：把智能体当作层来组合，用 AgentMessage 传递消息，前向调用时自动写入记忆，从而以 Python 风格搭建多智能体应用。 |
| alibaba | 2023-09-22 | 代码与权重 | [Qwen-Agent: A framework for developing LLM applications based on the instruction following, tool usage, planning and memory capabilities of Qwen](https://github.com/QwenLM/Qwen-Agent) | 通义 Qwen 团队的智能体应用开发框架，基于 Qwen 的指令跟随、工具调用、规划与记忆能力，自带 Browser Assistant、Code Interpreter 等示例，并作为 Qwen Chat 的后端。 |
| baidu | 2023-12-05 | 代码与权重 | [appbuilder-sdk, 千帆AppBuilder-SDK帮助开发者灵活、快速的搭建AI原生应用](https://github.com/baidubce/app-builder) | 百度智能云千帆 AppBuilder 的客户端 SDK，提供 40+ 生态组件、知识库管理，以及 Message、Component、AgentRuntime 三级工作流抽象，可把 AgentRuntime 部署成 Flask+gunicorn 接口或 Chainlit 对话前端。 |
| alibaba | 2024-01-12 | 代码与权重 | [AgentScope: Build and run agents you can see, understand and trust](https://github.com/agentscope-ai/agentscope) | 阿里 AgentScope 2.0 定位生产可用的智能体框架，不用固定提示词和强编排约束模型，而依赖模型自身推理与工具调用；含 TeamPipeline 委派、SOP 多步任务、模型路由与 WebRTC 实时语音。 |
| shanghaiai | 2024-07-28 | 代码与权重 | [MindSearch: An LLM-based Multi-agent Framework of Web Search Engine](https://github.com/InternLM/MindSearch) | 上海人工智能实验室的深度搜索多智能体框架，模拟人的思维把问题拆成多路查询并发检索；2024/11/05 起基于 Lagent v0.5 重构智能体模块以提升并发，界面同时展示多个查询的搜索过程。 |
| bytedance | 2024-12-04 | 代码与权重 | [Eino: The ultimate LLM/AI application development framework in Go](https://github.com/cloudwego/eino) | 字节 CloudWeGo 的 Go 语言 LLM 应用框架，借鉴 LangChain 与 Google ADK 但遵循 Go 惯例：提供 ChatModel、Tool、Retriever 等组件，含工具调用与多智能体协作的 ADK，以及把组件编排成图与工作流的能力。 |
| bytedance | 2025-01-19 | 代码与权重 | [UI-TARS-desktop: The Open-Source Multimodal AI Agent Stack: Connecting Cutting-Edge AI Models and Agent Infra](https://github.com/bytedance/UI-TARS-desktop) | 字节 TARS 多模态智能体栈，含 Agent TARS 与 UI-TARS Desktop：前者以 CLI 与 Web UI 提供 GUI Agent 与视觉能力并接入 MCP 工具，后者是基于 UI-TARS 模型的桌面 GUI 智能体，提供本地与远程电脑、浏览器操作器。 |
| bytedance | 2025-05-07 | 代码与权重 | [DeerFlow: An open-source long-horizon SuperAgent harness that researches, codes, and creates](https://github.com/bytedance/deer-flow) | 字节开源的长程 SuperAgent harness，用沙箱、记忆、工具、技能、子智能体与消息网关编排任务，处理从几分钟到数小时的工作；2.0 为完全重写，与 1.x 不共享代码。 |
| bytedance | 2025-06-24 | 代码与权重 | [Coze Loop: Next-generation AI Agent Optimization Platform](https://github.com/coze-dev/coze-loop) | 面向智能体开发与运营的开源平台版，提供从开发、调试、评测到监控的全生命周期管理；prompt 模块支持编写、调试、优化与版本管理，商业版的基础模块以开源形式放出。 |
| alibaba | 2025-06-26 | 代码与权重 | [Qwen Code: An open-source AI coding agent that lives in your terminal](https://github.com/QwenLM/qwen-code) | Qwen 团队的终端编码智能体，1.0 Preview 把 Qoder 与 Qwen Code 的 agent harness 能力合并开源；内置 Auto-Memory、Skills、SubAgents 与 MCP，支持 OpenAI、Anthropic、Gemini、Qwen 多协议。 |
| bytedance | 2025-06-26 | 代码与权重 | [Coze Studio: An AI agent development platform with all-in-one visual tools, simplifying agent creation, debugging, and deployment](https://github.com/coze-dev/coze-studio) | 字节把扣子开发平台的核心引擎开源：可视化搭建、调试、部署智能体，覆盖 prompt、RAG、插件与工作流四项核心能力；官方称原平台已服务数万家企业与数百万开发者。 |
| alibaba | 2025-07-22 | 官方博客 | [Qwen3-Coder: Agentic Coding in the World](https://qwenlm.github.io/blog/qwen3-coder/) | Qwen3-Coder-480B-A35B 是 480B 参数、35B 激活的 MoE 代码模型，原生 256K 上下文可扩至 1M；预训练 7.5T token 中代码占 70%，后训练用长程 Agent RL 训练多轮工具交互。 |
| tencent | 2025-07-22 | 代码与权重 | [WeKnora: Open-source LLM knowledge platform: turn raw documents into a queryable RAG, an autonomous reasoning agent, and a self-maintaining Wiki](https://github.com/Tencent/WeKnora) | 腾讯开源的企业文档知识框架，在同一知识库上并行提供 RAG 检索、多步推理智能体与自维护 Wiki；技能跑在 Docker、E2B、Cube 沙箱，可经 BrowserSkill 操作用户本机浏览器，并接入带 OAuth 的外部 MCP 服务。 |
| tencent | 2025-08-21 | 代码与权重 | [Youtu-Agent: Scaling Agent Productivity with Automated Generation and Hybrid Policy Optimization](https://github.com/TencentCloudADP/youtu-agent) | 腾讯优图的智能体框架，基于 openai-agents 构建：用开源模型在 WebWalkerQA 达 71.47%、GAIA 达 72.8%；提供工作流与 Meta-Agent 两种自动生成范式，工具合成成功率超 81%，并有免训练的经验学习。 |
| minimax | 2025-10-27 | 官方博客 | [MiniMax M2 & Agent: Ingenious in Simplicity](https://www.minimax.io/news/minimax-m2) | MiniMax 开源 M2 并同步推出 MiniMax Agent：模型价格约为 Claude Sonnet 的 8%、速度约两倍，面向长链路工具调用，可协调 Shell、浏览器、Python 解释器与各类 MCP 工具；文中称内部已用智能体处理编程、调研与简历筛选。 |
| huawei | 2026-02-26 | 代码与权重 | [openJiuwen agent-core: complete SDK capabilities for AI Agent development, running, optimization and evolution](https://github.com/openJiuwen-ai/agent-core) | openJiuwen 的 Python 智能体 SDK，内置支持异步 IO 与流式的高性能运行时，可保存智能体状态并从断点恢复；同一会话可在多条工作流间切换，另提供 prompt 自动优化与全链路可观测。 |
| moonshot | 2026-05-22 | 代码与权重 | [Kimi Code CLI — The Starting Point for Next-Gen Agents](https://github.com/MoonshotAI/kimi-code) | 月之暗面的终端编码智能体，单二进制分发、无需 Node.js，启动即用的 TUI；可读写代码、执行 shell、检索文件、抓取网页并按反馈决定下一步，默认配 Kimi 模型，也可换成其他兼容服务商。 |

## 七、微软、AWS、NVIDIA、Meta 与 Mistral

这几家的材料集中在框架合并（AutoGen 与 Semantic Kernel 并入 Agent Framework）、托管运行时与可观测性上，另有两篇值得单独读的工程复盘。

| 机构 | 日期 | 类型 | 条目 | 阅读重点 |
| --- | --- | --- | --- | --- |
| microsoft | 2023-08-18 | 代码与权重 | [AutoGen](https://github.com/microsoft/autogen) | 微软的多智能体编程框架，智能体可自主行动或与人类协同；仓库现已归档、不再维护，官方建议新项目改用 Microsoft Agent Framework 并提供了迁移指南。 |
| microsoft | 2024-11-07 | 研究论文 | [Magentic-One: A Generalist Multi-Agent System for Solving Complex Tasks](https://arxiv.org/abs/2411.04468) | 微软开源的通用多智能体系统：由 Orchestrator 主智能体规划、跟踪进度并在出错时重规划，调度操作浏览器、导航本地文件、编写并执行 Python 代码的专用智能体，在 GAIA、AssistantBench、WebArena 上取得与当时最优统计相当的成绩。 |
| nvidia | 2025-03-06 | 代码与权重 | [NVIDIA NeMo Agent Toolkit](https://github.com/NVIDIA/NeMo-Agent-Toolkit) | NVIDIA 以 Apache-2.0 开源的智能体工具库，用 nat 命令行与 workflow.yml 声明工具、模型与工作流，可跨 LangChain、CrewAI 等框架接入仪表化与可观测能力；官方已宣布 2026 年 10 月起弃用，建议迁移到 NeMo Relay、Helix 或 Fabric。 |
| amazon | 2025-05-16 | 官方博客 | [Introducing Strands Agents, an Open Source AI Agents SDK](https://aws.amazon.com/blogs/opensource/introducing-strands-agents-an-open-source-ai-agents-sdk/) | AWS 开源的智能体 SDK 走模型驱动路线：开发者只定义提示词与工具清单，由模型自己规划、串接思考、调用工具并反思；可通过 LiteLLM 接入 Bedrock、Anthropic、Ollama、Meta 等模型，Amazon Q Developer、AWS Glue 等团队已在生产使用。 |
| mistral | 2025-05-27 | 官方博客 | [Build AI agents with the Mistral Agents API](https://mistral.ai/news/agents-api/) | Mistral 推出 Agents API，在 Chat Completion 之上提供代码执行、图像生成、文档库、网页搜索等内置连接器、跨会话持久记忆与智能体编排；官方称接上网页搜索后 Mistral Large 与 Medium 在 SimpleQA 上从 23%、22.08% 升到 75%、82.32%。 |
| amazon | 2025-07-16 | 官方博客 | [Introducing Amazon Bedrock AgentCore: Securely deploy and operate AI agents at any scale (preview)](https://aws.amazon.com/blogs/aws/introducing-amazon-bedrock-agentcore-securely-deploy-and-operate-ai-agents-at-any-scale/) | Amazon Bedrock AgentCore 预览发布，把智能体生产化所需的基础设施拆成七项服务：Runtime 会话隔离运行时、Memory、Observability、Identity、Gateway、Browser 与 Code Interpreter，可搭配任意框架与模型使用。 |
| meta | 2025-09-22 | 研究论文 | [ARE: scaling up agent environments and evaluations](https://ai.meta.com/research/publications/are-scaling-up-agent-environments-and-evaluations/) | Meta 提出智能体研究环境 ARE，用统一抽象批量构建带各自规则、工具、内容与验证器的环境，并在其上发布 Gaia2 基准（800 个场景、10 个宇宙）；Gaia2 异步运行，暴露静态评测看不到的失败模式，实验显示没有系统在全能力谱上占优。 |
| microsoft | 2025-10-01 | 官方博客 | [Introducing Microsoft Agent Framework: The Open-Source Engine for Agentic AI Apps](https://devblogs.microsoft.com/foundry/introducing-microsoft-agent-framework-the-open-source-engine-for-agentic-ai-apps/) | 微软开源智能体框架把 Semantic Kernel 的企业级基础与 AutoGen 的多智能体编排合并成一个 SDK 与运行时，内置 MCP、A2A、OpenAPI 互操作，并提供可观测性、审批、长时运行持久化等生产特性。 |
| microsoft | 2026-02-12 | 官方博客 | [AI agent orchestration patterns](https://learn.microsoft.com/en-us/azure/architecture/ai-ml/guide/ai-agent-design-patterns) | Azure 架构中心把多智能体编排归纳为顺序、并发、群聊、移交与 magentic 五种模式，并强调先判断是否真的需要多智能体：直接模型调用、单智能体加工具、多智能体三级复杂度应按需递增。 |
| mistral | 2026-09-09 | 官方博客 | [Modernizing complex legacy code with AI agents](https://mistral.ai/news/legacy-code-modernization/) | Mistral 为一家欧洲能源运营商把 4 万行 Fortran 77 水库模拟器迁移到 C++：先用智能体补齐文档，再建数值一致性校验（parity harness），最后以结构化工作流加人工审查推进；结论是先保证数值一致，再谈迁移。 |
| microsoft | 2026-09-24 | 官方博客 | [What’s new in Microsoft Agent Framework: Interactive experiences, memory, and resilient execution](https://devblogs.microsoft.com/agent-framework/interactive-experiences-memory-and-resilient-execution/) | 微软智能体框架 2026 年 9 月更新：用 AG-UI 事件协议把智能体接入 CopilotKit、Blazor 等前端，补充跨会话记忆、工作流检查点与恢复、审批连续性，以及 Hyperlight 沙箱中的 CodeAct 代码执行。 |
| nvidia | 2026-09-30 | 官方博客 | [Tracing Agent Harness Behavior with NVIDIA NeMo Relay](https://developer.nvidia.com/blog/tracing-agent-harness-behavior-with-nvidia-nemo-relay/) | NeMo Relay 为智能体运行提供统一可观测层，采集有序生命周期事件与结构化轨迹：Hermes 原生输出 ATOF 事件流、ATIF 逐步轨迹与带 OpenInference 标签的 OpenTelemetry span；ToolPerf 案例用 108 次运行对比发现 Qwen Coder 30B 修好更多任务，但调用、数据与延迟同时上升。 |
| nvidia | 2026-11-04 | 官方博客 | [Use NVIDIA NeMo to Turn Agent Failures into Tests and Harness Fixes](https://developer.nvidia.com/blog/use-nvidia-nemo-to-turn-agent-failures-into-tests-and-harness-fixes/) | NVIDIA 用 NeMo Compass 把线上智能体的执行轨迹归并成可复现问题，再用 NeMo Eval Author 生成 Harbor 或 NeMo Gym 格式的评测；Dassault Systèmes 案例中畸形工具调用从 142 次降到 0，评测得分相对提升 28%，每次运行工具调用减少 35%。 |
| microsoft | 2026-11-25 | 官方博客 | [Microsoft Agent Framework repository update](https://devblogs.microsoft.com/agent-framework/microsoft-agent-framework-repository-update/) | 微软披露 11 月 17 日 PyPI 上 agent-framework 的 1.26.1、1.26.2 两个 Python 版本未经授权上传、内含窃取凭据的代码，已下架；仓库临时下线后于 11 月 30 日恢复，1.26.0 及更早版本不受影响。 |

## 八、评测与治理：可以横向对照的几条线

新增条目里评测类分散在各家，单独列一张索引方便对照。它们对「怎样判断一个智能体是否变好」给出了不同答案：Anthropic 主张先定义行为再建流水线，Google 主张把行为评测当集成测试，NVIDIA 把线上失败轨迹转成可复现用例，Meta 用可批量构建的环境来扩展评测规模。

| 机构 | 日期 | 条目 | 看点 |
| --- | --- | --- | --- |
| anthropic | 2026-01-09 | [Demystifying evals for AI agents](https://www.anthropic.com/research/demystifying-evals-for-ai-agents) | Anthropic 对智能体评测的定义、常见失败与流水线组织方式 |
| google | 2026-10-15 | [Evaluating AI agents: moving past the vibe check](https://developers.googleblog.com/en/evaluating-ai-agents-moving-past-the-vibe-check/) | 用 60 分钟给 LangGraph 智能体搭评测流水线，替代「感觉检查」 |
| google | 2026-09-09 | [The Anatomy of Harness Engineering: How to Evaluate, Iterate, and Guard AI Coding Agents](https://developers.googleblog.com/en/the-anatomy-of-harness-engineering-how-to-evaluate-iterate-and-guard-ai-coding-agents/) | 把行为评测当作编码智能体框架的集成测试 |
| nvidia | 2026-11-04 | [Use NVIDIA NeMo to Turn Agent Failures into Tests and Harness Fixes](https://developer.nvidia.com/blog/use-nvidia-nemo-to-turn-agent-failures-into-tests-and-harness-fixes/) | 把线上失败轨迹转成可复现评测（Dassault 案例：畸形工具调用 142 → 0） |
| zhipu | 2023-07-28 | [AgentBench: A Comprehensive Benchmark to Evaluate LLMs as Agents (ICLR'24)](https://github.com/THUDM/AgentBench) | LLM-as-Agent 评测基准（ICLR'24），现含函数调用版本与 AgentRL |
| meta | 2025-09-22 | [ARE: scaling up agent environments and evaluations](https://ai.meta.com/research/publications/are-scaling-up-agent-environments-and-evaluations/) | ARE 环境抽象与 Gaia2 基准（800 场景、10 个宇宙） |
| microsoft | 2024-11-07 | [Magentic-One: A Generalist Multi-Agent System for Solving Complex Tasks](https://arxiv.org/abs/2411.04468) | 通用多智能体系统与 GAIA／AssistantBench／WebArena 评测口径 |

## 九、未收录与后续缺口

- **Google Cloud Blog 的设计模式正文页**：`cloud.google.com/blog/...` 的若干候选（design pattern、context engineering、agent ops）现在返回 200 但只有 JavaScript 空壳，既无正文也无日期，按规则不收录；改用 Google Developers Blog 的 sitemap 找到了正文与日期。
- **Kaggle 白皮书**：Agents／Agents Companion 页面可访问但没有机器可读发布日期，暂不收录。
- **无日期的文档站**：腾讯 ADP、华为 AgentArts、百度 AppBuilder、Mistral docs、OpenAI Agents 文档站都是文档而非公告，取不到发布日期，本轮未收。
- **已失效链接**：智谱 AutoGLM 与 z.ai 博客（404／空壳）、`MiniMax-AI/MiniMax-Agent`（404）、NVIDIA NeMo Agent Toolkit 发布博客（404）、Meta ARE 博客（404）。
- **同源去重**：`MoonshotAI/kimi-cli` 已归档，改收其后继 `kimi-code`；Strands 的 `sdk-python` 改名 `harness-sdk`，只收发布文；Semantic Kernel 已并入 Agent Framework，未单独收录；`bytedance/agent-tars` 与 `UI-TARS-desktop` 是同一仓库，只收一条。
- **下一批候选**：Anthropic「Introducing advanced tool use on the Claude Developer Platform」（2025-11-24，已核验 200）、Google A2UI 与 A2A Extensions（2025-12 与 2025-09）、NVIDIA NeMo Gym、AWS AgentCore GA 专文、Microsoft Foundry 托管智能体隔离文。

## 完整性与发布状态

- `seeds/industry_reports.csv`：204 → 294 条；`seeds/industry_orgs.csv` 更新 7 家机构的说明，机构数不变。
- `seeds/industry_report_provenance_20261207.json`：90 条逐条记录元数据来源、HTML SHA-256、日期依据与去重结论。
- `frontend/static/industry.json`：由 `backend/scripts/build_industry_data.py` 重建，294 条、29 家机构、最新日期 2026-12-04。
- 后端 `backend/tests/test_industry_data.py` 更新计数断言（294 条、google 49／deepseek 46）；`pytest tests/test_industry_data.py` 7 项通过，完整后端套件 `pytest` 1353 项通过，`ruff check app scripts tests --select F,E9` 通过。
- 前端 `Industry` 页面把专题标签从「Agent 技术文章」改为「Agent 开发」，并在概览里给出 Agent 开发条目数；`npm test` 365 项通过（44 个测试文件），`npm run build` 通过。
- 复核脚本 `output/industry-agent-20261207/audit.py` 对 90 条链接逐个重抓：全部返回 200；8 条 DeepSeek 仓库的目录日期取官方开源周公告日，因此不在仓库页面上出现，已在 provenance 说明；其余条目的页面文本都能对上目录日期。
- 同日另有第二批 56 条（A2UI、A2A 扩展、ADK Go 2.0、语音与用户模拟评测、国内平台文档、AWS／Microsoft／Mistral 11–12 月发布），见 [industry-agent-development-20261207b.md](industry-agent-development-20261207b.md)；provenance 文件覆盖两批共 146 条。
- 本轮不改数据库、论文快照与部署分支；记录生成时改动尚未提交、推送或部署。
