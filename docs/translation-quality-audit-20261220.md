# 机译题名质量审计（2026-12-20）

英文出版题名始终是论文身份及引用文本。中文参考题名不能仅因字段非空就视为已校准；页面会将未人工维护译名持续标成“机译”。

## 本轮检查与纠错

本地数据库含 344,057 条中文题名，其中 358 条为人工维护参考译名、343,699 条仍带机译标记。对近期高曝光的 LLM、推理、KV Cache、边缘与系统论文、统计学与上肢康复术语以及固定随机样本进行原题核对，发现技术词与普通词形相似造成的错译、否定关系颠倒、医学实体错误、句法重复和破折号残片。结合论文原题以及存在时的摘要，提交了 245 条高置信修订并导入。每条先核对论文 ID、英文原题、年份、来源、官方链接和已确认发表状态；各批独立预览均无身份冲突。

例如，Vanilla SGD 不再译作“香草 SGD”，Nonduplicate Sampling 不再被翻译成可能相反的“重复抽样”，Partial Nephrectomy 不再错成“肾上腺切除”，统计学 Censored Feedback 不再译作“接受审查”。近期边缘和语言模型论文中的 RISC-V、同态加密、解码路由、KV Cache 等方法名和专业词也根据原题恢复。发现 CIRI 论文曾被错配 BUS 的译名；修订 seed 核对两篇英文原题后分别更正。

## 未完事项与可复现检查

修订后，对公开确认论文自动扫描时，Context Length→“背景长度”、技术语境 vanilla→“香草”、censored→“接受审查”、Upper Limb→“上林布”、原装/native、非通勤/non-commuting 等已列高风险候选均已消除。抽审仍有重复“的的”和“学习学习”命中；其中既有真实语序错误，也有英文原题含 learning-to-learn 或介词结构的可辩护译法，不能按字符串全局替换。空格双连字符同样需结合英文破折号与中文分句逐题判断。实际部署验收又发现一条人工维护的 AdaCGen 题名保留了“卸载 的”间空格；按完整显示文本精确检索可命中，去掉空格的版本当前不会命中，后续题名整理应修正此格式残留并更新快照。

可用只读查询生成后续人工复核候选：

```python
import sqlite3
connection = sqlite3.connect("file:backend/data/papers.db?mode=ro", uri=True)
for pattern in ("%背景长度%", "%竞选%", "%原装%", "%香草%", "%的的%", "%学习学习%", "% -- %"):
    count, = connection.execute(
        "SELECT count(*) FROM papers WHERE title_zh_machine=1 AND title_zh LIKE ?", (pattern,)
    ).fetchone()
    print(pattern, count)
```

下一步应根据论文原题与摘要逐条审核剩余候选，并继续使用身份绑定 seed 与同一个导入入口更新。非空率、FTS 覆盖率和有限抽样都不能证明数十万条机译已全部准确。导入后 SQLite quick_check 为 ok，外键检查无违规，中文 FTS 仍覆盖 344,057 条记录。
