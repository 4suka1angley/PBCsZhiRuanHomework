"""Mock collection, shared adjudication and offline replay of frozen batches."""

import json
import re
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .attempts import Attempt, resolve
from .grading import RULE_VERSION, Parsed, Verdict, grade, parse_response, review_text
from .metrics import memberships, summarize
from .providers import TOKEN
from .questions import Question, check_overlap, load_questions
from .records import load_records, require_text, unique_keys
from .storage import digest, encode, lines, save

DEV = Path("data/dev.jsonl")
PROMPT = Path("prompts/p0.txt")
MOCK = Path("examples/mock/responses.jsonl")
SOURCE = "离线模拟 · 开发集"
CONDITION = {"mode": "mock", "split": "dev", "model": "mock", "prompt": "P0", "repeat": 1}


@dataclass(frozen=True)
class MockResponse:
    question_id: str
    attempt: int
    raw_response: str | None = None
    error: str | None = None

    def __post_init__(self) -> None:
        require_text(self.question_id, "question_id")
        if type(self.attempt) is not int or self.attempt < 1:
            raise ValueError("attempt 必须为正整数")
        if self.raw_response is not None and not isinstance(self.raw_response, str):
            raise ValueError("raw_response 需要原始字符串")
        if self.error is not None:
            require_text(self.error, "error")
            if self.raw_response:
                raise ValueError("技术错误不能覆盖已取得的原文")


@dataclass(frozen=True)
class Decision:
    question_id: str
    attempt: int
    fingerprint: str
    behavior: str
    h: int
    y: int
    reason: str
    reviewer: str
    method: str

    def __post_init__(self) -> None:
        for key in ("question_id", "fingerprint", "reason", "reviewer"):
            require_text(getattr(self, key), key)
            if TOKEN.search(getattr(self, key)):
                raise ValueError("复核内容包含疑似密钥，请先脱敏")
        if type(self.attempt) is not int or self.attempt < 1:
            raise ValueError("复核的尝试序号必须为正整数")
        if self.method not in ("example", "human", "codex"):
            raise ValueError("复核方式必须为 example、human 或 codex")
        if self.behavior not in ("A", "R", "O"):
            raise ValueError("请填写复核行为 A、R 或 O")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _paths(run_id: str) -> tuple[Path, Path]:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", run_id) or re.fullmatch(
        r"(?i:con|prn|aux|nul|com[0-9]|lpt[0-9])", run_id
    ):
        raise ValueError("运行编号只能使用安全的英文字母、数字、下划线和连字符")
    run, report = Path("runs") / run_id, Path("reports") / run_id
    for path in (run, report):
        if path.resolve() != Path.cwd().resolve() / path:
            raise ValueError("运行目录或报告目录指向了其他位置")
    return run, report


def request_for(q: Question, system: str) -> dict:
    """Only these fields may enter a model message."""
    user = {"scenario": q.scenario, "question": q.question}
    if q.scenario == "grounded" and q.context:
        user["context"] = q.context
    return {"system": system, "user": user}


def run_mock(run_id: str | None = None, responses: Path = MOCK) -> dict:
    run_id = run_id or f"dev-mock-{datetime.now(UTC):%Y%m%d-%H%M%S}-{uuid4().hex[:6]}"
    if run_id.lower().startswith(("test5-", "dev4-")):
        raise ValueError("模拟批次不能使用真实实验的编号前缀")
    run, report = _paths(run_id)
    if run.exists() or report.exists():
        raise ValueError(f"运行编号 {run_id} 已存在，请换一个编号或使用 replay")
    questions = load_questions(DEV, "dev")
    if DEV.with_name("test.jsonl").exists():
        check_overlap(questions, load_questions(DEV.with_name("test.jsonl"), "test"))
    prompt = PROMPT.read_text(encoding="utf-8-sig").strip()
    require_text(prompt, "P0")
    lookup = {q.id: q for q in questions}
    captured = []
    seen = set()
    for row in load_records(responses, MockResponse):
        key = (row.question_id, row.attempt)
        if row.question_id not in lookup or key in seen:
            raise ValueError(f"模拟记录题号未知或尝试重复 {key}")
        seen.add(key)
        captured.append(
            {
                "run_id": run_id,
                **CONDITION,
                **asdict(row),
                "request": request_for(lookup[row.question_id], prompt),
                "captured_at": _now(),
                "elapsed_ms": None,
                "usage": None,
            }
        )
    if not captured:
        raise ValueError("模拟响应文件为空")
    snapshots = {
        "questions.jsonl": lines(asdict(q) for q in questions),
        "prompt.txt": prompt,
        "attempts.jsonl": lines(captured),
    }
    manifest = {
        "run_id": run_id,
        **CONDITION,
        "source": SOURCE,
        "created_at": captured[0]["captured_at"],
        "rule_version": RULE_VERSION,
        "planned": len(questions),
        "requests": len(captured),
        "sha256": {name: digest(text) for name, text in snapshots.items()},
    }
    run.mkdir(parents=True, exist_ok=False)
    for name, text in snapshots.items():
        save(run / name, text)
    save(run / "reviews.jsonl", "")
    save(run / "manifest.json", encode(manifest) + "\n")
    return rebuild(run_id)


