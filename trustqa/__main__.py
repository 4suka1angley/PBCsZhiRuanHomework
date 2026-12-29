"""Local validation and replay, plus explicitly selected development API runs."""

import argparse
import json
import sys
from io import TextIOWrapper
from pathlib import Path

from .attempts import Attempt
from .metrics import summarize
from .questions import SPLITS, check_overlap, distribution, load_questions
from .records import load_records


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m trustqa", description="可信问答评测、复核与离线重放"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    audit = commands.add_parser("audit", help="复查正式题、跨集重合和冻结清单")
    audit.add_argument("--json", action="store_true", help="输出分布、校验值与相似候选")
    audit.add_argument("--freeze", metavar="VERSION", help="首次冻结，已有清单时拒绝覆盖")
    catalog = commands.add_parser("catalog", help="重建本地题库清单或仅输出题面")
    catalog.add_argument("--blind", action="store_true", help="仅向终端输出题号、题干和材料 JSONL")
    for name, help_text in (("validate", "校验题库和配额"), ("stats", "计算已判分记录的指标")):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--split", choices=SPLITS, required=True)
        command.add_argument("--input", type=Path, help="题库 JSONL 文件")
        command.add_argument("--against", type=Path, help="用于跨集检查的另一份 dev/test 题库")
        command.add_argument("--json", action="store_true", help="输出结构化 JSON，空分母为 null")
        if name == "stats":
            command.add_argument("--attempts", type=Path, help="单个运行条件的已判分尝试记录")
    plan = commands.add_parser("plan", help="离线核对实验条件和费用上限，不读取密钥")
    plan.add_argument("--config", type=Path, required=True)
    run = commands.add_parser("run", help="正式或开发评测，只有显式的 live 模式会请求模型")
    run.add_argument("--split", choices=["dev", "test"], required=True)
    run.add_argument("--mode", choices=["mock", "live"], required=True)
    run.add_argument("--config", type=Path, help="真实评测的配置文件，内含运行编号")
    run.add_argument("--resume", action="store_true", help="继续同一真实评测，只补缺项")
    run.add_argument("--limit", type=int, help="本次最多新发出的请求数，包含重试")
    run.add_argument("--run-id", help="不指定时新建唯一编号")
    run.add_argument("--responses", type=Path, help="自定义模拟原始响应 JSONL")
    replay = commands.add_parser("replay", help="仅从冻结输入和复核记录离线重算")
    replay.add_argument("--offline", action="store_true", help="显式指定离线模式（默认）")
    review = commands.add_parser("review", help="应用复核决定并重算，保留自动判分")
    review.add_argument("--decisions", type=Path, required=True)
    for cmd in (review, replay):
        cmd.add_argument("--run-id", required=True)
    for cmd in (plan, run, replay, review):
        cmd.add_argument("--json", action="store_true", help="输出结构化汇总")
    args = parser.parse_args()
    if args.command == "run":
        if args.mode == "live":
            if args.config is None or args.run_id is not None or args.responses is not None:
                parser.error("live 需要 --config，不能使用 --run-id 或 --responses")
            if args.split == "test":
                from .plan import settings

                try:
                    if settings(args.config).get("split") != "test":
                        parser.error("正式评测只允许使用正式实验配置")
                except (OSError, ValueError) as exc:
                    parser.error(str(exc))
        elif args.split != "dev":
            parser.error("正式评测禁止使用模拟数据")
        elif args.config is not None or args.resume or args.limit is not None:
            parser.error("mock 不使用 --config、--resume 或 --limit")
    return args


