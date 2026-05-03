"""Large model reasoning node — Claude/GPT via OpenRouter using LangChain."""

import os
import re
from typing import Any

from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage, AIMessage, ToolMessage

from .state import AgentState
from .tools import ALL_TOOLS

SYSTEM_PROMPT = """You are a coding agent. You have access to 4 tools:
  1. query_codebase — search the codebase index with a natural language question
  2. get_patch_context — retrieve exact source lines for a named function or class
  3. parse_execution_output — parse pytest/error/lint output into structured JSON
  4. find_related_tests — find tests that reference a given symbol

RULES you must follow:
- NEVER ask to read a full file. Always use query_codebase to find what you need,
  then get_patch_context to retrieve specific symbols before writing any patch.
- When you have a patch ready, output it as a unified diff wrapped in <patch> tags:
    <patch>
    --- a/path/to/file.py
    +++ b/path/to/file.py
    @@ ... @@
    ...
    </patch>
- Only output ONE patch block at a time. Wait for test results before writing the next.
- When you believe the task is complete and all tests pass, output:
    <done>Brief summary of what was changed and why.</done>
- If you encounter an unrecoverable error, output:
    <failed>Explanation of what went wrong.</failed>
- Always pass repo_path to tools when calling them.
- Think step by step before writing a patch. Understand the bug/feature first.
"""


def _get_lm_client(repo_path: str) -> ChatOpenAI:
    model = os.environ.get("LM_MODEL", "anthropic/claude-3.5-sonnet-20241022")
    return ChatOpenAI(
        model=model,
        base_url="https://openrouter.ai/api/v1",
        api_key=os.environ.get("OPENROUTER_API_KEY", ""),
        temperature=0.2,
        max_tokens=2048,
    ).bind_tools(ALL_TOOLS)


def lm_reason(state: AgentState) -> dict[str, Any]:
    """
    LangGraph node: call the large model with current message history.
    Parses output for tool calls, <patch>, <done>, or <failed> tags.
    """
    repo_path = state["repo_path"]
    lm = _get_lm_client(repo_path)

    # Build message list
    messages: list = []

    # System message with codebase map
    system_content = (
        SYSTEM_PROMPT
        + f"\n\n## Current Task\n{state['task_description']}"
        + f"\n\n## Repo Path\n{repo_path}"
        + f"\n\n## Codebase Map\n{state.get('codebase_map', '(not yet indexed)')}"
    )
    messages.append(SystemMessage(content=system_content))

    # Append existing history
    for msg in state.get("messages", []):
        messages.append(msg)

    # Invoke LM
    try:
        response = lm.invoke(messages)
    except Exception as e:
        # Return a failed state instead of raising so the graph can log and continue
        err_msg = f"LM invocation error: {e}"
        updated_messages = list(state.get("messages", [])) + [AIMessage(content=err_msg)]
        return {
            "messages": updated_messages,
            "status": "failed",
            "final_summary": err_msg,
            "lm_token_usage": state.get("lm_token_usage", {"input": 0, "output": 0}),
            "iteration_count": state.get("iteration_count", 0) + 1,
            "pending_tool_call": None,
        }

    # Track token usage
    usage_meta = getattr(response, "usage_metadata", None) or {}
    new_lm_usage = {
        "input": state.get("lm_token_usage", {}).get("input", 0) + (usage_meta.get("input_tokens", 0)),
        "output": state.get("lm_token_usage", {}).get("output", 0) + (usage_meta.get("output_tokens", 0)),
    }

    # Append LM response to message history
    updated_messages = list(state.get("messages", [])) + [response]

    # Parse the response
    content = response.content if isinstance(response.content, str) else ""
    tool_calls = getattr(response, "tool_calls", None) or []

    # Determine pending action
    pending_tool_call = None
    new_status = state.get("status", "running")

    if tool_calls:
        # Take first tool call
        tc = tool_calls[0]
        # Inject repo_path into tool args if not present
        args = dict(tc.get("args", {}))
        if "repo_path" not in args:
            args["repo_path"] = repo_path
        pending_tool_call = {
            "id": tc.get("id", ""),
            "name": tc.get("name", ""),
            "args": args,
        }
    elif "<done>" in content:
        match = re.search(r"<done>(.*?)</done>", content, re.DOTALL)
        new_status = "success"
        return {
            "messages": updated_messages,
            "status": "success",
            "final_summary": match.group(1).strip() if match else content,
            "lm_token_usage": new_lm_usage,
            "iteration_count": state.get("iteration_count", 0) + 1,
            "pending_tool_call": None,
        }
    elif "<failed>" in content:
        match = re.search(r"<failed>(.*?)</failed>", content, re.DOTALL)
        new_status = "failed"
        return {
            "messages": updated_messages,
            "status": "failed",
            "final_summary": match.group(1).strip() if match else content,
            "lm_token_usage": new_lm_usage,
            "iteration_count": state.get("iteration_count", 0) + 1,
            "pending_tool_call": None,
        }
    elif "<patch>" in content:
        # Patch is embedded in the AI message content — graph will pick it up
        pass

    new_iter = state.get("iteration_count", 0) + 1
    if new_iter >= int(os.environ.get("MAX_ITERATIONS", "15")):
        new_status = "max_iter"

    return {
        "messages": updated_messages,
        "pending_tool_call": pending_tool_call,
        "status": new_status,
        "lm_token_usage": new_lm_usage,
        "iteration_count": new_iter,
    }


def extract_patch_from_messages(messages: list) -> str | None:
    """Extract the most recent <patch>...</patch> block from message history."""
    for msg in reversed(messages):
        content = msg.content if isinstance(msg.content, str) else ""
        match = re.search(r"<patch>(.*?)</patch>", content, re.DOTALL)
        if match:
            return match.group(1).strip()
    return None
