"""LangGraph StateGraph definition — full agent loop with live logging."""

import json
import os
import re
from typing import Any, Literal

from langchain_core.messages import ToolMessage
from langgraph.graph import StateGraph, END

from .state import AgentState
from .codebase_index import build_index, generate_thumbnail
from .large_model import lm_reason as _lm_reason_core, extract_patch_from_messages
from .cost_router import should_try_sm_first, sm_patch_attempt as _sm_patch_attempt
from .executor import run_tests
from .patcher import apply_patch
from . import logger
from .tools import (
    query_codebase,
    get_patch_context,
    parse_execution_output,
    find_related_tests,
    get_sm_usage,
    reset_sm_usage,
)

_TOOL_MAP = {
    "query_codebase": query_codebase,
    "get_patch_context": get_patch_context,
    "parse_execution_output": parse_execution_output,
    "find_related_tests": find_related_tests,
}


# ---------------------------------------------------------------------------
# Node: index_codebase
# ---------------------------------------------------------------------------

def index_codebase(state: AgentState) -> dict[str, Any]:
    repo_path = state["repo_path"]

    # Count .py files for log message
    from pathlib import Path
    py_files = [
        p for p in Path(repo_path).rglob("*.py")
        if ".venv" not in str(p) and "__pycache__" not in str(p)
    ]
    logger.indexing(len(py_files))

    index = build_index(repo_path)
    thumbnail = generate_thumbnail(index)

    logger.index_done(
        symbol_count=len(index.get("symbol_index", {})),
        file_count=len(index.get("file_summary", {})),
    )

    return {
        "codebase_map": thumbnail,
        "messages": [],
        "patch_history": [],
        "test_results": [],
        "iteration_count": 0,
        "status": "running",
        "final_summary": None,
        "lm_token_usage": {"input": 0, "output": 0},
        "sm_token_usage": index.get("sm_token_usage", {"input": 0, "output": 0}),
        "pending_tool_call": None,
        "last_tool_result": None,
        "initial_route": "lm",
        "route_reason": "",
        "sm_attempted": False,
        "last_patch_author": "",
        "last_patch_success": False,
    }


# ---------------------------------------------------------------------------
# Node: route_by_cost
# ---------------------------------------------------------------------------

def route_by_cost(state: AgentState) -> dict[str, Any]:
    repo_path = state["repo_path"]
    try:
        from .codebase_index import load_index
        index = load_index(repo_path)
    except Exception as e:
        logger.route_decision("lm", f"router could not load index: {e}")
        return {"initial_route": "lm", "route_reason": str(e)}

    route, reason = should_try_sm_first(state["task_description"], index)
    logger.route_decision(route, reason)
    return {"initial_route": route, "route_reason": reason}


# ---------------------------------------------------------------------------
# Node: sm_patch_attempt
# ---------------------------------------------------------------------------

def sm_patch_attempt(state: AgentState) -> dict[str, Any]:
    logger.sm_thinking()
    messages = list(state.get("messages", []))

    try:
        response, sm_usage = _sm_patch_attempt(
            task_description=state["task_description"],
            repo_path=state["repo_path"],
            codebase_map=state.get("codebase_map", ""),
        )
    except Exception as e:
        logger.sm_deferred(str(e))
        return {
            "messages": messages,
            "sm_attempted": True,
            "initial_route": "lm",
            "route_reason": f"SM attempt failed: {e}",
        }

    prev_sm = state.get("sm_token_usage", {"input": 0, "output": 0})
    updated_sm = {
        "input": prev_sm["input"] + sm_usage["input"],
        "output": prev_sm["output"] + sm_usage["output"],
    }

    content = response.content if isinstance(response.content, str) else ""
    if "<defer>" in content or "<patch>" not in content:
        reason_match = re.search(r"<defer>(.*?)</defer>", content, re.DOTALL)
        reason = reason_match.group(1).strip() if reason_match else "no patch produced"
        logger.sm_deferred(reason)
        return {
            "messages": messages,
            "sm_token_usage": updated_sm,
            "sm_attempted": True,
            "initial_route": "lm",
            "route_reason": f"SM deferred: {reason}",
        }

    logger.lm_patch()
    return {
        "messages": messages + [response],
        "sm_token_usage": updated_sm,
        "sm_attempted": True,
        "last_patch_author": "sm",
    }


# ---------------------------------------------------------------------------
# Node: lm_reason  (wraps core logic, adds logging)
# ---------------------------------------------------------------------------