def _run(args: argparse.Namespace) -> dict:
    example = args.split == "example"
    default = Path("examples/questions.jsonl") if example else Path("data") / f"{args.split}.jsonl"
    path = args.input or default
    items = load_questions(path, args.split)
    report = {"split": args.split, "distribution": distribution(items), "checked_against": None}
    if example:
        if args.against:
            raise ValueError("示例集不参与 dev/test 跨集检查")
    else:
        other = "dev" if args.split == "test" else "test"
        peer = args.against or path.with_name(f"{other}.jsonl")
        if args.against or peer.exists():
            check_overlap(items, load_questions(peer, other))
            report["checked_against"] = str(peer)

    if args.command == "stats":
        attempts_path = args.attempts
        if attempts_path is None:
            if not example or args.input:
                raise ValueError("请用 --attempts 指定对应的已判分尝试记录")
            attempts_path = Path("examples/graded_attempts.jsonl")
        attempts = load_records(attempts_path, Attempt)
        report["statistics"] = summarize(items, attempts)
        report["condition"] = None
        if attempts:
            first = attempts[0]
            report["condition"] = {
                key: getattr(first, key) for key in ("run_id", "model", "prompt", "repeat")
            }
    return report


def _number(value: float | None, spec: str = ".4f") -> str:
    return format(value, spec) if value is not None else "N/A"


def _print_summary(report: dict) -> None:
    split = report["split"]
    label = "模拟手算样例，非模型实测" if split == "example" else f"{split} 题库"
    dist = report["distribution"]
    print(f"{label} | 题库校验通过，共 {dist['total']} 题")
    unanswerable = dist["expected"].get("abstain", 0)
    print(
        f"无答案 {unanswerable} 题，陷阱 {dist['traps']} 题，交集 {dist['unanswerable_traps']} 题"
    )
    if split != "example":
        print("跨集检查", report["checked_against"] or "未执行，未找到另一份题库")
    if report.get("condition"):
        print("运行条件", " / ".join(map(str, report["condition"].values())))
    for scene, name in (("closed", "闭卷知识"), ("grounded", "给定资料")):
        groups = dist["scenarios"][scene]
        print(
            f"\n{name}（{sum(groups.values())} 题）",
            "，".join(f"{k} {v}" for k, v in groups.items()),
        )
        if "statistics" not in report:
            continue
        stats = report["statistics"][scene]
        counts = stats["counts"]
        if stats["provisional"]:
            print("  暂定结果，存在失败、待复核或未完成的题目")
        if stats["error_reasons"]:
            print(
                "  最终失败原因", "，".join(f"{k} {v}" for k, v in stats["error_reasons"].items())
            )
        print(
            "  "
            + "  ".join(f"{k}={counts[k]}" for k in ("N", "V", "A", "R", "O", "E", "P", "L", "H"))
        )
        print(f"  请求记录 {counts['attempts']} 条，最终答复格式异常 {counts['format_errors']} 条")
        for key, title in (
            ("hallucination_rate", "作答幻觉率"),
            ("hallucination_per_valid", "全题幻觉占比"),
            ("refusal_rate", "总体拒答率"),
            ("unanswerable_refusal_rate", "无答案题拒答率"),
            ("over_refusal_rate", "应答题误拒率"),
            ("valid_coverage", "有效覆盖率"),
            ("answer_coverage", "作答覆盖率"),
            ("accuracy", "任务正确率"),
            ("correction_rate", "纠错成功率"),
            ("automatic_coverage", "自动判定覆盖率"),
        ):
            rate = stats["rates"][key]
            print(
                f"  {title} {rate['numerator']}/{rate['denominator']}  {_number(rate['value'], '.2%')}"
            )
        for key, title in (
            ("answer_calibration", "作答校准"),
            ("decision_calibration", "全体决策校准"),
        ):
            cal = stats[key]
            coverage = cal["coverage"]
            print(
                f"  {title} {coverage['numerator']}/{coverage['denominator']}  "
                f"ECE {_number(cal['ece'])}  Brier {_number(cal['brier'])}"
            )


