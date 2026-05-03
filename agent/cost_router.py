"""Cost-aware task routing helpers.

The goal is to keep the expensive LM focused on work that needs deep
reasoning, while letting the SM attempt localized, low-risk edits.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Literal

from langchain_core.messages import AIMessage

from .codebase_index import load_index
from .small_model import call_sm

Route = Literal["sm_first", "lm"]

_SIMPLE_SIGNALS = {
    "bug", "fix", "broken", "incorrect", "rounding", "typo", "rename",
    "small", "simple", "localized", "one function", "single function",
}

_COMPLEX_SIGNALS = {
    "refactor", "architecture", "design", "rate limiting", "auth",
    "authentication", "authorization", "security", "concurrent",
    "async", "database", "migration", "schema", "multi-file",
    "multiple files", "new feature", "feature", "framework",
}


def should_try_sm_first(task_description: str, index: dict[str, Any]) -> tuple[Route, str]:
    """Classify whether a task is cheap/safe enough for an SM first attempt."""
    if os.environ.get("ENABLE_SM_FIRST", "1").lower() in {"0", "false", "no"}:
        return "lm", "SM-first routing disabled by ENABLE_SM_FIRST"

    task = task_description.lower()
    file_count = len(index.get("file_symbols", {}))
    symbol_count = len(index.get("symbol_index", {}))

    if any(signal in task for signal in _COMPLEX_SIGNALS):
        return "lm", "task contains broad or high-risk signals"
    if file_count > int(os.environ.get("SM_FIRST_MAX_FILES", "8")):
        return "lm", f"repo has {file_count} Python files"
    if symbol_count > int(os.environ.get("SM_FIRST_MAX_SYMBOLS", "40")):
        return "lm", f"repo has {symbol_count} indexed symbols"
    if any(signal in task for signal in _SIMPLE_SIGNALS):
        return "sm_first", "localized/simple task signal detected"

    return "lm", "no clear low-risk SM signal"


def _task_terms(task_description: str) -> set[str]:
    return {
        t.lower()
        for t in re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", task_description)
        if t.lower() not in {"the", "and", "for", "with", "that", "this", "must", "should"}
    }


def _candidate_files(task_description: str, index: dict[str, Any], max_files: int = 2) -> list[str]:
    terms = _task_terms(task_description)
    scores: dict[str, int] = {}

    for symbol, meta in index.get("symbol_index", {}).items():
        file_path = meta.get("file")
        if not file_path:
            continue
        haystack = " ".join([
            symbol,
            meta.get("summary", ""),
            " ".join(meta.get("methods", [])),
            meta.get("parameters", ""),
        ]).lower()
        score = sum(1 for term in terms if term in haystack)
        if score:
            scores[file_path] = scores.get(file_path, 0) + score

    for file_path, summary in index.get("file_summary", {}).items():
        haystack = f"{file_path} {summary}".lower()
        score = sum(1 for term in terms if term in haystack)
        if score:
            scores[file_path] = scores.get(file_path, 0) + score

    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    if ranked:
        return [file_path for file_path, _ in ranked[:max_files]]
    return list(index.get("file_symbols", {}).keys())[:max_files]


def sm_patch_attempt(task_description: str, repo_path: str, codebase_map: str) -> tuple[AIMessage, dict[str, int]]:
    """Ask the SM to produce a patch for a localized task, or explicitly defer."""
    index = load_index(repo_path)
    selected = _candidate_files(
        task_description,
        index,
        max_files=int(os.environ.get("SM_FIRST_MAX_CONTEXT_FILES", "2")),
    )

    file_blocks = []
    max_chars = int(os.environ.get("SM_FIRST_FILE_CHAR_LIMIT", "5000"))
    for rel in selected:
        full_path = Path(repo_path) / rel
        try:
            source = full_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        file_blocks.append(f"File: {rel}\n```python\n{source[:max_chars]}\n```")

    prompt = (
        "You are the small-model worker in a cost-optimized coding agent. "
        "Attempt this task only if it is a localized, low-risk Python edit. "
        "If the task needs broad design, multiple coordinated files, or uncertain behavior, "
        "return exactly <defer>reason</defer>.\n\n"
        "If you can solve it, return exactly one unified diff wrapped in <patch> tags. "
        "Use repo-relative paths with a/ and b/ prefixes. Do not include commentary.\n\n"
        f"Task:\n{task_description}\n\n"
        f"Codebase map:\n{codebase_map}\n\n"
        "Relevant file context:\n"
        + "\n\n".join(file_blocks)
    )

    response, usage = call_sm(prompt)
    usage_totals = {
        "input": usage.get("input_tokens", 0),
        "output": usage.get("output_tokens", 0),
    }
    return AIMessage(content=response), usage_totals