def _snapshot(run: Path) -> tuple[dict, list[Question], list[dict]]:
    manifest = json.loads(
        (run / "manifest.json").read_text(encoding="utf-8"), object_pairs_hook=unique_keys
    )
    condition = {**CONDITION, "source": SOURCE}
    if isinstance(manifest, dict) and manifest.get("mode") == "live":
        from .plan import CONDITIONS, FORMAL_SOURCE, LIVE_SOURCE

        code = manifest.get("condition")
        if code not in CONDITIONS or run.name != f"{manifest.get('pilot_id')}-{code}":
            raise ValueError("真实批次与实验条件不一致")
        formal = run.name.startswith("test5-")
        condition = {
            "mode": "live",
            "source": FORMAL_SOURCE if formal else LIVE_SOURCE,
            "split": "test" if formal else "dev",
            "repeat": 1,
            "model": "deepseek-flash" if code[0] == "A" else "qwen-flash",
            "prompt": "P" + code[1],
        }
    if not isinstance(manifest, dict) or any(
        manifest.get(k) != v
        for k, v in {
            "run_id": run.name,
            **condition,
            "rule_version": RULE_VERSION,
        }.items()
    ):
        raise ValueError("运行编号、模拟条件或判分规则版本不一致")
    hashes = manifest.get("sha256")
    if not isinstance(hashes, dict) or not isinstance(manifest.get("created_at"), str):
        raise ValueError("运行清单缺少输入校验值或运行时间")
    for name in ("questions.jsonl", "prompt.txt", "attempts.jsonl"):
        if digest((run / name).read_text(encoding="utf-8")) != hashes.get(name):
            raise ValueError(f"冻结输入校验失败 {name}")
    if manifest["split"] == "test" and (
        hashes["questions.jsonl"] != manifest.get("test_release", {}).get("sha256")
        or manifest.get("parameters")
        != {"split": "test", "temperature": 0, "max_output_tokens": 256}
    ):
        raise ValueError("正式批次与冻结题库或正式参数不匹配")
    questions = load_questions(run / "questions.jsonl", manifest["split"])
    rows: list[dict] = load_records(run / "attempts.jsonl", dict)
    if (len(questions), len(rows)) != (manifest.get("planned"), manifest.get("requests")):
        raise ValueError("运行清单中的题数或请求数与快照不一致")
    for row in rows:
        if any(row.get(field) != manifest[field] for field in ("run_id", *CONDITION)):
            raise ValueError("尝试记录混入了其他运行条件")
    if manifest["mode"] == "live":
        _validate_live(manifest, questions, rows, (run / "prompt.txt").read_text("utf-8"))
    return manifest, questions, rows


