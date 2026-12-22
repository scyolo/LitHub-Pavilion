# 中文论文题名维护

论文的原文题名始终是出版身份及引用文本。列表和详情页在英文原题下显示中文参考题名；机器生成的题名会标注“机译”。本地数据库有 344,057 条中文题名，其中 343,699 条保留机器翻译来源标记，358 条有身份记录的人工维护译名。数据库索引对 344,057 条记录均可用。这个计数说明题名字段有值，不代表剩余 343,699 条机译已经逐条人工审校。

2026-12-20 按英文原题并在摘要可用时结合摘要，抽查近期 LLM/推理/边缘论文、统计学术语、上肢康复术语及固定随机样本，本轮累计完成 245 条高置信机译纠错，其中 222 条一般术语修订、23 条上肢术语修订。审校范围和残余风险见 [机器题名质量审计](translation-quality-audit-20261220.md)。更正论文使用 ID、原题、年份、来源和正式 URL 绑定，导入检查不会改动这些出版身份。

机器译名来自离线 Argos English→Chinese 模型（en-zh 1.9，Argos 包版本 1.9.0）。上游包：

https://argos-net.com/v1/translate-en_zh-1_9.argosmodel

模型包 SHA-256：

~~~text
433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab
~~~

模型包附带许可说明：OPUS-MT 原始模型采用 CC BY 4.0。随包 README 将模型来源署名为 Jörg Tiedemann 与 Santhosh Thottingal，论文为 “OPUS-MT — Building open translation services for the World”，EAMT 2020。请保留上游署名、许可条款和模型哈希。机器翻译质量并非逐篇保证；重点复核专有方法名称、缩写、多义词及摘要语境。模型、技术名与成熟英文术语由受保护词表保留，不能因此省略人工复核。

可在独立的 Python 3.11 环境中生成可续跑的候选缓存。PowerShell 示例：

~~~powershell
python -m venv output/translate-env
output/translate-env/Scripts/python.exe -m pip install ctranslate2==4.6.0 sentencepiece==0.2.1 numpy==1.26.4
Invoke-WebRequest https://argos-net.com/v1/translate-en_zh-1_9.argosmodel -OutFile output/translate-en_zh-1_9.argosmodel
$expected = "433e7c4f034d87fbe2353161e05f18646d7999452f801a4e1f0378522b9850ab"
if ((Get-FileHash output/translate-en_zh-1_9.argosmodel -Algorithm SHA256).Hash.ToLower() -ne $expected) { throw "模型哈希不符" }
Copy-Item output/translate-en_zh-1_9.argosmodel output/translate-en_zh-1_9.zip
Expand-Archive output/translate-en_zh-1_9.zip output/translation-model -Force
Remove-Item output/translate-en_zh-1_9.zip
output/translate-env/Scripts/python.exe backend/scripts/translate_titles.py --database backend/data/papers.db --cache output/zh-titles.db --model output/translation-model/translate-en_zh-1_9
~~~

翻译脚本只读来源数据库，按英文原题去重；已完成项目保存在 SQLite 缓存，重复执行时跳过已有候选。默认术语映射在 backend/scripts/translate_titles.py 中，原文缩写、模型名、方法名会用占位符保护，再还原回中文译文。Python 推理依赖不加入网站或生产后端的常规运行依赖。

必须通过身份校验的导入入口写入数据库。先预览，再执行导入：

~~~powershell
python backend/scripts/import_chinese_titles.py --machine-cache output/zh-titles.db --database backend/data/papers.db
python backend/scripts/import_chinese_titles.py --machine-cache output/zh-titles.db --database backend/data/papers.db --apply
~~~

写入前会保留数据库备份，并把来源标记为机器翻译。随后可导入身份已核验的人工题名 seed：

~~~powershell
python backend/scripts/import_chinese_titles.py --seed seeds/chinese_titles.json --database backend/data/papers.db
python backend/scripts/import_chinese_titles.py --seed seeds/chinese_titles.json --database backend/data/papers.db --apply
~~~

人工 seed 会对照论文 ID、英文原题、年份、来源和官方链接；可覆盖机器译名并清除机器标志。不同的现有人工译名默认拒绝覆盖。需要修改人工译名时，预览无冲突后显式附加 --replace --apply。模型生成结果可以重复参考，但不得作为权威发表元数据或覆盖 DOI、作者和出版题名。

题名 seed 位于 seeds/chinese_titles.json，目前包含 358 条身份核验和人工复核的参考译名；每条记录保留出处与译法说明。之后发现翻译错误时，应修订该 seed 并用上述入口更新，让审校结果可以再次导入。机器生成候选缓存和模型文件只在本地 output 目录，不应提交。

通过人工审阅或机译导入后，FTS5 触发器更新本地检索索引。静态网页要显示最新中文题名，须重新运行 backend/scripts/export_snapshot.py 导出快照，经过结构和数据库一致性验证后再进行前端构建。尚未更新的静态快照不能自动看到数据库变更。
