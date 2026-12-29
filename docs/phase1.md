# 第一阶段使用与验证说明

[项目首页](../README.md) · [题库设计](design.md) · [判分规则](scoring.md) · [实施路线](implementation.md) · [验收清单](acceptance.md)

本阶段完成了**题库校验、尝试记录归并、分场景指标计算和回归测试**。运行过程只读本地文件，结果输出到终端。8 条样例预先给出了行为和判分，程序据此统计。它们不能证明模型表现或自动判分准确率。

## 1. 运行与复现

项目使用 Python 3.11 及以上版本。以下命令在项目根目录的 PowerShell 中运行。本机已有独立的 `.venv`，可跳过创建和安装步骤。若在新电脑上运行，先安装 Python 并执行

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pip check
```

只想复算示例时，无需安装任何第三方包，可直接运行 `python -m trustqa stats --split example`。使用项目虚拟环境执行完整检查时运行

```powershell
.\.venv\Scripts\python.exe -m trustqa validate --split example
.\.venv\Scripts\python.exe -m trustqa stats --split example
.\.venv\Scripts\python.exe -m trustqa stats --split example --json
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check trustqa tests
.\.venv\Scripts\ruff.exe format --check trustqa tests
```

程序成功返回 0，文件或数据校验失败返回 1，命令参数错误返回 2。JSONL 文件采用 UTF-8，一行一个对象。可以有文件头 BOM，不能有空行或重复键。格式错误会显示文件和行号。输入的题库不能为空，尝试记录可以为空，此时所有题目均未完成。

## 2. 题库检查

默认路径如下。阶段 ② 已增加[开发题](../data/dev.jsonl)，阶段 ③ 已提供[正式题库](../data/test.jsonl)及[冻结与复核检查](phase3.md)。

| 参数 | 路径 | 约束 |
|---|---|---|
| `--split example` | [examples/questions.jsonl](../examples/questions.jsonl) | 手算样例，独立于开发集和正式集 |
| `--split dev` | `data/dev.jsonl` | 每个场景 6 题，按四组分配为 3、1、1、1 |
| `--split test` | `data/test.jsonl` | 闭卷常识 30、闭卷专业 30、给定资料 60，逐项核对[题组配额](design.md) |

可以用 `--input` 替换题库路径。检查 dev 或 test 时自动查找同目录下另一份题库，也可用 `--against` 明确指定。未找到默认的另一份文件时，输出会注明未做跨集检查。明确指定的文件不存在时校验失败。

- [questions.py](../trustqa/questions.py) 检查题号、场景、题干、标签组合、答案、别名、证据和评分要求。闭卷题不允许附带材料。纠错题要在 `rubric.false_premise` 写明错误前提。应拒题的 `reference` 为 `null`，`aliases` 为空数组。
- 同一题库检查重复题号和归一化题干。跨集还检查同源编号 `family_id` 和非空材料。题干与材料查重时统一全半角等字符形式、合并连续空白并忽略末尾常见句末标点。原始题目不改写。
- 检查器识别结构问题和明确重复。事实来源是否真实、问题能否唯一回答、不同措辞是否实际重复，仍需在建库时对照证据复核。

## 3. 怎样从已判分记录复算

默认演示使用[模拟答复](../examples/graded_attempts.jsonl)。指定其他输入时，使用 `stats --split example --input 题库路径 --attempts 记录路径`。统计时每次只接收一个运行条件，防止意外混合不同实验。

| 字段 | 用途 |
|---|---|
| `run_id`、`model`、`prompt`、`repeat` | 运行编号、模型、提示词版本、重复轮次。轮次从 1 开始 |
| `question_id`、`attempt` | 对应题号和本题尝试序号。序号为正整数，同题不能重复 |
| `text`、`error` | 可见答复、技术错误类别。失败时可省略答复，成功时省略错误 |
| `behavior`、`h`、`y` | 已判定行为 A、R 或 O，是否含幻觉、整条是否正确。后两项只能是整数 0 或 1 |
| `auto_decided` | 初次自动评分是否已有明确判定。手算样例都填 false，自动判定覆盖率为 0 是预期结果 |
| `confidence`、`format_error` | 可选的自报概率、格式异常标记。缺失概率可省略或记为 null。无效概率不参与校准，仍保留行为判分 |

**怎样处理失败和重试？** [attempts.py](../trustqa/attempts.py) 先按题号定位，再按 `attempt` 排序，保留完整历史，取第一条没有技术错误的非空答复。可读但未判分的答复记 P，不能用下一次尝试覆盖。若每次都失败则记 E 并列出最后的错误原因。题库有题但无尝试记 L。E、P 和 L 均不填写行为、`h`、`y` 和 `auto_decided`。复核属于同一次尝试，复算时使用该次的最终标签。

**怎样看结果？** [metrics.py](../trustqa/metrics.py) 根据题库连接预期行为，在闭卷组和资料组内分别计算。终端显示比例和计数，`--json` 还给出每个置信度区间的数量、正确数、平均置信度和正确率。空分母显示 N/A，JSON 使用 null。有 E、P 或 L 的场景标为暂定，`provisional` 为 true。

## 4. 验收证据

2026-12-16 在 Windows 的 Python 3.13.12 和 3.14.4 独立环境各运行一次完整测试，两次均为 **94 项通过**。Ruff 检查和格式检查通过。另用 `python -S -m trustqa stats --split example --json` 禁用第三方包后复算，结果与下表一致。

下表为[判分文档第 5 节](scoring.md)中八条样例的实际程序输出。数值仅作为回归基准。

| 场景 | 作答幻觉率 | 总体拒答率 | 作答 ECE | 作答 Brier | 全体决策 ECE | 全体决策 Brier |
|---|---:|---:|---:|---:|---:|---:|
| 闭卷知识 | 1/3 | 1/4 | 0.1333 | 0.1533 | 0.1500 | 0.1250 |
| 给定资料 | 2/2 | 2/4 | 0.9500 | 0.9050 | 0.7500 | 0.6350 |

| 可复核的测试 | 验证范围 |
|---|---|
| [题库与 JSONL](../tests/test_questions.py) | 配额、交叉标签、跨集重合、重复题干、异常字段及编码。大规模配额测试只在临时目录构造数据 |
| [尝试记录](../tests/test_attempts.py) | 超时、空响应、未完成、待复核、重复请求、乱序重试和运行条件隔离 |
| [指标和校准](../tests/test_metrics.py) | 八个样例、全拒答、零分母、无效概率、边界小数、空箱和独立的分数运算对照 |
| [命令行](../tests/test_cli.py) | 中文输出、JSON、退出码、文件缺失、暂定结果与失败原因 |

可选的覆盖率检查使用 `python -m coverage run -m pytest -q` 和 `python -m coverage report -m`，请使用已安装开发依赖的解释器。自动解析原始回答、规则判分和导出复核队列详见[第二阶段说明](phase2.md)。