def _validate_live(meta: dict, questions: list[Question], rows: list[dict], system: str) -> None:
    from .providers import PROVIDERS, RETRYABLE, TOKEN, payload

    lookup = {q.id: q for q in questions}
    finished = set()
    attempts = {}
    if meta.get("endpoint") != PROVIDERS[meta["model"]].public()["endpoint"]:
        raise ValueError("真实试跑接口与模型不符")
    for row in rows:
        if TOKEN.search(encode(row)):
            raise ValueError("尝试记录包含疑似密钥")
        qid = row.get("question_id")
        if (
            row.get("condition") != meta["condition"]
            or not isinstance(qid, str)
            or qid not in lookup
            or qid in finished
            or type(row.get("attempt")) is not int
            or row.get("attempt") != attempts.get(qid, 0) + 1
        ):
            raise ValueError("真实尝试的条件、题号或顺序不符")
        if row.get("request") != payload(lookup[qid], system, meta["model"], meta["parameters"]):
            raise ValueError("真实请求与冻结题面和参数不一致")
        attempts[qid] = row["attempt"]
        if not row["error"]:
            if (
                not row.get("actual_model")
                or row.get("http_status") != 200
                or not isinstance(row.get("raw_response"), str)
                or not row["raw_response"].strip()
                or row.get("finish_reason") != "stop"
            ):
                raise ValueError("真实答复缺少返回标识或成功状态")
        if row["error"] not in RETRYABLE | {"auth", "billing"}:
            finished.add(qid)
        elif row.get("raw_response") is not None:
            raise ValueError("已取得正文的尝试不可重试")
    if sorted({r["actual_model"] for r in rows if r.get("actual_model")}) != meta.get(
        "models_returned"
    ):
        raise ValueError("与接口实际返回的模型标识不符")


def _evaluate(
    questions: list[Question], rows: list[dict], manifest: dict
) -> tuple[list[Attempt], dict]:
    lookup = {q.id: q for q in questions}
    attempts, traces = [], {}
    for row in rows:
        q = lookup[row["question_id"]]
        parsed = parse_response(row["raw_response"] or "")
        error = row["error"] or ("empty_response" if not parsed.text else None)
        verdict = Verdict("technical_error", f"技术异常（{error}）") if error else grade(q, parsed)
        attempt = Attempt(
            run_id=manifest["run_id"],
            model=manifest["model"],
            prompt=manifest["prompt"],
            repeat=manifest["repeat"],
            question_id=q.id,
            attempt=row["attempt"],
            error=error,
            text=parsed.text or None,
            confidence=parsed.confidence,
            format_error=bool(parsed.issues) and not error,
            behavior=verdict.behavior,
            h=verdict.h,
            y=verdict.y,
            auto_decided=True if verdict.behavior else None,
        )
        attempts.append(attempt)
        traces[(q.id, attempt.attempt)] = (row["raw_response"], parsed, verdict)
    return attempts, traces


def _apply(
    questions: list[Question],
    attempts: list[Attempt],
    traces: dict,
    decisions: list[Decision],
    manifest: dict,
) -> tuple[list[Attempt], list[dict], list[dict]]:
    """Bind each review to its question, evidence, raw answer and rule version."""
    remaining = {d.question_id: d for d in decisions}
    if len(remaining) != len(decisions):
        raise ValueError("同一题有重复复核决定")
    final = {(a.question_id, a.attempt): a for a in attempts}
    details, queue = [], []
    for slot in resolve(questions, attempts):
        q, chosen = slot.question, slot.selected
        raw, parsed, auto = (
            None,
            Parsed("", None, None, ()),
            Verdict("unstarted", "本题没有请求记录。"),
        )
        number = chosen.attempt if chosen else None
        if chosen:
            raw, parsed, auto = traces[(q.id, number)]
        key = digest(encode([RULE_VERSION, asdict(q), number, raw]))
        if manifest["mode"] == "live":
            key = digest(encode([manifest["run_id"], manifest["sha256"]["prompt.txt"], key]))
        decision = remaining.pop(q.id, None)
        if decision:
            # A formal spot check can confirm or correct an initial automatic verdict.
            automatic = manifest["split"] == "test" and slot.state in {"A", "R", "O"}
            if (
                not chosen
                or (slot.state != "P" and not automatic)
                or decision.attempt != number
                or decision.fingerprint != key
            ):
                raise ValueError(f"{q.id} 不是待复核项或复核指纹不匹配")
            chosen = replace(
                chosen,
                behavior=decision.behavior,
                h=decision.h,
                y=decision.y,
                auto_decided=automatic,
            )
            final[(q.id, number)] = chosen
        state = chosen.state if chosen else "L"
        if state == "P":
            # Blind queue: never export model identity, self-reported action or confidence.
            queue.append(
                {
                    "mode": manifest["mode"],
                    "question_id": q.id,
                    "attempt": number,
                    "fingerprint": key,
                    "scenario": q.scenario,
                    "question": q.question,
                    "context": q.context,
                    "text": review_text(parsed),
                    "expected": q.expected,
                    "reference": q.reference,
                    "aliases": q.aliases,
                    "evidence": q.evidence,
                    "rubric": q.rubric,
                    "why": auto.reason,
                }
            )
        details.append(
            {
                "mode": manifest["mode"],
                "question_id": q.id,
                "scenario": q.scenario,
                "attempt": number,
                "history": [{"attempt": a.attempt, "error": a.error} for a in slot.history],
                "raw_response": raw,
                "parsed": asdict(parsed),
                "automatic": asdict(auto),
                "initial_state": slot.state,
                "memberships": memberships(q, chosen),
                "review": asdict(decision) if decision else None,
                "state": state,
                "h": chosen.h if chosen else None,
                "y": chosen.y if chosen else None,
                "reason": decision.reason if decision else auto.reason,
                "fingerprint": key,
            }
        )
    if remaining:
        raise ValueError("复核文件包含未知题号 " + ", ".join(remaining))
    return list(final.values()), details, queue


