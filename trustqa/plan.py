"""Bind live inputs, public API settings and conservative spend limits."""

import json
import re
import tomllib
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

from .audit import TEST, audit
from .grading import RULE_VERSION
from .pipeline import DEV, _paths
from .providers import PROVIDERS, TOKEN, payload
from .questions import load_questions
from .records import unique_keys
from .storage import digest, encode, lines

CONDITIONS = ("A0", "A1", "B0", "B1")
INPUT_ALLOWANCE = 4096
MILLION = Decimal(1_000_000)
PRICE_DATE = "2026-12-29"
LIVE_SOURCE = "真实 API · 开发集试跑"
FORMAL_SOURCE = "真实 API · 正式评测"
PROMPTS = {"P0": Path("prompts/p0.txt"), "P1": Path("prompts/p1.txt")}


def money(value: Decimal) -> str:
    return f"{value:.8f}"


def price(rates: dict, inputs: int, outputs: int, cached: int = 0) -> Decimal:
    return (
        (inputs - cached) * Decimal(rates["input"])
        + cached * Decimal(rates["cached"])
        + outputs * Decimal(rates["output"])
    ) / MILLION


def settings(path: Path) -> dict:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError:
        raise ValueError("配置不是有效的 UTF-8 TOML") from None
    formal = data.get("split") == "test"
    limits = {
        "max_requests": (1, 528 if formal else 60),
        "max_retries": (0, 1 if formal else 2),
        "timeout_seconds": (1, 120),
        "max_output_tokens": (256, 256) if formal else (64, 512),
        "temperature": (0, 0),
    }
    extra = {"split", "frozen"} if formal else set()
    if formal:
        limits["sample_seed"] = (0, 2**32 - 1)
    if set(data) != {"run_id", "budget_cny", "models", *limits, *extra}:
        raise ValueError("运行配置字段不符，请对照 configs 目录，凭据另行保管")
    for k, (low, high) in limits.items():
        if type(data[k]) is not int or not low <= data[k] <= high:
            raise ValueError(f"{k} 应为 {low} 到 {high} 之间的整数")
    cap = data["budget_cny"]
    ceiling = Decimal("3.19") if formal else Decimal("25")
    if (
        not isinstance(cap, str)
        or not re.fullmatch(r"[0-9]{1,2}(?:\.[0-9]{1,8})?", cap)
        or not 0 < Decimal(cap) <= ceiling
    ):
        raise ValueError(f"本阶段 budget_cny 必须是大于零且至多 {ceiling} 元的金额字符串")
    if data["models"] != {"A": "deepseek-flash", "B": "qwen-flash"}:
        raise ValueError("模型配置须与两家已核准的官方接口一致")
    name = data["run_id"]
    prefix = "test5-" if formal else "dev4-"
    if (
        not isinstance(name, str)
        or TOKEN.search(name)
        or not re.fullmatch(prefix + r"[a-zA-Z0-9_-]{1,50}", name)
    ):
        raise ValueError(f"运行编号须以 {prefix} 开头并使用字母、数字、下划线或连字符")
    _paths(name)
    return data


def prepare(config: Path) -> tuple[dict, dict[str, str]]:
    """Only explicitly marked test configs can schedule the audited formal release."""
    opts = settings(config)
    split = opts.get("split", "dev")
    formal = split == "test"
    bank = audit()["release"]
    questions = load_questions(TEST if formal else DEV, split)
    prompts = {key: p.read_text("utf-8-sig").strip() for key, p in PROMPTS.items()}
    if not prompts["P0"] or not prompts["P1"].startswith(prompts["P0"] + "\n"):
        raise ValueError("P1 必须保留完整 P0，再另起一行增加证据检查提示")
    lock = json.loads(
        Path("prompts/manifest.json").read_text("utf-8"), object_pairs_hook=unique_keys
    )
    hashes = {k + ".txt": digest(text) for k, text in prompts.items()}
    if lock != {"version": "1.0.0", "sha256": hashes}:
        raise ValueError("提示词与冻结清单不一致，请核对 P0 和 P1")
    files = {
        "questions.jsonl": lines(asdict(q) for q in questions),
        **{k + ".txt": v for k, v in prompts.items()},
    }
    if any(TOKEN.search(content) for content in files.values()):
        raise ValueError("输入快照包含疑似密钥，已停止")
    if formal and (
        bank["version"] != "1.0.0"
        or digest(files["questions.jsonl"]) != bank["sha256"]["data/test.jsonl"]
        or opts["frozen"] != {Path(k).stem: digest(v) for k, v in files.items()}
    ):
        raise ValueError("正式题或提示词与实验配置的冻结版本不符")
    conditions = {}
    for code in CONDITIONS:
        model = opts["models"][code[0]]
        public = PROVIDERS[model].public()
        prompt = "P" + code[1]
        sizes = [len(encode(payload(q, prompts[prompt], model, opts)).encode()) for q in questions]
        if max(sizes) + 512 > INPUT_ALLOWANCE:
            raise ValueError("单次请求超过输入预留范围，请核查题目或提示词")
        reserve = price(public["rates"], INPUT_ALLOWANCE, opts["max_output_tokens"])
        conditions[code] = {
            **public,
            "run_id": f"{opts['run_id']}-{code}",
            "prompt": prompt,
            "planned": len(questions),
            "max_bytes": max(sizes),
            "reserve_cny": money(reserve),
        }
    per_call = [Decimal(info["reserve_cny"]) for info in conditions.values()]
    count = len(conditions) * len(questions)
    nominal = sum(per_call) * len(questions)
    extra = max(0, min(opts["max_requests"] - count, count * opts["max_retries"]))
    # This is the reserve for a complete matrix. During collection every technical
    # retry is charged to the shared cap *before* sending, even if it displaces a slot.
    reserve = nominal + extra * max(per_call)
    if opts["max_requests"] < count:
        reserve = min(nominal * (1 + opts["max_retries"]), max(per_call) * opts["max_requests"])
    plan = {
        "run_id": opts["run_id"],
        "mode": "live",
        "split": split,
        "source": FORMAL_SOURCE if formal else LIVE_SOURCE,
        "settings": opts,
        "conditions": conditions,
        "rule_version": RULE_VERSION,
        "prompt_version": lock["version"],
        "prices_as_of": PRICE_DATE,
        "input_allowance": INPUT_ALLOWANCE,
        "planned": count,
        "base_reserve_cny": money(nominal),
        "max_reserve_cny": money(reserve),
        "test_release": {"version": bank["version"], "sha256": bank["sha256"]["data/test.jsonl"]},
        "sha256": {name: digest(content) for name, content in files.items()},
    }
    return plan, files


def describe(plan: dict) -> str:
    opts = plan["settings"]
    return "\n".join(
        [
            f"{plan['source']} · {plan['run_id']} | "
            + (
                "120 道正式题，每个场景 60 道"
                if plan["split"] == "test"
                else "仅 12 道开发题，每个场景 6 道"
            ),
            *(
                f"{k}  {c['model']} / {c['prompt']}  {c['planned']} 次"
                for k, c in plan["conditions"].items()
            ),
            f"计划 {plan['planned']} 次，含重试最多 {opts['max_requests']} 次，单次最多输出 {opts['max_output_tokens']} token",
            f"总上限 {opts['budget_cny']} 元，计划预留 {plan['max_reserve_cny']} 元。每次尝试按该模型单价预扣，达到任一上限即停止。"
            + (" 请求限额不足以覆盖全部题目。" if opts["max_requests"] < plan["planned"] else ""),
        ]
    )
