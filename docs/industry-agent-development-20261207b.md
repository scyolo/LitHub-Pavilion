# 2026-12-07 大厂技术报告：Agent 应用开发专题（第二批）

这是同日第一批（90 条）之后的续采，共新增 **56 条第一方资料**，覆盖 18 家机构。第一批重点补的是 DeepSeek 开源框架、Google 的 Agent 设计模式与 Anthropic/OpenAI 的工程方法；第二批补的是后续候选（A2UI、A2A 扩展、ADK Go 2.0、语音与用户模拟评测）、国内大厂的平台文档与 Release、以及 2026 年 11–12 月 AWS／Microsoft／Mistral 的智能体平台发布。

目录合计从 204 条增至 **351 条**（含同日补录的 1 条 Google 架构指南），带「智能体」标签的条目从 52 条增至 **189 条**；机构数仍为 29 家——本批覆盖其中 18 家，快手是首次进入这个专题（它在目录里原本只有一条推荐系统论文）。

## 范围与结果

| 口径 | 第一批后 | 第二批后 | 变化 |
| --- | ---: | ---: | ---: |
| 独立技术资料目录 | 294 | 351 | +57 |
| 带「智能体」标签的条目 | 132 | 189 | +57 |
| 官方博客（blog） | 89 | 132 | +43 |
| 代码与权重（code_release） | 48 | 58 | +10 |
| 研究论文（paper） | 42 | 46 | +4 |

## 采集口径（与第一批相同）

- 只收第一方来源；日期取发布方口径（页面 `datePublished`、Release 的 `datetime`、arXiv v1 提交日、仓库创建日），逐条写入 `seeds/industry_report_provenance_20261207.json`。
- 每条 URL 核验返回 200 并记录 HTML SHA-256；同一发布的论文／仓库／公告只收一条，避免主题重复。
- 关于 X（Twitter）上的技术分析帖：本轮无法直接读取 X 的内容（站点对未登录抓取返回 JavaScript 空壳，镜像与 syndication 接口被限流），因此改为用各家的官方 RSS、sitemap 与 Release 页定位对应原文；如果帖子指向的具体文章不在下表，请把帖子链接或正文发我，我可以按图索骥补录。

## 分机构清单

