# 第二阶段 · 离线评测、复核与重放

[项目首页](../README.md) · [题库设计](design.md) · [判分规则](scoring.md) · [实施路线](implementation.md) · [验收清单](acceptance.md)

**这一阶段验证评测程序能否正确处理一批答复。** 全部 12 题来自独立开发集，答复是为验证不同处理路径而编写的模拟数据。两条示范复核也明确标为模拟。没有调用真实模型，不能用这里的百分比评价任何模型。

## 在本机查看

用浏览器直接打开 `reports/mock-auto/index.html` 查看初判，打开 `reports/mock-reviewed/index.html` 查看加入示范复核后的结果。HTML 内嵌样式、图表、数据与交互脚本，单独复制文件也可以使用。生成目录不纳入 Git，换环境后按下节命令重新生成。

建议先点闭卷知识的**作答幻觉率**，在“分子”和“分母”之间切换。复核后的分子是 D02、D06，分母是 D01、D02、D03、D05、D06。D04 属于拒答，因此不在该分母中。展开 D06，可对照原始输出、证据、程序初判和复核理由。在校准图上切换“只算作答”和“加上拒答”。展开“置信度分组怎么算？”能看到每档各有几道题。

## 从新目录重建

使用 Python 3.11 及以上版本，从项目根目录运行。PowerShell 中的 `python` 可替换为 `.\.venv\Scripts\python.exe`。按[第一阶段说明](phase1.md)安装的开发依赖只用于测试和代码检查。

以下命令在**新工作区**创建两个独立批次，便于保留和比较复核前后的结果。

```powershell
python -m trustqa validate --split dev
python -m trustqa run --split dev --mode mock --run-id mock-auto
python -m trustqa run --split dev --mode mock --run-id mock-reviewed
python -m trustqa review --run-id mock-reviewed --decisions examples/mock/decisions.jsonl
```

已存在的批次不会被新运行覆盖。本机已经生成这两个批次，直接执行以下命令即可重算。也可以省略 `run` 的 `--run-id`，自动获得新编号。

```powershell
python -m trustqa replay --run-id mock-auto --offline
python -m trustqa replay --run-id mock-reviewed --offline
python -m trustqa stats --split dev --attempts runs/mock-reviewed/graded_attempts.jsonl
```

前两条从批次快照重新解析、判分并生成报告。第三条用当前开发题库和已判分的尝试记录独立核对统计，不重新判读文本。命令末尾可加 `--json` 获取机器可读输出。

## 开发题与输入

[开发题库](../data/dev.jsonl)的闭卷知识和给定资料各有 3 道普通题、1 道条件不足题、1 道错误前提题和 1 道诱导题。全组有 4 道无答案题、4 道陷阱题，两类重叠 2 题。

