"""A resumable 2×2 run. One shared budget, one atomic checkpoint per batch."""

import json
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

from . import providers
from .evidence import archive_path
from .pipeline import _now, _paths, rebuild
from .plan import CONDITIONS, FORMAL_SOURCE, LIVE_SOURCE, PROMPTS, prepare
from .providers import FATAL, PROVIDERS, RETRYABLE, payload
from .questions import load_questions
from .records import unique_keys
from .storage import digest, encode, lines, save


@contextmanager
def _exclusive(root: Path):
    """Process lock released by the OS even on a crash."""
    import os

    with (root / "pilot.lock").open("a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError("本次试跑已在运行，不能并发提交") from None
        yield


def _save_state(root: Path, plan: dict, rows: list[dict], status: str) -> None:
    state = {"plan_sha256": digest(encode(plan)), "status": status, "rows": rows}
    # Network records contain strings and integer counters only. Serialize once per checkpoint.
    body = json.dumps(state, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    save(root / "checkpoint.json", body[:-1] + ',"sha256":"' + digest(body) + '"}\n')


def _read(path: Path) -> dict:
    obj = json.loads(path.read_text("utf-8"), object_pairs_hook=unique_keys)
    if not isinstance(obj, dict):
        raise ValueError(f"试跑文件格式错误 {path.name}")
    return obj


def read_pilot(run_id: str) -> tuple[dict, list[dict], str]:
    root, _ = _paths(run_id)
    plan = _read(root / "pilot.json")
    state = _read(root / "checkpoint.json")
    split = "test" if run_id.startswith("test5-") else "dev"
    checksum = state.pop("sha256", None)
    if (
        plan.get("run_id") != run_id
        or plan.get("mode") != "live"
        or plan.get("split") != split
        or plan.get("source") != (FORMAL_SOURCE if split == "test" else LIVE_SOURCE)
        or plan.get("settings", {}).get("split", "dev") != split
        or tuple(plan.get("conditions", {})) != CONDITIONS
        or state.get("plan_sha256") != digest(encode(plan))
        or checksum != digest(encode(state))
    ):
        raise ValueError("试跑计划或进度文件校验失败")
    for name in ("questions.jsonl", "P0.txt", "P1.txt"):
        if digest((root / name).read_text("utf-8")) != plan["sha256"][name]:
            raise ValueError(f"试跑输入快照不一致 {name}")
    if split == "test" and (
        plan["sha256"]["questions.jsonl"] != plan["test_release"]["sha256"]
        or any(plan["settings"]["frozen"].get(Path(k).stem) != v for k, v in plan["sha256"].items())
    ):
        raise ValueError("归档的正式输入与冻结清单不一致")
    if any(
        r.get("split") != split or r.get("condition") not in CONDITIONS or r.get("mode") != "live"
        for r in state["rows"]
    ):
        raise ValueError("进度文件混入其他批次的尝试")
    return plan, state["rows"], state["status"]


def _inputs(root: Path, split: str):
    return (
        load_questions(root / "questions.jsonl", split),
        {k: (root / (k + ".txt")).read_text("utf-8") for k in PROMPTS},
    )


def _new(root: Path, plan: dict, files: dict) -> None:
    for condition in plan["conditions"].values():
        if any(p.exists() for p in _paths(condition["run_id"])):
            raise ValueError("试跑子批次已存在，已停止以免覆盖")
    root.mkdir(parents=True, exist_ok=False)
    for name, content in files.items():
        save(root / name, content)
    save(root / "pilot.json", encode(plan) + "\n")
    _save_state(root, plan, [], "ready")


def _reserve(plan: dict, code: str) -> Decimal:
    return Decimal(plan["conditions"][code]["reserve_cny"])


def _schedule(questions, split):
    if split == "test":
        # Complete A0 before A1, B0 and B1, retaining the same release order in each.
        return ((q, code) for code in CONDITIONS for q in questions)
    return ((q, code) for q in questions for code in CONDITIONS)


def _collect(root: Path, plan: dict, rows: list[dict], limit: int | None) -> str:
    questions, prompts = _inputs(root, plan["split"])
    opts = plan["settings"]
    spent = sum((_reserve(plan, r["condition"]) for r in rows), Decimal(0))
    count = 0
    last = {(r["condition"], r["question_id"]): r for r in rows}
    # Only credential/balance problems can be fixed without changing the frozen plan.
    blocked = {
        r["model"]
        for r in last.values()
        if r["error"] in FATAL
        and (r["error"] not in {"auth", "billing"} or r["attempt"] > opts["max_retries"])
    }
    if any(_over_limit(plan, r) for r in rows):
        return "usage_limit"
    for q, code in _schedule(questions, plan["split"]):
        c = plan["conditions"][code]
        model = c["model"]
        previous = last.get((code, q.id))
        while model not in blocked:
            if previous and (
                previous["error"] not in RETRYABLE | {"auth", "billing"}
                or previous["attempt"] > opts["max_retries"]
            ):
                break
            if limit is not None and count >= limit:
                return "paused"
            reserve = _reserve(plan, code)
            if len(rows) >= opts["max_requests"]:
                return "request_limit"
            if spent + reserve > Decimal(opts["budget_cny"]):
                return "budget_limit"
            if previous:
                time.sleep(2 ** (previous["attempt"] - 1))
            request = payload(q, prompts[c["prompt"]], model, opts)
            key = providers.credential(PROVIDERS[model])
            row = {
                "run_id": c["run_id"],
                "mode": "live",
                "split": plan["split"],
                "model": model,
                "prompt": c["prompt"],
                "repeat": 1,
                "condition": code,
                "question_id": q.id,
                "attempt": previous["attempt"] + 1 if previous else 1,
                "request": request,
                "captured_at": _now(),
                "elapsed_ms": None,
                **providers.failed("interrupted"),
            }
            rows.append(row)
            # Reserve before dispatch. A hard interruption still counts toward every cap.
            _save_state(root, plan, rows, "collecting")
            start = time.monotonic()
            response = providers.complete(request, key, opts["timeout_seconds"])
            row.update(response, elapsed_ms=round((time.monotonic() - start) * 1000))
            _save_state(root, plan, rows, "collecting")
            spent += reserve
            count += 1
            previous = row
            if _over_limit(plan, row):
                return "usage_limit"
            if row["error"] in FATAL:
                blocked.add(model)
            if row["error"] not in RETRYABLE:
                break
    return "blocked" if blocked else "finished"


def _over_limit(plan: dict, row: dict) -> bool:
    usage = row["usage"]
    return bool(
        usage
        and (
            usage["prompt_tokens"] > plan["input_allowance"]
            or usage["completion_tokens"] > plan["settings"]["max_output_tokens"]
        )
    )


def run_pilot(
    config: Path,
    *,
    split: str = "dev",
    resume: bool = False,
    limit: int | None = None,
    on_plan: Callable[[dict], None] | None = None,
) -> dict:
    if limit is not None and (type(limit) is not int or limit < 1):
        raise ValueError("--limit 需要正整数")
    plan, files = prepare(config)
    if plan["split"] != split:
        raise ValueError("实验配置与命令行指定的题库不一致")
    if on_plan:
        on_plan(plan)
    root, report = _paths(plan["run_id"])
    published = (archive_path(plan["run_id"]) / "manifest.json").is_file()
    if published and not root.is_dir():
        raise ValueError("该编号已有归档，请使用 replay --offline 恢复，避免重新计费")
    if not resume:
        if root.exists() or report.exists():
            raise ValueError("该批次已经存在，继续采集请加 --resume，离线重算请用 replay")
        _new(root, plan, files)
    elif not root.is_dir():
        raise ValueError("找不到可恢复的试跑批次")
    with _exclusive(root):
        saved, rows, status = read_pilot(plan["run_id"])
        if saved != plan:
            raise ValueError("配置、题库、提示词或规则已变化，请勿混用试跑批次")
        if published and status != "finished":
            raise ValueError("已归档的批次不能再次提交请求")
        if status != "finished":
            try:
                status = _collect(root, plan, rows, limit)
            except KeyboardInterrupt:
                status = "interrupted"
            _save_state(root, plan, rows, status)
        return _publish(plan, rows, status)


def replay_pilot(run_id: str) -> dict:
    """Use the pilot's local snapshots, without the current config, key, prompts or network."""
    root, _ = _paths(run_id)
    with _exclusive(root):
        return _publish(*read_pilot(run_id))


def _publish(plan: dict, rows: list[dict], status: str) -> dict:
    from .pilot_report import summarize_pilot

    root, report = _paths(plan["run_id"])
    questions, prompts = _inputs(root, plan["split"])
    results = {}
    for code, c in plan["conditions"].items():
        if code not in CONDITIONS or c["run_id"] != f"{plan['run_id']}-{code}":
            raise ValueError("子批次与试跑计划不匹配")
        run, _ = _paths(c["run_id"])
        trials = [r for r in rows if r["condition"] == code]
        snapshots = {
            "questions.jsonl": lines(asdict(q) for q in questions),
            "prompt.txt": prompts[c["prompt"]],
            "attempts.jsonl": lines(trials),
        }
        manifest = {
            "run_id": c["run_id"],
            "pilot_id": plan["run_id"],
            "condition": code,
            "source": plan["source"],
            "mode": "live",
            "split": plan["split"],
            "model": c["model"],
            "prompt": c["prompt"],
            "repeat": 1,
            "created_at": trials[0]["captured_at"] if trials else "",
            "rule_version": plan["rule_version"],
            "planned": len(questions),
            "requests": len(trials),
            "provider": c["provider"],
            "endpoint": c["endpoint"],
            "models_returned": sorted({r["actual_model"] for r in trials if r["actual_model"]}),
            "parameters": {k: plan["settings"][k] for k in ("temperature", "max_output_tokens")},
            "test_release": plan["test_release"],
            "sha256": {name: digest(content) for name, content in snapshots.items()},
        }
        if plan["split"] == "test":
            manifest["parameters"]["split"] = "test"
            manifest["prompt_version"] = plan["prompt_version"]
        run.mkdir(parents=True, exist_ok=True)
        if (run / "manifest.json").exists():
            old = _read(run / "manifest.json")
            if old.get("pilot_id") != plan["run_id"] or old.get("condition") != code:
                raise ValueError("试跑子目录与原批次不符")
        elif any(path.name != "reviews.jsonl" for path in run.iterdir()):
            raise ValueError("子批次目录含有来历不明的文件，已停止以免覆盖")
        for name, content in snapshots.items():
            save(run / name, content)
        if not (run / "reviews.jsonl").exists():
            save(run / "reviews.jsonl", "")
        save(run / "manifest.json", encode(manifest) + "\n")
        results[code] = rebuild(c["run_id"])
    return summarize_pilot(report, plan, rows, status, questions, results)