| 机构 | 日期 | 类型 | 条目 | 阅读重点 |
| --- | --- | --- | --- | --- |
| google | 2025-09-09 | 官方博客 | [A2A Extensions: Empowering Custom Agent Functionality](https://developers.googleblog.com/en/a2a-extensions-empowering-custom-agent-functionality/) | A2A 用扩展机制补充核心协议之外的能力：智能体在 Agent Card 中声明所支持的扩展 URI，即可加入时间戳、链路追踪、延迟广播等自定义功能。文中给出 traceability 扩展的 ResponseTrace 结构与 Twilio 延迟扩展案例。 |
| google | 2025-11-07 | 官方博客 | [Announcing User Simulation in ADK Evaluation](https://developers.googleblog.com/announcing-user-simulation-in-adk-evaluation/) | ADK 评测新增 User Simulation：不再逐轮写死 user_input 与 expected_output，而是给出 starting_prompt 与自然语言的 conversation_plan，由 LLM 动态生成用户侧对话，评估智能体能否达成意图，对行为微调更鲁棒。 |
| google | 2025-12-15 | 官方博客 | [Introducing A2UI: An open project for agent-driven interfaces](https://developers.googleblog.com/en/introducing-a2ui-an-open-project-for-agent-driven-interfaces/) | Google 开源 A2UI：智能体以声明式消息而非 HTML/JS 描述界面，编排智能体与远程 A2A 子智能体都只发送 UI 布局，由宿主应用用 Lit、Angular、Flutter 渲染器呈现，避免 iframe 沙箱。项目处于早期阶段。 |
| google | 2026-03-25 | 官方博客 | [Closing the knowledge gap with agent skills](https://developers.googleblog.com/en/closing-the-knowledge-gap-with-agent-skills/) | Google DeepMind 为 Gemini API 写了一个 agent skill，并用 117 条提示词做对照评测：未启用时 Gemini 3.0 Pro/Flash 通过率仅 6.8%、3.1 Pro 为 28%，启用后多数领域大幅提升，最弱的 SDK 使用类也有 95%。作者同时指出 skill 缺少更新机制。 |
| google | 2026-04-14 | 官方博客 | [Build Better AI Agents: 5 Developer Tips from the Agent Bake-Off](https://developers.googleblog.com/en/build-better-ai-agents-5-developer-tips-from-the-agent-bake-off/) | Google Cloud AI Agent Bake-Off 复盘出 5 条工程经验：把智能体拆成由 supervisor 路由的专精子智能体（某队处理时间从 1 小时降到 10 分钟）、假设 harness 随时会被新模型取代、多模态当原生能力、按场景选 MCP/A2A/A2UI 等协议。 |
| google | 2026-04-15 | 官方博客 | [Subagents have arrived in Gemini CLI](https://developers.googleblog.com/en/subagents-have-arrived-in-gemini-cli/) | Gemini CLI 引入子智能体：主会话作为编排者，把复杂或高量任务交给拥有独立上下文窗口、系统指令和工具集的专家智能体，其数十次工具调用只回传一份摘要，从而并行执行并避免上下文污染。自定义子智能体用带 YAML frontmatter 的 Markdown 定义。 |
| google | 2026-06-17 | 官方博客 | [Announcing the Agentic Resource Discovery specification](https://developers.googleblog.com/announcing-the-agentic-resource-discovery-specification/) | Google 发布 Agentic Resource Discovery 开放规范，用 catalogs 与 registries 两个原语解决跨组织的工具、技能与智能体发现：提供方在自有域名固定路径托管 ai-catalog.json，域名即信任根基，注册表抓取索引后由智能体用原生协议直连。 |
| google | 2026-06-18 | 官方博客 | [How A2A is Building a World of Collaborative Agents](https://developers.googleblog.com/en/how-a2a-is-building-a-world-of-collaborative-agents/) | A2A 推出一周年回顾：文章对比 REST API 与智能体协作，强调黑盒交接保护内部数据、避免上下文污染、动态自主与工作负载分摊，并以蛋白质结构预测智能体 FoldRun 为例说明如何把 A2A 同伴接入 Gemini Enterprise。 |
| google | 2026-06-30 | 官方博客 | [Build reliable multi-agent applications with ADK Go 2.0](https://developers.googleblog.com/announcing-adk-go-20/) | ADK for Go 2.0 把智能体应用描述为由节点和边组成的图，交给调度器并发执行、持久化状态、等待人工审批并在进程重启后恢复；human-in-the-loop 成为内置原语，单智能体与整张图共用同一套节点运行时。 |
| google | 2026-08-24 | 官方博客 | [How to Evaluate Live & Voice Agents in ADK](https://developers.googleblog.com/how-to-evaluate-live-voice-agents-in-adk/) | ADK 把实时评测扩展到语音智能体：模拟用户以音频说出每轮话语，系统对语音回复打分，并与文本智能体共用同一套评测循环；示例用三个 gemini-live-2.5-flash-native-audio 单任务智能体串成图，中途插入工具调用。 |
| amazon | 2025-10-13 | 官方博客 | [Make agents a reality with Amazon Bedrock AgentCore: Now generally available](https://aws.amazon.com/blogs/machine-learning/amazon-bedrock-agentcore-is-now-generally-available/) | Bedrock AgentCore 正式可用：为智能体提供运行时、工具与记忆、身份与网关、可观测等模块，可选任意模型与框架；官方称 AgentCore SDK 下载已超过一百万次，目标是把智能体从试点推进到生产。 |
| amazon | 2026-02-03 | 官方博客 | [AI agents in enterprises: Best practices with Amazon Bedrock AgentCore](https://aws.amazon.com/blogs/machine-learning/ai-agents-in-enterprises-best-practices-with-amazon-bedrock-agentcore/) | AWS 总结企业落地智能体的九条实践：先锁定单一场景，写清智能体能做与不能做、语气、每个工具与参数的语义，并准备覆盖常见问题与边界情况的基准问题集，再逐步扩展范围。 |
| amazon | 2026-03-18 | 官方博客 | [Evaluating AI agents for production: A practical guide to Strands Evals](https://aws.amazon.com/blogs/machine-learning/evaluating-ai-agents-for-production-a-practical-guide-to-strands-evals/) | AWS 介绍 Strands Evals：针对智能体输出的非确定性，提供内置评估器、多轮用户模拟与报告，用来检查是否调对工具、回答是否有用、是否把用户带向目标，并给出把评估接进开发流程的实践方式。 |
| amazon | 2026-11-19 | 官方博客 | [Enable AI agents to pay for AWS Marketplace x402 products with Amazon Bedrock AgentCore payments](https://aws.amazon.com/blogs/machine-learning/enable-ai-agents-to-pay-for-aws-marketplace-x402-products-with-amazon-bedrock-agentcore-payments/) | Bedrock AgentCore payments 支持 AWS Marketplace：智能体可发现并购买 x402 计价的 API、数据与内容，按美元计入开发者的 AWS 账单，无需稳定币钱包或 API key；文章用研究智能体演示按次付费并给出带引用的答案。 |
| amazon | 2026-11-20 | 官方博客 | [Cut self-hosted LLM cost and latency with the distributed KV caching agent skill](https://aws.amazon.com/blogs/machine-learning/cut-self-hosted-llm-cost-and-latency-with-the-distributed-kv-caching-agent-skill/) | AWS 把基于 ElastiCache 的分布式 KV 缓存封装成 agent skill：官方称自托管 LLM 推理成本最多降低 40%、首 token 延迟最多降低 80%，技能可直接接入编码智能体复用同一套缓存配置。 |
| amazon | 2026-12-01 | 官方博客 | [AWS builds for more ambitious agents](https://aws.amazon.com/blogs/aws/aws-builds-for-more-ambitious-agents/) | AWS 在 re:Invent 2026 发布面向智能体的更新：Bedrock 上的 Ergo 模型在 DeepSWE、AutomationBench-AA 与 Terminal-Bench Science 0.1 上表现突出，输出超过每秒 400 token，定价为每百万输入/输出 token 1 与 3 美元。 |
| amazon | 2026-12-02 | 官方博客 | [AWS helps agents do more with your data](https://aws.amazon.com/blogs/aws/aws-helps-agents-do-more-with-your-data/) | AWS 在 re:Invent 2026 把数据层改造成面向智能体的底座：数据库侧让 Amazon Aurora 适配智能体工作负载，分析侧把 DuckDB 引入 AWS，并补充业务语义，使智能体可快速建库改表、并发发起大量小查询。 |
| microsoft | 2026-03-16 | 官方博客 | [Foundry Agent Service is GA: private networking, Voice Live, and enterprise-grade evaluations](https://devblogs.microsoft.com/foundry/foundry-agent-service-ga/) | Foundry Agent Service 正式可用：运行时基于 Responses API，与 OpenAI 智能体线格式兼容；支持自带 VNet 且无公网出口、MCP 的四种身份认证、语音实时对话，以及可接入 Azure Monitor 的持续评测。 |
| microsoft | 2026-04-22 | 官方博客 | [Introducing the new hosted agents in Foundry Agent Service: secure, scalable compute built for agents](https://devblogs.microsoft.com/foundry/introducing-the-new-hosted-agents-in-foundry-agent-service-secure-scalable-compute-built-for-agents/) | Foundry Agent Service 推出托管智能体（公开预览）：每个会话独占一个带持久文件系统的沙箱，采用虚拟机管理程序级隔离而非进程隔离，配合内置身份与缩容到零，让智能体能读写文件、执行代码并长期运行。 |
| microsoft | 2026-11-18 | 官方博客 | [What is new in Foundry Agent Service at Ignite 2026](https://devblogs.microsoft.com/foundry/whats-new-in-foundry-agent-service-at-ignite-2026/) | Ignite 2026 的 Foundry Agent Service 更新覆盖构建、部署与运营三段生命周期：智能体语音对话正式可用，托管智能体可在企业控制下规模化部署，并可带入 Microsoft 365 工作流。 |
| microsoft | 2026-11-18 | 官方博客 | [Hosted agents in Foundry Agent Service at Ignite 2026: from pilot to production inside your enterprise](https://devblogs.microsoft.com/foundry/hosted-agents-foundry-agent-service-ignite-2026/) | Foundry Agent Service 的托管智能体在 Ignite 2026 调整了子网规划：/24 子网的并发会话估算从约 250 提升到约 60,000，最小的 /27 也规划到约 7,500，缓解企业 IP 规划与并发上限的冲突。 |
| microsoft | 2026-11-18 | 官方博客 | [Build once, reuse across your agent fleet: Tools and Toolboxes in Foundry](https://devblogs.microsoft.com/foundry/build-once-reuse-across-your-agent-fleet-tools-and-toolboxes-in-foundry/) | Foundry 用 Tools 与 Toolboxes 统一智能体工具治理：A2A 工具与 A2A 端点正式可用，可在智能体之间编排；Fabric IQ 预览支持 60 多种条目类型，并改进语义模型与数据智能体的延迟与追踪。 |
| microsoft | 2026-11-19 | 官方博客 | [Build trusted autonomous agents for your team with Microsoft Foundry](https://devblogs.microsoft.com/foundry/build-trusted-autonomous-agents-for-your-team-with-microsoft-foundry/) | 微软 Foundry 让自主智能体拥有自己的 Microsoft 365 账号与资源：事件触发的智能体原本没有登录用户，只能借用他人凭据才能操作 Outlook 或 Teams；文章说明如何给智能体独立身份并限定权限。 |
| mistral | 2025-10-24 | 官方博客 | [Introducing Mistral AI Studio](https://mistral.ai/news/ai-studio/) | Mistral 发布 AI Studio：把提示词与模型版本追踪、评测、可观测、私有微调与受治理部署合成一条从原型到生产的链路，针对企业团队难以复现结果、难以解释回归的问题。 |
| mistral | 2026-03-11 | 官方博客 | [Rails testing on autopilot: Building an agent that writes what developers will not](https://mistral.ai/news/rails-testing-on-autopilot-building-an-agent-that-writes-what-developers-wont/) | Mistral 用智能体给 Rails 项目补测试：源文件与 spec 近乎 1:1 的映射让任务可拆分，AGENTS.md 提供逐步执行计划，智能体按源文件位置选择对应技能再生成测试。 |
| mistral | 2026-03-31 | 官方博客 | [Spaces: A CLI Built for Humans and Agents](https://mistral.ai/news/spaces/) | Mistral 发布 Spaces：一个同时面向人与智能体的命令行，用一次提示即可生成并部署应用，官方称从提示到上线不到 10 分钟，构建与部署过程都可从终端完成。 |
| mistral | 2026-05-22 | 官方博客 | [Connect the dots: Build with built-in and custom MCPs in Studio](https://mistral.ai/news/connectors/) | Mistral 在 Studio 上线 Connectors：内置连接器与自定义 MCP 均可通过 API/SDK 供模型与智能体调用，支持直接工具调用、执行前人工审批，并在 LeChat 与 AI Studio 统一注册复用。 |
| mistral | 2026-05-22 | 官方博客 | [Remote agents in Vibe. Powered by Mistral Medium 3.5.](https://mistral.ai/news/vibe-remote-agents-mistral-medium-3-5/) | Mistral 把编码智能体搬到云端：Vibe 的远程智能体可并行、异步执行任务，由 Mistral Medium 3.5 驱动，定价每百万输入/输出 token 1.5 与 7.5 美元，已向 Pro、Team 与企业版开放。 |
| mistral | 2026-08-20 | 官方博客 | [Introducing Agentic Search](https://mistral.ai/news/agentic-search/) | Mistral 的 Agentic Search 用更少轮次与 token 换取更高准确率：FinanceBench 上正确率从 26.7% 升到 86%，OfficeQA Pro 的多文档表格题从 6.3% 升到 51.9%（+45.6 分）。 |
| anthropic | 2025-11-24 | 官方博客 | [Introducing advanced tool use on the Claude Developer Platform](https://www.anthropic.com/research/advanced-tool-use) | Anthropic 为 Claude 开发者平台推出三项工具调用能力：Tool Search Tool 按需检索上千个工具定义、Programmatic Tool Calling 在代码执行环境中调用工具、Tool Use Examples 用示例补充 JSON Schema。文中举例 5 个 MCP 服务器 58 个工具约占 55K tokens。 |
| anthropic | 2025-11-26 | 官方博客 | [Effective harnesses for long-running agents](https://www.anthropic.com/research/effective-harnesses-for-long-running-agents) | 针对长任务智能体跨上下文窗口无法持续推进的问题，Anthropic 用两个角色补上记忆缺口：initializer 智能体在首轮搭好环境，编码智能体每轮只做增量并把干净状态与进度留在代码库中，供下一轮会话接手。 |
| anthropic | 2026-04-09 | 官方博客 | [Trustworthy agents in practice](https://www.anthropic.com/research/trustworthy-agents) | Anthropic 把可信智能体框架落到产品决策：智能体由模型、harness、工具、环境四部分组成，每部分既是能力来源也是监督点；五项原则为人类可控、对齐人类价值、保护交互安全、保持透明与保护隐私，并讨论提示注入等风险。 |
| deepseek | 2026-10-31 | 官方博客 | [000 Philosophy](https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/docs/000-philosophy.md) | dsh-superagent 设计文档开篇：以「占用尽可能少的人类注意力」为唯一准则，规定智能体只在被直接请求或书面规则允许时行动，一次只问一个具体问题，按影响而非工作量停下，并如实标注未完成与失败。 |
| deepseek | 2026-10-31 | 官方博客 | [002 Authorization](https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/docs/002-authorization.md) | dsh-superagent 授权设计：谁能启动工作由宿主执行的白名单、规则与 Mandate 决定，消息与引用文档只是判定输入、不能改权限；订阅线程的消息只作上下文、不授予新权限，每个工作项仍受自身 Mandate 约束。 |
| deepseek | 2026-10-31 | 官方博客 | [007 Architecture](https://github.com/deepseek-ai/dsh-superagent-prototype/blob/8c32a9dc5d72c033816c6a8110b37f40cf94fba4/docs/007-architecture.md) | dsh-superagent 开发者指南：把 001–006 的概念映射到类与文件，Runtime 作组合根、Engine 持有 Store、Policy、SourceRegistry、Assessor 与 Executor，副作用统一经 Outbox 与 Effects 投递，并附模块与测试索引。 |
| nvidia | 2026-04-17 | 官方博客 | [Build a More Secure, Always-On Local AI Agent with OpenClaw and NVIDIA NemoClaw](https://developer.nvidia.com/blog/build-a-secure-always-on-local-ai-agent-with-nvidia-nemoclaw-and-openclaw/) | NVIDIA 教程：NemoClaw 编排 OpenShell 运行 OpenClaw 自托管网关，把 Telegram 等消息平台接到由 Nemotron 3 Super 驱动的编程智能体；OpenShell 用沙箱限制越界、托管凭据并代理网络调用，模型经 Ollama 在 DGX Spark 本地推理，数据不出设备。 |
| nvidia | 2026-07-27 | 官方博客 | [Six Agent Harness Capabilities for Higher Model Performance](https://developer.nvidia.com/blog/six-agent-harness-capabilities-for-higher-model-performance/) | NVIDIA Labs 开源研究预览 NOOA：把智能体写成单个 Python 类，方法即能力、字段即状态、docstring 即提示词、类型标注即契约。归纳六个面向模型的接口设计，并在 SWE-bench Verified 取得 82.2%、ARC-AGI-3 平均 RHAE 50.2%。 |
| nvidia | 2026-10-14 | 官方博客 | [Optimizing Agent Reliability and Tool Calling Efficiency for Chip Design Using NVIDIA NeMo Gym](https://developer.nvidia.com/blog/optimizing-agent-reliability-and-tool-calling-efficiency-for-chip-design-using-nvidia-nemo-gym/) | NVIDIA 用 NeMo Gym 评测西门子 EDA 的 Liberty 文件生成智能体：领域验证器按覆盖率、有效性、相对校验、准确性与完整性打分，任一项不过即零奖励；据诊断改写技能与 MCP 工具描述后，综合得分从约 55% 升到约 95%，轮次由 155 降到 53。 |
| openai | 2026-01-22 | 官方博客 | [Testing Agent Skills Systematically with Evals](https://developers.openai.com/blog/eval-skills) | OpenAI 给出给 agent skill 做评测的固定套路：先定义结果、过程、风格、效率四类可测目标，再让 Codex 跑一遍并抓取 trace 与产物，用确定性检查加 rubric 打分，把「感觉更好」换成可比较的回归信号。 |
| openai | 2026-03-11 | 官方博客 | [From model to agent: Equipping the Responses API with a computer environment](https://openai.com/index/equip-responses-api-computer-environment/) | OpenAI 说明如何把 Responses API 变成智能体运行时：shell 工具让模型提出命令、平台在隔离容器中执行，配合文件系统、可选 SQLite、受限网络、上下文压缩与可复用 skills，开发者不必自建执行环境。 |
| openai | 2026-09-10 | 官方博客 | [Introducing the Agents API](https://openai.com/index/introducing-the-agents-api/) | OpenAI 公测 Agents API：把支撑 Codex 的 harness 与基础设施以 API 开放，提供托管沙箱、跨长会话状态管理、工具使用与子智能体并行；客户 Ciridae 称评测分从 0.71 升到 0.85、延迟降低 4 倍。 |
| alibaba | 2025-09-23 | 代码与权重 | [AgentScope Java: Build distributed, production-grade, long-running agents](https://github.com/agentscope-ai/agentscope-java) | AgentScope 的 Java 实现，面向分布式长跑智能体：32 类事件组成统一事件流支撑前端渲染与人审介入，工具调用可分允许/需审批/拒绝，AOP 式中间件挂在推理-行动循环上，工作区支持本地、Docker、K8s 与 AgentRun 云沙箱，会话与记忆走 Redis/MySQL。 |
| alibaba | 2026-11-29 | 代码与权重 | [Release v2.1.0.1 · alibaba/spring-ai-alibaba](https://github.com/alibaba/spring-ai-alibaba/releases/tag/v2.1.0.1) | Spring AI Alibaba 2.1.0.1 强化智能体的检索与记忆：Graph 的 KnowledgeRetrievalNode 可复用 Spring AI DocumentRetriever，并与 ReactAgent 搜索工具共享同一实现；长期记忆按租户/用户命名空间按需检索、每轮限召回，偏好写入带版本校验；长跑 Graph 可断点恢复。 |
| bytedance | 2025-08-01 | 代码与权重 | [VeADK: An open-source kit for agent development, integrated the powerful capabilities of Volcengine](https://github.com/volcengine/veadk-python) | 火山引擎开源的智能体开发套件：一个 Agent() 加 config.yaml 即可跑最小智能体，默认接方舟（ARK）模型；自带 AgentKit 应用工厂，打包 Web UI、健康检查与智能体拓扑端点，扩展覆盖数据库、评测与 CLI，需 Python 3.12，pip 安装。 |
| bytedance | 2026-06-23 | 代码与权重 | [Release v1.11.0 · agent-infra/sandbox](https://github.com/agent-infra/sandbox/releases/tag/v1.11.0) | 字节 AIO Sandbox 1.11.0：新增环境变量控制网页能否弹文件选择器，可用 CODEX_CONFIG_TOML 与 CODEX_MODEL_CATALOG_JSON 在容器启动时写入完整 Codex 配置，sandbox_execute_bash 增加 truncate 参数取回完整输出，并恢复原生 arm64 镜像构建。 |
| huawei | 2026-06-18 | 代码与权重 | [openJiuwen agent-memory: Memory is a long-term memory module for AI agents, providing capabilities for memory extraction, storage, retrieval, and migration for agents running on the openJiuwen framework.](https://github.com/openJiuwen-ai/agent-memory) | openJiuwen 社区的智能体长期记忆基础设施：抽取→抽象/提炼→关联的流水线把记忆按低（事实片段）、中（事件关系主题）、高（画像偏好技能）三层累积，索引除向量外含 BM25，SDK、HTTP API 与 CLI 均可接入。 |
| huawei | 2026-10-27 | 代码与权重 | [openJiuwen agent-security: a defense-in-depth capability repository designed for agents](https://github.com/openJiuwen-ai/agent-security) | openJiuwen 的智能体纵深防御仓库，由 agent-shield、Agent SSAS、foundation、JiuwenBox、Security Gateway 五个组件协同，覆盖动作决策、威胁感知与沙箱隔离；Apache-2.0，v0.0.2 新增 1 项功能并修 9 个缺陷。 |
| tencent | 2025-09-01 | 代码与权重 | [Youtu-GraphRAG: Vertically Unified Agents for Graph Retrieval-Augmented Complex Reasoning](https://github.com/TencentCloudADP/youtu-graphrag) | 腾讯优图开源的 GraphRAG 框架，以图 schema 为轴把整条流水线统一成智能体范式，换领域只需最小改动 schema；官方称相对 SOTA 基线 token 成本低 33.6%、准确率高 16.62%，已中 ICLR 2026，企业版上线腾讯云 ADP。 |
| tencent | 2026-11-09 | 代码与权重 | [Release v0.1.5 · TencentCloudADP/youtu-agent](https://github.com/TencentCloudADP/youtu-agent/releases/tag/v0.1.5) | 腾讯 Youtu-Agent 修复 ReAct 运行器的代码执行漏洞：模型输出的 Action 不是合法 JSON 时会回落到 Python eval()，网页或工具结果里的提示注入即可在宿主执行任意代码；现改用 ast.literal_eval 解析，且必须是含 name 与 arguments 的字典，默认 openai 运行器不受影响。 |
| zhipu | 2024-10-28 | 研究论文 | [AutoGLM: Autonomous Foundation Agents for GUIs](https://arxiv.org/abs/2411.00820) | 智谱 ChatGLM 系列的 GUI 基础智能体论文，以浏览器与手机两类界面为代表场景，通过强化学习让模型在自主环境交互中学会决策，并配套可部署的工程设施，而非只做静态问答。 |
| zhipu | 2025-12-08 | 代码与权重 | [Open-AutoGLM: An Open Phone Agent Model & Framework](https://github.com/zai-org/Open-AutoGLM) | 智谱开源的手机端智能体框架：视觉语言模型理解屏幕、经 ADB 下发操作，用自然语言描述任务即可解析意图、规划并执行；内置敏感操作确认与登录/验证码人工接管，支持 WiFi 远程 ADB，配套 AutoGLM-Phone-9B 及多语权重。 |
| baidu | 2025-05-20 | 代码与权重 | [Release 1.0.6 · baidubce/app-builder](https://github.com/baidubce/app-builder/releases/tag/1.0.6) | 百度千帆 AppBuilder-SDK 1.0.6 以 MCP 为主线：组件 MCP SSE Server 支持多副本部署，新增 Agent MCP 服务与 RAG MCP 服务，MCP Server 可挂载 OpenAPI Tools，Golang SDK 支持把 requestID 回传给用户。 |
| kuaishou | 2023-12-08 | 研究论文 | [KwaiAgents: Generalized Information-seeking Agent System with Large Language Models](https://arxiv.org/abs/2312.04889) | 快手的通用信息搜寻智能体系统：以 LLM 为认知核心，配内部记忆与带时间感知的搜索-浏览工具集，并提出 Meta-Agent Tuning 让 7B/13B 开源模型在多种智能体任务上可用，代码在 KwaiKEG/KwaiAgents 开源。 |
| meituan | 2025-09-30 | 研究论文 | [VitaBench: Benchmarking LLM Agents with Versatile Interactive Tasks in Real-world Applications](https://arxiv.org/abs/2509.26490) | 美团 LongCat 团队的智能体基准：取自外卖、到店与在线旅行场景的 66 个工具可自由组合，生成 100 个跨场景与 300 个单场景任务，用滑窗评分器评多轮交互；最强模型跨场景成功率仅约 30%。 |
| meta | 2026-02-12 | 研究论文 | [Gaia2: Benchmarking LLM Agents on Dynamic and Asynchronous Environments](https://arxiv.org/abs/2602.11964) | Meta 提出 Gaia2：环境独立于智能体动作演化，要求应对时间约束、噪声事件与多智能体协作；每个场景配写操作验证器，可直接用于可验证奖励的强化学习。GPT-5 high 总体 pass@1 最高 42%，Kimi-K2 在开源模型中最高 21%。 |
| moonshot | 2025-06-20 | 官方博客 | [Kimi-Researcher: End-to-End RL Training for Emerging Agentic Capabilities](https://moonshotai.github.io/Kimi-Researcher/) | 月之暗面的自主搜索智能体：单任务平均 23 步推理、访问 200 多个网页，完全靠端到端智能体强化学习训练，Humanity's Last Exam Pass@1 从 8.6% 升到 26.9%、Pass@4 达 40.17%，xbench-DeepSearch 四次平均 69%。 |

## 补录：Google 的 11 种智能体设计模式

核对「Google 的设计模式到底是 8 种还是 11 种」时，找到了 Google Cloud 架构中心的 [Choose a design pattern for your agentic AI system](https://docs.cloud.google.com/architecture/choose-design-pattern-agentic-ai-system)（Last reviewed 2026-11-13）。它列的是 **11 种**：单智能体；多智能体下的顺序、并行、循环、评审与批评、迭代改进、协调者、层次任务分解、蜂群；再加 ReAct 与人在回路。第一批收录的 Developers Blog 文章（2025-12-16）是 **8 种**多智能体模式，两份清单口径不同，现已分别收录，避免把 8 当成 Google 的全部。

## 本批的几个看点

- **Google 的智能体评测线补齐了**：用户模拟（User Simulation）、实时语音评测、vibe check 之外的 harness 工程评测，加上第一批的 NL2SQL 指标与行为评测，已经能看出 Google 对「怎样评测智能体」的完整主张。
- **协议层在扩展**：A2A Extensions、Agentic Resource Discovery 规范、A2UI（智能体驱动的界面）三篇合起来，是 Google 在 MCP 之外补的互操作拼图。
- **AWS 与 Microsoft 的 11–12 月发布**：AgentCore payments 支持 x402（智能体按次付费，走 AWS 账单、无需钱包与 API key）、Foundry 托管智能体的子网规划从 /24 约 250 会话提升到约 60,000，都是把智能体当生产负载来设计的细节。
- **国内平台的工程化**：华为 openJiuwen 的记忆与安全仓库、阿里 AgentScope Java 与 Spring AI Alibaba 的记忆/RAG 节点、字节 VeADK 与 AIO Sandbox、腾讯 Youtu-Agent 的提示注入修复，关注点已从「能跑」转向「可运维、可审计」。

## 未收录与后续缺口

- 腾讯云 ADP 文档、华为云 AgentArts 文档、智谱 z.ai 博客、MiniMax 产品页都是 JavaScript 渲染且没有静态发布日期，本轮未收；百度千帆 AppBuilder 只收到 SDK Release。
- 月之暗面的 Kimi K2 Thinking 页面正文过短且无日期；字节 Seed 的官方 agent 博客同样没有稳定文章 URL。
- 下一批候选：Google zero-trust agents、Genkit middleware、Agent Garden、Agents CLI、agent quality flywheel、hill-climbing eval；Anthropic 的 harness design for long-running apps 与 multiagent patterns；OpenAI 的 Harness engineering 与 One year of Responses；NVIDIA 的 evaluate AI agents tool calls。

## 完整性与发布状态

- `seeds/industry_reports.csv`：294 → 351 条（含补录的 Google 架构指南 1 条）；`seeds/industry_report_provenance_20261207.json` 覆盖三批共 147 条。
- `frontend/static/industry.json`：重建后 351 条、29 家机构、最新日期 2026-12-04。
- 后端 `pytest tests/test_industry_data.py` 7 项通过，完整套件 1353 项通过，`ruff check app scripts tests --select F,E9` 通过。
- 前端 `npm test` 364/365 通过：`snapshot-store.test.js` 的「oversized inflated content」用例在并行负载下超时失败（单文件复跑 32 项全通过），与本批数据无关；`npm run build` 通过。
- 本轮不改数据库、论文快照与部署分支；记录生成时改动尚未提交、推送或部署。
