"""Baseline agent — LM-only, reads files directly into context with live logging."""

import json
import os
import re
import time
from pathlib import Path

from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, ToolMessage, AIMessage
from langchain_core.tools import tool

from agent.executor import run_tests
from agent.patcher import apply_patch
from agent import logger

BASELINE_SYSTEM = """You are a coding agent that solves software engineering tasks.
You have access to these tools: read_file, list_directory, run_tests_tool.
You can read files directly and reason about the full source code.

When you have a patch ready, output it as a unified diff in <patch> tags:
<patch>
--- a/path/to/file.py
+++ b/path/to/file.py
@@ ... @@
...
</patch>

When done and all tests pass, output: <done>Summary of changes.</done>
If unrecoverable: <failed>Reason.</failed>
"""


def _make_baseline_tools(repo_path: str):
    @tool
    def read_file(file_path: str) -> str:
        """Read the full contents of a file in the repo."""
        full = os.path.join(repo_path, file_path)
        try:
            return Path(full).read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            return f"ERROR: {e}"

    @tool
    def list_directory(directory: str = ".") -> str:
        """List files in a directory within the repo."""
        full = os.path.join(repo_path, directory)
        try:
            entries = []
            for root, dirs, files in os.walk(full):
                dirs[:] = [d for d in dirs if d not in ("__pycache__", ".venv")]
                for f in files:
                    rel = os.path.relpath(os.path.join(root, f), full)
                    entries.append(rel)
            return "\n".join(entries)
        except OSError as e:
            return f"ERROR: {e}"

    @tool
    def run_tests_tool() -> str:
        """Run pytest on the repo's tests/ directory and return raw output."""
        return run_tests(repo_path)

    return [read_file, list_directory, run_tests_tool]


def run_baseline(task_description: str, repo_path: str) -> dict:
    """Run the baseline LM-only agent. Returns a final state dict."""
    repo_path = os.path.abspath(repo_path)
    model = os.environ.get("LM_MODEL", "anthropic/claude-3.5-sonnet-20241022")
    tools = _make_baseline_tools(repo_path)

    lm = ChatOpenAI(
        model=model,
        base_url="https://openrouter.ai/api/v1",
        api_key=os.environ.get("OPENROUTER_API_KEY", ""),
        temperature=0.2,
        max_tokens=2048,
    ).bind_tools(tools)

    tool_map = {t.name: t for t in tools}

    system_content = (
        BASELINE_SYSTEM
        + f"\n\n## Task\n{task_description}"
        + f"\n\n## Repo Path\n{repo_path}"
    )
    messages = [SystemMessage(content=system_content)]

    lm_input_tokens = 0
    lm_output_tokens = 0
    patch_history = []
    test_results = []
    iteration = 0
    status = "running"
    final_summary = None
    max_iter = int(os.environ.get("MAX_ITERATIONS", "15"))

    while status == "running" and iteration < max_iter:
        iteration += 1
        logger.lm_thinking(iteration, max_iter)

        try:
            response = lm.invoke(messages)
            usage = getattr(response, "usage_metadata", None) or {}
        except Exception as e:
            err = f"LM invocation error: {e}"
            # Return a failed final state
            return {
                "messages": messages + [AIMessage(content=err)],
                "status": "failed",
                "final_summary": err,
                "lm_token_usage": {"input": 0, "output": 0},
                "iteration_count": 0,
            }
        lm_input_tokens += usage.get("input_tokens", 0)
        lm_output_tokens += usage.get("output_tokens", 0)
        messages.append(response)

        content = response.content if isinstance(response.content, str) else ""
        tool_calls = getattr(response, "tool_calls", None) or []

        if "<done>" in content:
            m = re.search(r"<done>(.*?)</done>", content, re.DOTALL)
            final_summary = m.group(1).strip() if m else content
            logger.lm_done(final_summary)
            status = "success"

        elif "<failed>" in content:
            m = re.search(r"<failed>(.*?)</failed>", content, re.DOTALL)
            final_summary = m.group(1).strip() if m else content
            logger.lm_failed(final_summary)
            status = "failed"

        elif "<patch>" in content:
            m = re.search(r"<patch>(.*?)</patch>", content, re.DOTALL)
            if m:
                patch_str = m.group(1).strip()
                logger.lm_patch()

                file_hints = re.findall(r"^\+\+\+\s+[ab]/(.+)$", patch_str, re.MULTILINE)
                logger.patch_applying(file_hints or ["unknown"])

                result = apply_patch(repo_path, patch_str)
                logger.patch_result(result["success"], result["files_modified"], result.get("error") or "")

                if result["success"]:
                    patch_history.append(patch_str)

                logger.test_running()
                raw_out = run_tests(repo_path)

                # Parse pass/fail counts from raw output
                passed = len(re.findall(r" PASSED", raw_out))
                failed = len(re.findall(r" FAILED| ERROR", raw_out))
                total = passed + failed
                t_status = "pass" if failed == 0 and total > 0 else "fail"
                logger.test_result(t_status, passed, failed, total)
                test_results.append({"status": t_status, "passed": passed, "failed": failed, "total": total})

                messages.append(ToolMessage(
                    content=(
                        f"Patch result: {json.dumps(result)}\n\n"
                        f"Test output (summary): {passed}/{total} passed, {failed} failed\n\n"
                        f"Raw output (truncated):\n{raw_out[:1500]}"
                    ),
                    tool_call_id="patch_and_test",
                ))

        elif tool_calls:
            for tc in tool_calls:
                name = tc.get("name", "")
                args = tc.get("args", {})
                tid = tc.get("id", "tc0")

                key_arg = args.get("file_path") or args.get("directory") or ""
                logger.lm_tool_call(name, str(key_arg)[:80])

                fn = tool_map.get(name)
                if fn:
                    result_str = fn.invoke(args)
                else:
                    result_str = f"Unknown tool: {name}"

                # Log result snippet
                has_err = result_str.startswith("ERROR")
                logger.tool_result(name, result_str[:80], success=not has_err)

                messages.append(ToolMessage(content=result_str, tool_call_id=tid))

    if iteration >= max_iter and status == "running":
        status = "max_iter"
        logger.lm_max_iter()

    lm_in_price = float(os.environ.get("LM_INPUT_PRICE_PER_M", "3.00"))
    lm_out_price = float(os.environ.get("LM_OUTPUT_PRICE_PER_M", "15.00"))
    cost = (lm_input_tokens * lm_in_price + lm_output_tokens * lm_out_price) / 1_000_000

    logger.task_summary(
        mode="baseline",
        status=status,
        iterations=iteration,
        lm_in=lm_input_tokens, lm_out=lm_output_tokens,
        sm_in=0, sm_out=0,
        cost=cost,
        elapsed=0,
    )

    return {
        "status": status,
        "final_summary": final_summary,
        "iteration_count": iteration,
        "patch_history": patch_history,
        "test_results": test_results,
        "lm_token_usage": {"input": lm_input_tokens, "output": lm_output_tokens},
        "sm_token_usage": {"input": 0, "output": 0},
        "mode": "baseline",
    }
