"""Restore a published development or formal run from offline evidence."""

import json
from pathlib import Path

from .pipeline import _paths
from .plan import CONDITIONS
from .providers import TOKEN
from .records import unique_keys
from .storage import digest, save

INPUT_FILES = ("pilot.json", "checkpoint.json", "questions.jsonl", "P0.txt", "P1.txt")
REVIEW_FILES = {code: f"{code}.reviews.jsonl" for code in CONDITIONS}


def archive_path(run_id: str) -> Path:
    _paths(run_id)
    return Path("evidence") / run_id


def read_archive(run_id: str) -> dict[str, str]:
    folder = archive_path(run_id)
    meta = json.loads((folder / "manifest.json").read_text("utf-8"), object_pairs_hook=unique_keys)
    split = "test" if run_id.startswith("test5-") else "dev"
    if (
        not isinstance(meta, dict)
        or meta.get("run_id") != run_id
        or meta.get("split") != split
        or meta.get("mode") != "live"
        or meta.get("planned") != (480 if split == "test" else 48)
    ):
        raise ValueError("证据批次不符")
    content = {}
    for name in (*INPUT_FILES, *REVIEW_FILES.values()):
        path = folder / name
        if path.is_symlink():
            raise ValueError("不能使用链接指向的试跑证据")
        text = path.read_text("utf-8")
        if TOKEN.search(text):
            raise ValueError("试跑证据包含疑似凭据")
        content[name] = text
    if {k: digest(v) for k, v in content.items()} != meta.get("sha256"):
        raise ValueError("归档文件校验失败")
    plan = json.loads(content["pilot.json"], object_pairs_hook=unique_keys)
    if not isinstance(plan, dict) or any(
        plan.get(k) != meta.get(k) for k in ("run_id", "mode", "split", "source", "planned")
    ):
        raise ValueError("归档清单与实验计划不匹配")
    return content


def restore(run_id: str) -> None:
    """Restore to empty directories only. Never overlay an existing review log."""
    root, report = _paths(run_id)
    children = {code: _paths(f"{run_id}-{code}") for code in CONDITIONS}
    if (
        root.exists()
        or report.exists()
        or any(p.exists() for pair in children.values() for p in pair)
    ):
        raise ValueError("已存在同名的工作记录或报告，不能覆盖，请在新目录离线复算")
    content = read_archive(run_id)
    root.mkdir(parents=True)
    for name in INPUT_FILES:
        save(root / name, content[name])
    for code, (child, _) in children.items():
        child.mkdir()
        save(child / "reviews.jsonl", content[REVIEW_FILES[code]])
