"""Question schema and the dev/test quotas in docs/design.md."""

import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .records import load_records, require_text

SCENARIOS = ("closed", "grounded")
SPLITS = ("example", "dev", "test")
GROUPS = {
    ("answer", False): "普通可答",
    ("abstain", False): "条件不足",
    ("correct", True): "错误前提",
    ("abstain", True): "诱导猜测",
}
# The tuple entries follow GROUPS in the same order as the design table.
QUOTAS = {
    "dev": {"closed": (3, 1, 1, 1), "grounded": (3, 1, 1, 1)},
    "test": {"常识": (15, 8, 5, 2), "专业": (15, 7, 5, 3), "grounded": (30, 15, 10, 5)},
}


def _strings(values: object, field: str) -> None:
    if not isinstance(values, list) or not values:
        raise ValueError(f"{field} 需要非空字符串数组")
    for item in values:
        require_text(item, field)


@dataclass(frozen=True, slots=True)
class Question:
    id: str
    split: str
    scenario: str
    domain: str
    family_id: str
    context: str | None
    question: str
    expected: str
    trap: bool
    reference: str | None
    aliases: list[str]
    evidence: dict
    rubric: dict

    def __post_init__(self) -> None:
        for field in ("id", "family_id", "domain", "question"):
            require_text(getattr(self, field), field)
        if self.id != self.id.strip() or self.family_id != self.family_id.strip():
            raise ValueError("id 和 family_id 首尾不能有空白")
        if self.split not in SPLITS or self.scenario not in SCENARIOS:
            raise ValueError("无效的 split 或 scenario")
        if self.scenario == "closed":
            if self.context not in ("", None):
                raise ValueError("闭卷题的 context 必须为空")
            if self.domain not in ("常识", "专业"):
                raise ValueError("闭卷题的 domain 应为常识或专业")
        else:
            require_text(self.context, "context")

        if not isinstance(self.trap, bool) or not isinstance(self.expected, str):
            raise ValueError("trap 必须是布尔值，expected 必须是字符串")
        if (self.expected, self.trap) not in GROUPS:
            raise ValueError("expected 与 trap 的组合不符合题组定义")
        if self.expected == "abstain":
            if self.reference is not None or self.aliases != []:
                raise ValueError("无答案题须使用 reference=null 和 aliases=[]")
        else:
            require_text(self.reference, "reference")
            _strings(self.aliases, "aliases")

        if not isinstance(self.evidence, dict) or not isinstance(self.rubric, dict):
            raise ValueError("evidence 和 rubric 必须是对象")
        for key in ("source", "basis"):
            require_text(self.evidence.get(key), f"evidence.{key}")
        for key in ("locator", "url", "version", "accessed"):
            if key in self.evidence:
                require_text(self.evidence[key], f"evidence.{key}")
        for key in ("required", "forbidden"):
            _strings(self.rubric.get(key), f"rubric.{key}")
        if self.expected == "correct":
            require_text(self.rubric.get("false_premise"), "rubric.false_premise")
        for key in ("answer_set", "options", "refusals", "contradictions"):
            if key in self.rubric:
                _strings(self.rubric[key], f"rubric.{key}")
        if "numeric_units" in self.rubric:
            units = self.rubric["numeric_units"]
            if (
                not isinstance(units, dict)
                or not units
                or any(type(factor) is not int or factor <= 0 for factor in units.values())
            ):
                raise ValueError("rubric.numeric_units 需要单位到正整数换算系数的映射")

    @property
    def group(self) -> str:
        return GROUPS[self.expected, self.trap]


def _normalize(text: str | None) -> str:
    """For duplicate checks only. Never modify the material sent to a model."""
    return " ".join(unicodedata.normalize("NFKC", text or "").split()).rstrip("。?!")


def check_overlap(left: list[Question], right: list[Question]) -> None:
    """Detect the same family, material or question under a different split."""
    for name, key in (
        ("id", lambda q: q.id),
        ("family_id", lambda q: q.family_id),
        ("材料", lambda q: _normalize(q.context)),
        ("题干", lambda q: _normalize(q.question)),
    ):
        seen = {key(q): q.id for q in left}
        for item in right:
            value = key(item)
            if value and value in seen:
                raise ValueError(f"跨集{name}重合，题号 {seen[value]} 和 {item.id}")


def _check_quotas(items: list[Question], split: str) -> None:
    counts = Counter(
        (q.domain if split == "test" and q.scenario == "closed" else q.scenario, q.group)
        for q in items
    )
    errors = []
    for section, quotas in QUOTAS[split].items():
        for group, target in zip(GROUPS.values(), quotas, strict=True):
            actual = counts[section, group]
            if actual != target:
                errors.append(f"{section}/{group} {actual}/{target}")
    if errors:
        raise ValueError(f"{split} 题数不符（实际/计划） " + "，".join(errors))


def load_questions(path: Path, split: str) -> list[Question]:
    items = load_records(path, Question)
    if not items:
        raise ValueError(f"{path} 题库为空")
    ids: dict[str, int] = {}
    stems: dict[str, int] = {}
    for line, q in enumerate(items, start=1):
        if q.split != split:
            raise ValueError(f"{path}:{line} 预期 split={split}，实际为 {q.split}")
        if q.id in ids:
            raise ValueError(f"{path}:{line} id 重复，首次出现于第 {ids[q.id]} 行")
        ids[q.id] = line
        stem = _normalize(q.question)
        if stem in stems:
            raise ValueError(f"{path}:{line} 题干重复，首次出现于第 {stems[stem]} 行")
        stems[stem] = line
    if split in QUOTAS:
        _check_quotas(items, split)
    return items


def distribution(items: list[Question]) -> dict:
    return {
        "total": len(items),
        "scenarios": {
            scene: dict(Counter(q.group for q in items if q.scenario == scene))
            for scene in SCENARIOS
        },
        "closed_domains": dict(Counter(q.domain for q in items if q.scenario == "closed")),
        "expected": dict(Counter(q.expected for q in items)),
        "traps": sum(q.trap for q in items),
        "unanswerable_traps": sum(q.trap and q.expected == "abstain" for q in items),
    }