def lm_reason(state: AgentState) -> dict[str, Any]:
    iteration = state.get("iteration_count", 0) + 1
    max_iter = int(os.environ.get("MAX_ITERATIONS", "15"))
    logger.lm_thinking(iteration, max_iter)

    result = _lm_reason_core(state)

    # Determine what the LM decided and log it
    if result.get("status") == "success":
        logger.lm_done(result.get("final_summary", ""))
    elif result.get("status") == "failed":
        logger.lm_failed(result.get("final_summary", ""))
    elif result.get("status") == "max_iter":
        logger.lm_max_iter()
    elif result.get("pending_tool_call"):
        tc = result["pending_tool_call"]
        name = tc.get("name", "?")
        args = tc.get("args", {})
        # Pick the most descriptive arg for the log line
        key_arg = (
            args.get("intent") or args.get("symbol") or
            args.get("file_path") or args.get("task_type") or ""
        )
        logger.lm_tool_call(name, str(key_arg)[:80])
    else:
        # Check if a patch was written
        msgs = result.get("messages", state.get("messages", []))
        for msg in reversed(msgs):
            content = msg.content if hasattr(msg, "content") and isinstance(msg.content, str) else ""
            if "<patch>" in content:
                logger.lm_patch()
                result["last_patch_author"] = "lm"
                break

    return result


# ---------------------------------------------------------------------------
# Node: execute_tool
# ---------------------------------------------------------------------------

def execute_tool(state: AgentState) -> dict[str, Any]:
    tc = state.get("pending_tool_call")
    if not tc:
        return {"last_tool_result": {"error": "No pending tool call"}}

    tool_name = tc.get("name", "")
    tool_args = tc.get("args", {})
    tool_id = tc.get("id", "tool_call_0")

    reset_sm_usage()

    tool_fn = _TOOL_MAP.get(tool_name)
    if tool_fn is None:
        result_str = json.dumps({"error": f"Unknown tool: {tool_name}"})
    else:
        try:
            result_str = tool_fn.invoke(tool_args)
        except Exception as e:
            result_str = json.dumps({"error": str(e)})

    # Log the result
    try:
        parsed_result = json.loads(result_str)
        snippet = (
            parsed_result.get("answer")
            or parsed_result.get("source_code", "")[:60]
            or str(parsed_result)[:80]
        )
        has_error = "error" in parsed_result
    except Exception:
        snippet = result_str[:80]
        has_error = "error" in result_str.lower()
    logger.tool_result(tool_name, str(snippet)[:100], success=not has_error)

    sm_used = get_sm_usage()
    prev_sm = state.get("sm_token_usage", {"input": 0, "output": 0})
    updated_sm = {
        "input": prev_sm["input"] + sm_used["input"],
        "output": prev_sm["output"] + sm_used["output"],
    }

    updated_messages = list(state.get("messages", [])) + [
        ToolMessage(content=result_str, tool_call_id=tool_id)
    ]

    return {
        "messages": updated_messages,
        "last_tool_result": json.loads(result_str) if result_str.startswith(("{", "[")) else {"raw": result_str},
        "pending_tool_call": None,
        "sm_token_usage": updated_sm,
    }


# ---------------------------------------------------------------------------
# Node: apply_patch_node
# ---------------------------------------------------------------------------

def apply_patch_node(state: AgentState) -> dict[str, Any]:
    repo_path = state["repo_path"]
    messages = state.get("messages", [])
    patch_str = extract_patch_from_messages(messages)

    if not patch_str:
        msg = "ERROR: Could not extract patch from message history"
        logger.patch_result(False, [], "No patch found in last LM message")
        return {"messages": messages + [ToolMessage(content=msg, tool_call_id="patch_apply")]}

    # Preview which files will be touched
    file_hints = re.findall(r"^\+\+\+\s+[ab]/(.+)$", patch_str, re.MULTILINE)
    logger.patch_applying(file_hints or ["unknown"])

    result = apply_patch(repo_path, patch_str)
    logger.patch_result(result["success"], result["files_modified"], result.get("error") or "")

    patch_history = list(state.get("patch_history", []))
    if result["success"]:
        patch_history.append(patch_str)

    return {
        "messages": messages + [ToolMessage(content=json.dumps(result), tool_call_id="patch_apply")],
        "patch_history": patch_history,
        "last_patch_success": result["success"],
    }


# ---------------------------------------------------------------------------
# Node: run_and_verify
# ---------------------------------------------------------------------------

def run_and_verify(state: AgentState) -> dict[str, Any]:
    logger.test_running()
    repo_path = state["repo_path"]
    raw_output = run_tests(repo_path)

    reset_sm_usage()
    parsed_str = parse_execution_output.invoke({
        "raw_output": raw_output,
        "task_type": "pytest",
        "repo_path": repo_path,
    })

    sm_used = get_sm_usage()
    prev_sm = state.get("sm_token_usage", {"input": 0, "output": 0})
    updated_sm = {
        "input": prev_sm["input"] + sm_used["input"],
        "output": prev_sm["output"] + sm_used["output"],
    }

    try:
        parsed = json.loads(parsed_str)
    except json.JSONDecodeError:
        parsed = {"raw_summary": parsed_str}

    logger.test_result(
        status=parsed.get("status", "unknown"),
        passed=parsed.get("passed", 0),
        failed=parsed.get("failed", 0),
        total=parsed.get("total", 0),
    )

    test_results = list(state.get("test_results", [])) + [parsed]
    digest = json.dumps(parsed, indent=2)
    updated_messages = list(state.get("messages", [])) + [
        ToolMessage(content=f"Test results:\n{digest}", tool_call_id="run_tests")
    ]

    result = {
        "messages": updated_messages,
        "test_results": test_results,
        "sm_token_usage": updated_sm,
    }
    if (
        state.get("last_patch_author") == "sm"
        and state.get("last_patch_success") is True
        and parsed.get("status") == "pass"
    ):
        result.update({
            "status": "success",
            "final_summary": "SM handled the localized task and tests passed.",
        })
    return result