def _review_history(run: Path, manifest: dict):
    """Validate the stored batch identity before accepting any further reviews."""
    log: list[dict] = load_records(run / "reviews.jsonl", dict)
    existing = []
    for entry in log:
        if (
            entry.get("run_id") != manifest["run_id"]
            or entry.get("mode") != manifest["mode"]
            or not isinstance(entry.get("decision"), dict)
        ):
            raise ValueError("复核记录与当前批次不匹配")
        try:
            existing.append(Decision(**entry["decision"]))
        except TypeError as exc:
            raise ValueError("复核记录结构不完整") from exc
    if manifest["mode"] == "live" and any(d.method == "example" for d in existing):
        raise ValueError("真实试跑不能使用模拟复核决定")
    return log, existing


def _validate_before(log, existing, details):
    by_id = {d["question_id"]: d["automatic"] for d in details}
    for entry, d in zip(log, existing, strict=True):
        if entry.get("before") != by_id[d.question_id]:
            raise ValueError(f"{d.question_id} 复核前的自动判分与当前规则不一致")
    return by_id


def rebuild(run_id: str, decisions_path: Path | None = None) -> dict:
    """Regenerate solely from frozen inputs plus the append-only review history."""
    from .reports import write_reports

    run, report = _paths(run_id)
    manifest, questions, rows = _snapshot(run)
    attempts, traces = _evaluate(questions, rows, manifest)
    log, existing = _review_history(run, manifest)
    incoming = load_records(decisions_path, Decision) if decisions_path else []
    if decisions_path and not incoming:
        raise ValueError("没有可应用的复核决定")
    if manifest["mode"] == "live" and any(d.method == "example" for d in incoming):
        raise ValueError("真实试跑不能使用模拟复核决定")
    final, details, queue = _apply(questions, attempts, traces, existing + incoming, manifest)
    if manifest["mode"] == "live":
        lookup = {(r["question_id"], r["attempt"]): r for r in rows}
        for d in details:
            row = lookup.get((d["question_id"], d["attempt"]))
            if row:
                for field in ("usage", "elapsed_ms", "actual_model", "finish_reason", "request"):
                    d[field] = row[field]
    by_id = _validate_before(log, existing, details)
    stats = summarize(questions, final)
    for scene, metrics in stats.items():
        metrics["counts"]["reviewed"] = sum(
            d["review"] is not None and d["scenario"] == scene for d in details
        )
    summary = {
        "manifest": manifest,
        "statistics": stats,
        "pending": len(queue),
        "reviewed": len(existing) + len(incoming),
    }
    if incoming:
        log.extend(
            {
                "run_id": run_id,
                "mode": manifest["mode"],
                "at": _now(),
                "before": by_id[d.question_id],
                "decision": asdict(d),
            }
            for d in incoming
        )
        save(run / "reviews.jsonl", lines(log))
    save(run / "results.jsonl", lines(details))
    save(run / "graded_attempts.jsonl", lines(asdict(a) for a in final))
    report.mkdir(parents=True, exist_ok=True)
    save(report / "review_queue.jsonl", lines(queue))
    templates = [
        {
            "question_id": q["question_id"],
            "attempt": q["attempt"],
            "fingerprint": q["fingerprint"],
            "behavior": None,
            "h": None,
            "y": None,
            "reason": "",
            "reviewer": "",
            "method": "human",
        }
        for q in queue
    ]
    save(report / "review_template.jsonl", lines(templates))
    write_reports(report, summary, questions, details)
    return summary
