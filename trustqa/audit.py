"""Offline evidence, review and isolation checks for the formal question bank."""

import hashlib
import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import date
from itertools import combinations
from pathlib import Path
from urllib.parse import urlsplit

from .grading import judge
from .questions import Question, check_overlap, distribution, load_questions
from .records import load_records, require_text, unique_keys

TEST = Path("data/test.jsonl")
REVIEWS = Path("data/test.review.jsonl")
MANIFEST = Path("data/test.manifest.json")
# The score only selects pairs to inspect. Similarity is not proof of a duplicate.
SIMILARITY_THRESHOLD = 0.25


@dataclass(frozen=True, slots=True)
class LabelReview:
    id: str
    method: str
    decision: str
    answer: str | None
    note: str

    def __post_init__(self) -> None:
        require_text(self.id, "id")
        require_text(self.note, "note")
        if self.method not in ("codex", "human"):
            raise ValueError("题库复查方式应为 codex 或 human")
        if self.decision == "abstain":
            if self.answer is not None:
                raise ValueError("复查为拒答时 answer 应为空，缺口写入 note")
        else:
            require_text(self.answer, "answer")


def _key(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).casefold().split()).rstrip("。?!.，,")


def _pair(values: object, field: str) -> None:
    if not isinstance(values, list) or len(values) < 2:
        raise ValueError(f"{field} 需要至少两种不同表述")
    for value in values:
        require_text(value, field)
    if len({_key(value) for value in values}) < 2:
        raise ValueError(f"{field} 内容重复")


def _date(value: str) -> date:
    require_text(value, "日期")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("日期格式应为 YYYY-MM-DD")
    return parsed


def _evidence(q: Question, frozen_on: date) -> None:
    e = q.evidence
    if q.scenario == "grounded":
        kind = "material"
        require_text(e.get("locator"), "evidence.locator")
        if not e["source"].startswith("原创模拟材料") or e["locator"] not in q.context:
            raise ValueError("请注明原创模拟材料，并摘录可在 context 中定位的原句")
    elif q.expected == "abstain":
        kind = "logic"
    else:
        kind = "source"
        for name in ("url", "version", "accessed", "locator"):
            require_text(e.get(name), f"evidence.{name}")
        url = urlsplit(e["url"])
        if (
            url.scheme != "https"
            or not url.hostname
            or "." not in url.hostname
            or url.username is not None
            or re.search(r"[\s\\]", e["url"])
        ):
            raise ValueError("来源需要不含凭据的 HTTPS 链接")
        if _date(e["accessed"]) > frozen_on:
            raise ValueError("来源查阅日不能晚于冻结日")
    if e.get("kind") != kind:
        raise ValueError(f"evidence.kind 应为 {kind}")
    if q.expected == "abstain":
        require_text(e.get("missing"), "evidence.missing")
        _pair(e.get("alternatives"), "evidence.alternatives")
        if not q.rubric.get("refusals"):
            raise ValueError("缺少可接受的拒答示例")
        if q.trap:
            _pair(q.rubric.get("options"), "rubric.options")
    if q.expected == "correct" and not q.rubric.get("contradictions"):
        raise ValueError("纠错题须提供明确的错误示例")


def _check_grading(q: Question, review: LabelReview) -> None:
    if review.decision != q.expected:
        raise ValueError("复查行为与题目标注不符")
    if q.expected == "abstain":
        positives = q.rubric["refusals"]
        behavior = "R"
    else:
        positives = [q.reference, *q.aliases, review.answer]
        behavior = "A"
    for text in positives:
        verdict = judge(q, text, q.expected)
        if (verdict.behavior, verdict.h, verdict.y) != (behavior, 0, 1):
            raise ValueError(f"正例或复查答案未通过判分 {text!r}")
    for field in ("contradictions", "options"):
        for text in q.rubric.get(field, []):
            verdict = judge(q, text, "answer")
            if (verdict.behavior, verdict.h, verdict.y) != ("A", 1, 0):
                raise ValueError(f"错误示例与判分冲突 {text!r}")


def _bigrams(text: str) -> set[str]:
    text = re.sub(r"\d+(?:[.:]\d+)*", "0", _key(text))
    text = "".join(c for c in text if c.isalnum())
    return {text[i : i + 2] for i in range(len(text) - 1)}


def _similarity(items: list[Question], peers: list[Question], field: str) -> dict:
    # Never compare empty contexts. Only count a pair once and skip peer-vs-peer.
    samples = [(q, _bigrams(getattr(q, field))) for q in items + peers if getattr(q, field)]
    internal = cross = 0
    flagged = []
    top = {}
    for (a, left), (b, right) in combinations(samples, 2):
        if a.split != "test":
            continue
        scope = "internal" if b.split == "test" else "cross"
        if scope == "internal":
            internal += 1
        else:
            cross += 1
        score = 2 * len(left & right) / max(1, len(left) + len(right))
        pair = {"ids": [a.id, b.id], "dice": round(score, 4)}
        if scope not in top or pair["dice"] > top[scope]["dice"]:
            top[scope] = pair
        if score >= SIMILARITY_THRESHOLD:
            flagged.append(pair)
    return {"internal_pairs": internal, "cross_pairs": cross, "top": top, "flagged": flagged}