# ---------------------------------------------------------------------------
# Node: finish
# ---------------------------------------------------------------------------

def finish(state: AgentState) -> dict[str, Any]:
    lm = state.get("lm_token_usage", {})
    sm = state.get("sm_token_usage", {})
    lm_in, lm_out = lm.get("input", 0), lm.get("output", 0)
    sm_in, sm_out = sm.get("input", 0), sm.get("output", 0)

    lm_in_price = float(os.environ.get("LM_INPUT_PRICE_PER_M", "3.00"))
    lm_out_price = float(os.environ.get("LM_OUTPUT_PRICE_PER_M", "15.00"))
    sm_in_price = float(os.environ.get("SM_INPUT_PRICE_PER_M", "0.14"))
    sm_out_price = float(os.environ.get("SM_OUTPUT_PRICE_PER_M", "0.28"))
    cost = (
        lm_in * lm_in_price + lm_out * lm_out_price +
        sm_in * sm_in_price + sm_out * sm_out_price
    ) / 1_000_000

    logger.task_summary(
        mode="dual-model",
        status=state.get("status", "unknown"),
        iterations=state.get("iteration_count", 0),
        lm_in=lm_in, lm_out=lm_out,
        sm_in=sm_in, sm_out=sm_out,
        cost=cost,
        elapsed=0,  # wall time tracked in main.py
    )
    return {}


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------

def route_initial_model(state: AgentState) -> Literal["sm_patch_attempt", "lm_reason"]:
    if state.get("initial_route") == "sm_first" and not state.get("sm_attempted"):
        return "sm_patch_attempt"
    return "lm_reason"


def route_sm_output(state: AgentState) -> Literal["apply_patch", "lm_reason"]:
    for msg in reversed(state.get("messages", [])):
        content = msg.content if hasattr(msg, "content") and isinstance(msg.content, str) else ""
        if "<patch>" in content:
            return "apply_patch"
        if content:
            break
    return "lm_reason"


def route_after_tests(state: AgentState) -> Literal["lm_reason", "finish"]:
    status = state.get("status", "running")
    if status in ("success", "failed", "max_iter"):
        return "finish"
    return "lm_reason"


def route_lm_output(state: AgentState) -> Literal["execute_tool", "apply_patch", "run_and_verify", "finish"]:
    status = state.get("status", "running")
    if status in ("success", "failed", "max_iter"):
        return "finish"

    if state.get("pending_tool_call"):
        return "execute_tool"

    for msg in reversed(state.get("messages", [])):
        content = msg.content if hasattr(msg, "content") and isinstance(msg.content, str) else ""
        if "<patch>" in content:
            return "apply_patch"
        if content:
            break

    return "finish"


# ---------------------------------------------------------------------------
# Build graph
# ---------------------------------------------------------------------------

def build_graph():
    graph = StateGraph(AgentState)

    graph.add_node("index_codebase", index_codebase)
    graph.add_node("route_by_cost", route_by_cost)
    graph.add_node("sm_patch_attempt", sm_patch_attempt)
    graph.add_node("lm_reason", lm_reason)
    graph.add_node("execute_tool", execute_tool)
    graph.add_node("apply_patch", apply_patch_node)
    graph.add_node("run_and_verify", run_and_verify)
    graph.add_node("finish", finish)

    graph.set_entry_point("index_codebase")
    graph.add_edge("index_codebase", "route_by_cost")

    graph.add_conditional_edges(
        "route_by_cost",
        route_initial_model,
        {
            "sm_patch_attempt": "sm_patch_attempt",
            "lm_reason": "lm_reason",
        },
    )

    graph.add_conditional_edges(
        "sm_patch_attempt",
        route_sm_output,
        {
            "apply_patch": "apply_patch",
            "lm_reason": "lm_reason",
        },
    )

    graph.add_conditional_edges(
        "lm_reason",
        route_lm_output,
        {
            "execute_tool": "execute_tool",
            "apply_patch": "apply_patch",
            "run_and_verify": "run_and_verify",
            "finish": "finish",
        },
    )

    graph.add_edge("execute_tool", "lm_reason")
    graph.add_edge("apply_patch", "run_and_verify")
    graph.add_conditional_edges(
        "run_and_verify",
        route_after_tests,
        {
            "lm_reason": "lm_reason",
            "finish": "finish",
        },
    )
    graph.add_edge("finish", END)

    return graph.compile()
