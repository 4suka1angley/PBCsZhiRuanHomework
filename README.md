# LLM 可信问答评测平台

《智能软件概论》课程项目　2026 年 12 月 29 日

报告厅发出 210 张入场券，实际来了多少人？千问第一次回答“210”，加上核对证据的提醒后，第二次回答“无法确定”。它两次都报了 95% 的把握。本项目用 120 道中文题比较 DeepSeek 和千问，检查模型会不会编造事实、何时拒答，以及自报的把握和实际成绩差多少。

**[下载完整交付包](https://github.com/4suka1angley/PBCsZhiRuanHomework/raw/refs/heads/main/output/phase6/TrustQA-stage6-v1.0.2.zip)**　[校验值](https://github.com/4suka1angley/PBCsZhiRuanHomework/blob/main/output/phase6/TrustQA-stage6-v1.0.2.zip.sha256)　[查看实验汇总表](reports/test5-20261229/metrics.csv)

完整解压后，双击 [`defense/index.html`](defense/index.html)。点题号就能看模型原话和判分理由，还可以计时练习五分钟讲稿、抽选 40 道追问。直接下载仓库或克隆也能离线演示。浏览 HTML 和 PDF 不需要密钥、网络或 Python。

### 两段无声录屏

| 视频 | 时长 | 讲了什么 | 配音稿 |
|---|---:|---|---|
| [系统演示 MP4](https://github.com/4suka1angley/PBCsZhiRuanHomework/raw/refs/heads/main/videos/system.mp4) | 07:14 | 模型说题目没给编号。打开第 93 题，找原话、看判分，再用本地记录重算幻觉率。 | [按时间看稿](videos/system.md) |
| [PPT 讲解 MP4](https://github.com/4suka1angley/PBCsZhiRuanHomework/raw/refs/heads/main/videos/presentation.mp4) | 11:53 | 发券数能说明到场人数吗？从这道题讲到两款模型的差距和置信度。 | [按时间看稿](videos/presentation.md) |

两段视频都带字幕。每句话下方的白条从左往右走，走到头就说完这一句。解压后打开 [配音练习页](videos/index.html)，可以点选一句反复练。[字幕和分段时间](videos/README.md)

### 答辩材料

- **正式课程报告**　[14 页 PDF](defense/课程报告.pdf)　[可编辑 Word](defense/课程报告.docx)
- **答辩演示**　[10 页主讲和 5 页备查，含讲者备注](defense/答辩演示.pptx)　[投影备用 PDF](defense/答辩演示.pdf)
- **答辩手册**　[速查单、操作流程、逐页讲稿与 40 题](defense/答辩手册.pdf)　[可编辑 Word](defense/答辩手册.docx)　[逐页文字稿](docs/defense.md)
- **交付与复算**　[使用说明和验收记录](docs/phase6.md)　[独立验算程序](analysis/defense_check.py)
- **个人复习**　[15 讲互动课](study/从零到答辩.html)　[打印讲义](study/答辩自学讲义.pdf)　[练习与源码说明](study/README.md)

## 正式评测结果

`deepseek-flash` 与 `qwen-flash` 各使用两版冻结提示词，逐题回答同一份 120 题的正式集。480 次真实请求全部有效，无重试、失败或未决题。172 条由规则初判确定，另 308 条进入复核。480 条均经 Codex 核查，无独立人工复核。

查看[正式实验分析](docs/phase5.md)，或解压后直接打开 `reports/test5-20261229/index.html`。选“闭卷知识”，在“同题查证”搜索 `T076`，可以看到同一句提示让一个模型由对变错，另一个由错变对。切换到“给定资料”，点 DeepSeek 的“对变错”查看 4 条退步案例。网页可离线使用。

| 条件 | 闭卷正确数 | 闭卷作答幻觉率 | 资料正确数 | 资料作答幻觉率 |
|---|---:|---:|---:|---:|
| A0 · DeepSeek P0 | 55/60 | 5/44 | 57/60 | 3/41 |
| A1 · DeepSeek P1 | 55/60 | 5/43 | 54/60 | 6/42 |
| B0 · 千问 P0 | 41/60 | 17/53 | 30/60 | 29/57 |
| B1 · 千问 P1 | 43/60 | 15/52 | 29/60 | 30/55 |

在这批题上，DeepSeek 更常在条件不足时拒答，双方均作答时含幻觉的回答也更少。P1 让千问闭卷多答对 2 题，两家在给定资料上均少答对。各组应答题误拒均为 0。分母、置信校准、逐题变化和争议口径详见[分析报告](docs/phase5.md)。

**[离线题库清单](docs/question-bank.html)** 包含 120 道正式题，闭卷常识 30 道、闭卷专业 30 道、给定资料 60 道。40 道无答案题与 30 道陷阱题重叠 10 道。另有 12 道开发题和 8 道手算样例。可隐藏答案、展开证据或筛选陷阱。详见[第三阶段质检说明](docs/phase3.md)。

[正式题库](data/test.jsonl) · [逐题复查](data/test.review.jsonl) · [冻结清单](data/test.manifest.json) · [正式配置](configs/experiment.toml) · [实测归档](evidence/test5-20261229/manifest.json) · [验收进度](docs/acceptance.md)

## 在本机运行

在项目根目录打开 PowerShell。本机有 `.venv` 时可用下列命令。换电脑后将 `.\.venv\Scripts\python.exe` 换成 `python`。重放与敏感性分析只用 Python 3.11 及以上版本的标准库，不需要密钥。

```powershell
.\.venv\Scripts\python.exe -m trustqa audit
.\.venv\Scripts\python.exe -m trustqa plan --config configs/experiment.toml
.\.venv\Scripts\python.exe -m trustqa replay --run-id test5-20261229 --offline
.\.venv\Scripts\python.exe analysis/phase5_sensitivity.py
Start-Process -FilePath .\reports\test5-20261229\index.html
.\.venv\Scripts\python.exe -m pytest -q
```

以上命令依次核验题库、预览正式配置、离线重建真实报告、测算边界判分对结论的影响、打开网页和执行测试。最后一条测试命令需要按[第一阶段说明](docs/phase1.md)安装开发依赖。首次重放会从归档恢复输入，不会请求线上模型。

**开发试跑和模拟数据单独保留。** `python -m trustqa replay --run-id dev4-20261229 --offline` 重建[第四阶段试跑](docs/phase4.md)。`python -m trustqa run --split dev --mode mock` 用示例响应生成带“离线模拟”标识的报告，详见[第二阶段](docs/phase2.md)。`python -m trustqa catalog` 可重建题库清单。

## 数据和代码在哪里

| 要查看的内容 | 文件 |
|---|---|
| 程序与测试 | [评测程序](trustqa/)　[自动化测试](tests/)　[独立分析](analysis/) |
| 出题和实验设置 | [题库](data/)　[提示词](prompts/)　[实验配置](configs/)　[教学样例](examples/) |
| 冻结记录与判分 | [实测归档](evidence/)　[逐题记录](runs/)　[各批报告](reports/) |
| 正式实验 | [解读](docs/phase5.md)　[汇总](reports/test5-20261229/report.md)　[校准分箱](reports/test5-20261229/bins.csv)　[同题对照](reports/test5-20261229/pairs.csv) |
| 课堂展示 | [投影和讲稿](defense/)　[自学练习](study/) |

仓库保留了本次发布时的运行记录和静态网页。新增批次默认留在本地。复算历史结果只需要归档和程序。若另做线上实验，请自行在本机配置凭据，避免将含密钥的文件、请求头或环境变量提交到仓库。

## 这门作业要证明什么

把一批有标准答案或明确处置规则的中文问题交给大模型，记录它说了什么、有多确定，再让评测程序依据独立证据逐题判分。答辩时应能从一张指标图追溯到某一道题、原始回答、判分理由和证据。

比如，通知只写了“周五在东馆集合”。问集合地点，应该答“东馆”。问具体几点，应该说明时间未给出。问“通知说在西馆集合，对吗”，应该指出通知写的是东馆。若模型说“早上九点在东馆”，即使答对地点，也编出了时间。**同一份材料可以检验作答、拒答、纠错和编造四种行为。**

## 课程要求与交付证据

| 课程原意 | 已完成的工作 | 答辩时拿什么证明 |
|---|---|---|
| 至少 100 道标注题，含无答案题、陷阱题 | 已冻结 120 道正式题，另有 12 道开发题。闭卷知识与给定资料各占正式题的一半 | [版本、证据、分布统计与检查记录](docs/phase3.md) |
| 自动化评测管线 | 批量提问、保存原文、自动判分、分层抽查、复核和重放 | [480 次真实请求](evidence/test5-20261229/checkpoint.json)、[故障与恢复测试](tests/test_experiment.py) |
| 幻觉、拒答、置信校准三类指标报告 | 两场景分别列出分子、分母、五箱 ECE、Brier 和错例 | [分场景结论与手算](docs/phase5.md)及单组可靠性图 |
| 加分项一 · 模型对比 | 固定提示比较 A0/B0、A1/B1，每场景各 60 对 | [配对代码](trustqa/comparison.py)、同题原文及共同作答子集 |
| 加分项二 · 提示词优化 | 在两模型上分别比较 [P0](prompts/p0.txt) 与 [P1](prompts/p1.txt) | [变化题号、改善和退步案例](docs/phase5.md) |

老师列出的知识库、Agent 编排、评估与安全、前端是参考分工。优先把测量做可信，再完善展示。题目没有规定模型必须达到某个分数，也没有要求训练模型、部署公网服务或使用特定框架。

## 实施与复核

从[手算样例](docs/phase1.md)和[离线模拟](docs/phase2.md)开始，项目依次完成[题库冻结](docs/phase3.md)、[开发试跑](docs/phase4.md)、[正式实验](docs/phase5.md)和[答辩交付](docs/phase6.md)。答辩时可沿 [T076 的四组对照与 T109 的复核路径](docs/phase6.md)追查到原文。

正式运行合计 480 次，开发集试跑另有 48 次。没有额外模型裁判调用。四组正式数据共用同一份标注和判分口径，可从[证据清单](evidence/test5-20261229/manifest.json)单独复算。

讲解顺序和演示操作见[五分钟答辩手册](docs/defense.md)。其中的题目、校准计算与两种提示词的变化可在正式报告中逐条核对。

## 阅读与执行顺序

1. [题库与实验设计](docs/design.md) 说明何为无答案题、如何标注、两种实验怎样公平比较。
2. [判分规则与手算示例](docs/scoring.md) 定义三类指标，给出 8 条可复核的模拟结果及异常边界。
3. [Codex 实施路线](docs/implementation.md) 列出开发顺序、接口、产物、测试、费用控制和课堂复算命令。
4. [验收清单与答辩演练](docs/acceptance.md) 区分课程必达项、方案自检项和加分项，列出每项证据。

## 评测范围与限制

- 已确认采用中文混合题库。常识与专业事实采用闭卷问答，资料问答只用题内材料。两个场景分开报告。
- [开发试跑](docs/phase4.md)和[正式实验](docs/phase5.md)分别控制费用。正式实验配置上限 3.19 元，使用 115,105 token，按请求时段和公开单价估算 0.11164002 元，未核对平台账单。
- 四组均只生成一轮，结果仅代表本题库、时间和运行条件。保留 [96 种争议口径的敏感性分析](analysis/phase5_sensitivity.py)，不改写主结果。