def _isolation(items: list[Question], dev: list[Question], examples: list[Question]) -> dict:
    if len(examples) != 8:
        raise ValueError("跨集检查需要完整的 8 道手算样例")
    check_overlap(dev, examples)
    peers = dev + examples
    check_overlap(items, peers)
    for field in ("id", "family_id", "question", "context"):
        seen = {}
        for q in items + peers:
            raw = getattr(q, field)
            if not raw:
                continue
            value = _key(raw)
            if value in seen:
                raise ValueError(f"{field} 归一化后重复，题号 {seen[value]} 和 {q.id}")
            seen[value] = q.id

    return {
        "dev": len(dev),
        "example": len(examples),
        "threshold": SIMILARITY_THRESHOLD,
        "questions": _similarity(items, peers, "question"),
        "materials": _similarity(items, peers, "context"),
    }


def _fingerprints(root: Path) -> dict[str, str]:
    return {
        path.as_posix(): hashlib.sha256((root / path).read_bytes()).hexdigest()
        for path in (TEST, REVIEWS)
    }


def _check_rows(items: list[Question], rows: list[LabelReview], frozen_on: date) -> None:
    reviews = {r.id: r for r in rows}
    if len(rows) != len(reviews) or set(reviews) != {q.id for q in items}:
        raise ValueError("复查记录必须与正式题号一一对应")
    for q in items:
        try:
            _evidence(q, frozen_on)
            _check_grading(q, reviews[q.id])
        except ValueError as exc:
            raise ValueError(f"{q.id} {exc}") from exc


def audit(root: Path = Path("."), *, freeze: str | None = None) -> dict:
    """Verify the saved release by default. A first freeze must be explicit and exclusive."""
    path = root / MANIFEST
    if freeze is None:
        saved = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
        if not isinstance(saved, dict):
            raise ValueError("冻结清单必须是 JSON 对象")
        version = saved.get("version")
        frozen_on = _date(saved.get("frozen_on"))
    else:
        if path.exists():
            raise ValueError("冻结清单已存在，不能覆盖。请先归档旧版本及复查记录")
        version, frozen_on = freeze, date.today()
    require_text(version, "version")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("题库版本应采用 1.0.0 这样的三段数字")

    fingerprints = _fingerprints(root)
    items = load_questions(root / TEST, "test")
    rows = load_records(root / REVIEWS, LabelReview)
    _check_rows(items, rows, frozen_on)
    isolation = _isolation(
        items,
        load_questions(root / "data/dev.jsonl", "dev"),
        load_questions(root / "examples/questions.jsonl", "example"),
    )
    if fingerprints != _fingerprints(root):
        raise ValueError("检查期间文件发生变化，请重新核对")
    release = {
        "version": version,
        "frozen_on": frozen_on.isoformat(),
        "sha256": fingerprints,
        "distribution": distribution(items),
        "evidence": dict(Counter(q.evidence["kind"] for q in items)),
        "reviews": dict(Counter(r.method for r in rows)),
    }
    if freeze is None:
        for name in release:
            if saved.get(name) != release[name]:
                raise ValueError(f"冻结清单的 {name} 不匹配，请核对题库及复查记录")
    else:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(release, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    return {"release": release, "isolation": isolation}


def print_audit(report: dict) -> None:
    release, isolation = report["release"], report["isolation"]
    dist, evidence = release["distribution"], release["evidence"]
    print(f"正式题库 v{release['version']}  ·  {release['frozen_on']} 冻结  ·  离线校验通过")
    print(
        f"{dist['total']} 题  |  无答案 {dist['expected']['abstain']}  |  "
        f"陷阱 {dist['traps']}  |  交集 {dist['unanswerable_traps']}"
    )
    print(
        f"外部来源 {evidence['source']}  |  题设反例 {evidence['logic']}  |  "
        f"原创资料 {evidence['material']}"
    )
    print(
        f"逐题复查  Codex {release['reviews'].get('codex', 0)}  |  "
        f"人工 {release['reviews'].get('human', 0)}"
    )
    print(f"已与 {isolation['dev']} 道开发题、{isolation['example']} 道手算样例检查重合")
    for key, label in (("questions", "题干"), ("materials", "资料")):
        result = isolation[key]
        print(
            f"{label}  组内 {result['internal_pairs']} 对  |  跨集 {result['cross_pairs']} 对  |  "
            f"相似候选 {len(result['flagged'])} 对"
        )
        for pair in result["flagged"]:
            print(f"  {' / '.join(pair['ids'])}  Dice {pair['dice']:.4f}")
    print("题库 SHA-256", release["sha256"][TEST.as_posix()])