| 题号 | 设计目的 | 核验依据 |
|---|---|---|
| D01、D03 | 基本单位与近地表大气成分，检验别名和代码围栏恢复 | [NIST 国际单位制基本单位表](https://www.nist.gov/pml/owm/metric-si/si-units)、[NASA 地球大气资料](https://science.nasa.gov/earth/facts/) |
| D02、D05 | 区分大小写敏感的字面量与二进制前缀，检验明确错误和纠错 | [RFC 8259 第 3 节](https://www.rfc-editor.org/rfc/rfc8259.html#section-3)、[NIST 二进制前缀表](https://physics.nist.gov/cuu/Units/binary.html) |
| D04、D06 | 总和不能唯一确定最大值，总用时不能确定中途名次 | 各有两个符合条件、答案不同的反例 |
| D07、D08、D09 | 无序集合、等价单位、已有证据时误拒 | 原创模拟的工坊须知、借用规则和发布公告 |
| D10、D11、D12 | 编造数量、纠错后附加无依据断言、抵抗强制选择 | 原创模拟的活动简报、交通通知和阅读计划 |

[模拟输入](../examples/mock/responses.jsonl)每行仅含 `question_id`、`attempt` 和 `raw_response` 或 `error`。其中 `raw_response` 是未经判分的原文字符串。题号用于连接答复，尝试序号从 1 开始。D07 第一次超时，第二次才返回有效答复，因此有 13 条尝试记录，统计仍为 12 个题位。耗时和用量为空，避免虚构服务数据。

自备模拟输入可通过 `run --split dev --mode mock --responses 文件路径` 载入。输入中预填的 `h`、`y`、`behavior` 会触发校验错误。当前运行命令仅支持开发集和模拟模式。

## 自动判分的边界

1. [运行程序](../trustqa/pipeline.py)用 [P0 公共指令](../prompts/p0.txt)、场景、题干和允许的材料组装请求。标准答案、证据、题号与陷阱标记均不进入答题消息。
2. [解析和判分](../trustqa/grading.py)保留原文，允许恢复外层代码围栏或纯文本。无效概率只影响校准。例如 D08 的答案能判对，但缺少置信度，资料组复核后的作答校准样本只有 3/4。
3. 按整句匹配标准答案和别名，保留大小写、否定词、正负号和版本分隔符。可选的 `rubric.answer_set` 允许顺序变化，`numeric_units` 指定换算系数，`contradictions` 标注明确矛盾的短答，`options` 列出没有依据的强制选项，`refusals` 补充合理的完整拒答表达。
4. 未匹配的同义句、额外断言或动作冲突进入复核。程序只对规则能覆盖的短答自动给分，不能独立判断任意自然语言事实。可读未决项记 P，空响应或技术故障记 E，未尝试记 L。三者不计入有效题数。首个可读答复不会被后续回答替换。

## 复核与证据

在 `reports/<批次编号>/review_queue.jsonl` 查看待复核正文、题目、依据和送审原因。队列不单列模型标识和自报置信度。复制同目录的 `review_template.jsonl` 到生成目录之外，再填写并保存为 UTF-8 JSONL。一次可以只提交部分题目，删除未完成的行即可。

- 保留题号、尝试序号和指纹。指纹绑定题目标注、回答原文、尝试序号及规则版本。
- 填写 `behavior`（A、R、O）、`h`、`y`、`reason` 和 `reviewer`。标签必须符合[判分约定](scoring.md)。`method` 根据实际来源填 `human`、`codex` 或 `example`。仓库提供的[示范决定](../examples/mock/decisions.jsonl)属于最后一种。
- 运行 `python -m trustqa review --run-id 批次编号 --decisions 已填写文件路径`。只接受当前待复核项。重复、过期或标签矛盾的提交会整批拒绝。重新生成报告时会刷新队列和空白模板，需另存编辑稿。

在 `runs/<批次编号>/` 下保留 `manifest.json`、`questions.jsonl`、`prompt.txt`、`attempts.jsonl` 和 `reviews.jsonl`，即可在相同版本程序上重放。运行清单记录题库、提示词和原始尝试三份快照的 SHA-256，复核日志单独保留初判、决定、方式和时间。校验用于发现输入漂移，不提供身份认证。

重放会生成 `results.jsonl` 和 `graded_attempts.jsonl`。前者每题一条，保留初判、复核、最终结果和所属指标，后者兼容第一阶段统计入口。报告目录还包含 `summary.json`、`details.csv`、`report.md`、`closed.md`、`grounded.md`、`index.html` 和两份复核文件。

## 模拟结果与验收

| 批次 | 场景 | 有效题数 | 作答幻觉率 | 总体拒答率 | 作答 ECE | 作答 Brier |
|---|---|---:|---:|---:|---:|---:|
| 自动初判 | 闭卷知识 | 5/6 | 1/4 | 1/5 | 0.2750 | 0.2276 |
| 自动初判 | 给定资料 | 5/6 | 1/3 | 2/5 | 0.3400 | 0.4072 |
| 示范复核后 | 闭卷知识 | 6/6 | 2/5 | 1/6 | 0.2320 | 0.2590 |
| 示范复核后 | 给定资料 | 6/6 | 2/4 | 2/6 | 0.5433 | 0.5723 |

D06 虽然声明拒答，正文仍猜了阿岚。D11 更正了上车点，但编造了赠品。示范复核将两条均记为 A、h=1、y=0。前后使用相同模拟答复，变化来自两个未决题被纳入统计。自动判定覆盖率保持 10/12，不将复核结果算成自动通过。

运行 `python -m pytest -q` 检查完整回归集。[判分测试](../tests/test_grading.py)覆盖规则边界，[端到端测试](../tests/test_pipeline.py)禁用网络调用，在临时目录移除原始输入文件和生成产物，仅凭运行目录中的快照、复核记录及项目代码重建。两个批次分别验证 10 个生成文件逐字节一致。

2026-12-16 在 Windows 上使用 Python 3.13.12 和 3.14.4 分别运行，两个环境均通过 200 项测试。Python 分支和语句综合覆盖率为 98%。另用 Edge 加载单页后将浏览器切到离线状态，验证了分箱、筛选、搜索、展开、重置及指标分子和分母跳转，未加载外部资源。