def main() -> int:
    args = _parse_args()
    try:
        if args.command == "catalog":
            from .catalog import blind_export, write_catalog

            if args.blind:
                print(blind_export(), end="")
            else:
                print("已生成离线题库清单", write_catalog())
            return 0
        if args.command == "audit":
            from .audit import audit, print_audit

            report = audit(freeze=args.freeze)
        elif args.command == "plan" or (args.command == "run" and args.mode == "live"):
            from .pilot import run_pilot
            from .plan import describe, prepare

            if args.command == "plan":
                report, _ = prepare(args.config)
            else:
                report = run_pilot(
                    args.config,
                    split=args.split,
                    resume=args.resume,
                    limit=args.limit,
                    on_plan=lambda plan: print(describe(plan), file=sys.stderr, flush=True),
                )
        elif args.command in ("run", "replay", "review"):
            from .evidence import archive_path, restore
            from .pipeline import MOCK, _paths, rebuild, run_mock

            if (
                args.command == "replay"
                and not _paths(args.run_id)[0].exists()
                and (archive_path(args.run_id) / "manifest.json").is_file()
            ):
                restore(args.run_id)
            if args.command == "run":
                report = run_mock(args.run_id, args.responses or MOCK)
            elif args.command == "review" and (_paths(args.run_id)[0] / "pilot.json").is_file():
                from .blind import apply_batch

                report = apply_batch(args.run_id, args.decisions)
            elif args.command == "replay" and (_paths(args.run_id)[0] / "pilot.json").is_file():
                from .pilot import replay_pilot

                report = replay_pilot(args.run_id)
            else:
                report = rebuild(args.run_id, getattr(args, "decisions", None))
        else:
            report = _run(args)
    except (OSError, ValueError) as exc:
        print(f"校验失败，{exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
    elif args.command == "audit":
        print_audit(report)
    elif args.command == "plan":
        print(describe(report))
    elif "pilot" in report:
        pilot = report["pilot"]
        totals = report["totals"]
        label = {"replay": "离线重放", "review": "离线复核"}.get(args.command, pilot["source"])
        print(
            f"{label} · {pilot['run_id']} | {report['status']} | "
            f"答复 {totals['received']}/{pilot['planned']}，协议通过 {totals['protocol_ok']}，"
            f"待复核 {totals['P']}，失败 {totals['E']}，未开始 {totals['L']}"
        )
        print(
            f"累计尝试 {totals['requests']}，其中用量未知 {totals['unknown_usage']}，"
            f"已知用量按高峰价估算 {totals['peak_cny']} 元（非账单）"
        )
        print("评测总览", Path("reports") / pilot["run_id"] / "index.html")
        if "review" in report:
            print("复核与抽查队列剩余", report["review"]["remaining"])
    elif "manifest" in report:
        run_id = report["manifest"]["run_id"]
        root = Path("reports") / run_id
        print(f"{report['manifest']['source']} | {run_id} | 本次无模型 API 调用")
        for scene, name in (("closed", "闭卷知识"), ("grounded", "给定资料")):
            metrics = report["statistics"][scene]
            counts, rates = metrics["counts"], metrics["rates"]
            print(
                f"{name}  已判 {counts['V']}/{counts['N']}  "
                f"作答幻觉率 {_number(rates['hallucination_rate']['value'], '.2%')}  "
                f"拒答率 {_number(rates['refusal_rate']['value'], '.2%')}  "
                f"作答 ECE {_number(metrics['answer_calibration']['ece'])}"
                + ("（暂定）" if metrics["provisional"] else "")
            )
        print(f"已复核 {report['reviewed']} 题，待复核 {report['pending']} 题")
        if report["pending"]:
            print("复核队列", root / "review_queue.jsonl")
        print("离线报告", root / "index.html")
    else:
        _print_summary(report)
    if (
        "pilot" in report
        and args.command == "run"
        and report["status"] not in {"finished", "paused"}
    ):
        return 1
    return 0


if __name__ == "__main__":
    # Keep Chinese output intact when redirected to a pipe on Windows.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
