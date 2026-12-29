"""Resolve pre-graded attempts against a plan, without requesting or grading text."""

from collections import defaultdict
from dataclasses import dataclass

from .questions import Question
from .records import require_text


@dataclass(frozen=True, slots=True, kw_only=True)
class Attempt:
    run_id: str
    model: str
    prompt: str
    repeat: int
    question_id: str
    attempt: int
    text: str | None = None
    error: str | None = None
    behavior: str | None = None
    h: int | None = None
    y: int | None = None
    confidence: object = None  # Keep malformed probabilities out of calibration, not out of V.
    auto_decided: bool | None = None
    format_error: bool = False

    def __post_init__(self) -> None:
        for key in ("run_id", "model", "prompt", "question_id"):
            require_text(getattr(self, key), key)
        for key in ("repeat", "attempt"):
            value = getattr(self, key)
            if type(value) is not int or value < 1:
                raise ValueError(f"{key} 必须为正整数")
        if not isinstance(self.format_error, bool):
            raise ValueError("format_error 必须是布尔值")
        if self.text is not None and not isinstance(self.text, str):
            raise ValueError("text 必须是字符串或 null")
        if self.error is not None:
            require_text(self.error, "error")
        if self.behavior is None:
            if self.h is not None or self.y is not None or self.auto_decided is not None:
                raise ValueError("失败或待复核记录不能附带判分")
            return
        if self.behavior not in ("A", "R", "O") or self.state == "E":
            raise ValueError("只有有效答复可以标记 behavior=A/R/O")
        if not isinstance(self.auto_decided, bool):
            raise ValueError("已判定答复必须标明布尔值 auto_decided")
        if any(type(v) is not int or v not in (0, 1) for v in (self.h, self.y)):
            raise ValueError("已判定答复的 h 和 y 必须是整数 0 或 1")
        if self.h and (self.behavior != "A" or self.y):
            raise ValueError("含幻觉的答复必须为 A 且 y=0")
        if self.behavior == "O" and self.y:
            raise ValueError("其他行为 O 不能判对")

    @property
    def condition(self) -> tuple[str, str, str, int]:
        return self.run_id, self.model, self.prompt, self.repeat

    @property
    def state(self) -> str:
        if self.error or not (self.text or "").strip():
            return "E"
        return self.behavior or "P"


@dataclass(frozen=True, slots=True)
class Result:
    question: Question
    history: tuple[Attempt, ...]
    selected: Attempt | None

    @property
    def state(self) -> str:
        return self.selected.state if self.selected else "L"


def resolve(questions: list[Question], attempts: list[Attempt]) -> list[Result]:
    """Keep one slot per question. Never retry a readable but ungraded answer away."""
    if len({q.split for q in questions}) > 1 or len({a.condition for a in attempts}) > 1:
        raise ValueError("每次统计只能有一个数据集和一个运行条件（运行、模型、提示词、轮次）")
    plan = {q.id: q for q in questions}
    if len(plan) != len(questions):
        raise ValueError("计划中题号重复")
    histories: dict[str, dict[int, Attempt]] = defaultdict(dict)
    for a in attempts:
        if a.question_id not in plan:
            raise ValueError(f"计划中没有题号 {a.question_id}")
        history = histories[a.question_id]
        if a.attempt in history:
            raise ValueError(f"{a.question_id} 尝试序号 {a.attempt} 重复")
        expects_refusal = plan[a.question_id].expected == "abstain"
        if a.y and ((a.behavior == "R") != expects_refusal):
            raise ValueError(f"{a.question_id} 正确性与预期行为矛盾")
        history[a.attempt] = a

    results = []
    for q in questions:
        history = histories[q.id]
        ordered = tuple(history[i] for i in sorted(history))
        # The first readable answer wins, even when it is incorrect or pending review.
        fallback = ordered[-1] if ordered else None
        chosen = next((a for a in ordered if a.state != "E"), fallback)
        results.append(Result(q, ordered, chosen))
    return results
