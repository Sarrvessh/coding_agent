"""4 LM-callable tools — all backed by the small model or tree-sitter (local)."""

import json
import os
from pathlib import Path
from typing import Any, Optional

try:
    import langchain
    if not hasattr(langchain, "debug"):
        langchain.debug = False
    if not hasattr(langchain, "verbose"):
        langchain.verbose = False
except Exception:
    pass

from langchain_core.tools import tool

from .small_model import call_sm
from .codebase_index import load_index

try:
    import tree_sitter_python as tspython
    from tree_sitter import Language, Parser

    _PY_LANGUAGE = Language(tspython.language())
    _TS_AVAILABLE = True
except Exception:
    _TS_AVAILABLE = False

# Thread-local SM usage accumulator — populated during tool execution
# and read by graph.py after the tool node runs.
_sm_usage_accumulator: dict = {"input": 0, "output": 0}


def reset_sm_usage():
    global _sm_usage_accumulator
    _sm_usage_accumulator = {"input": 0, "output": 0}


def get_sm_usage() -> dict:
    return dict(_sm_usage_accumulator)


def _accum(usage: dict):
    _sm_usage_accumulator["input"] += usage.get("input_tokens", 0)
    _sm_usage_accumulator["output"] += usage.get("output_tokens", 0)


# ---------------------------------------------------------------------------
# Tool 1: query_codebase (SM-backed)
# ---------------------------------------------------------------------------

@tool
def query_codebase(intent: str, scope: Optional[str] = None, repo_path: str = ".") -> str:
    """
    Search the codebase index to answer a natural language question about the code.
    Returns JSON with: answer, evidence (file+line+snippet), confidence, related_symbols.
    Never returns raw file contents.
    """
    reset_sm_usage()
    try:
        index = load_index(repo_path)
    except FileNotFoundError:
        return json.dumps({"error": "Index not found. Run build_index first.", "answer": "", "evidence": [], "confidence": 0.0, "related_symbols": []})

    # Filter index by scope if provided
    if scope:
        filtered_symbols = {
            k: v for k, v in index.get("symbol_index", {}).items()
            if scope in v.get("file", "")
        }
        filtered_summaries = {
            k: v for k, v in index.get("file_summary", {}).items()
            if scope in k
        }
    else:
        filtered_symbols = index.get("symbol_index", {})
        filtered_summaries = index.get("file_summary", {})

    # Trim index for SM context (keep it concise)
    index_snapshot = {
        "symbols": {k: {
            "file": v["file"],
            "line_start": v.get("line_start"),
            "line_end": v.get("line_end"),
            "type": v.get("type"),
            "summary": v.get("summary", ""),
        } for k, v in list(filtered_symbols.items())[:80]},
        "file_summaries": filtered_summaries,
        "dep_graph": index.get("dep_graph", {}),
    }
    index_json = json.dumps(index_snapshot, indent=2)[:6000]

    prompt = (
        "You are a code search assistant. Given this codebase index and symbol map, "
        "answer the following question as concisely as possible.\n\n"
        "Return ONLY a valid JSON object with these fields:\n"
        "  answer (str): direct answer to the question\n"
        "  evidence (list of {file, line_start, line_end, snippet}): max 5 items\n"
        "  confidence (float 0-1)\n"
        "  related_symbols (list of str)\n\n"
        f"Question: {intent}\n"
        f"Scope: {scope or 'entire codebase'}\n\n"
        f"Index:\n{index_json}"
    )

    response, usage = call_sm(prompt)
    _accum(usage)

    # Parse JSON from response
    try:
        start = response.find("{")
        end = response.rfind("}") + 1
        if start >= 0 and end > start:
            return response[start:end]
    except Exception:
        pass
    return json.dumps({
        "answer": response,
        "evidence": [],
        "confidence": 0.5,
        "related_symbols": [],
    })


# ---------------------------------------------------------------------------
# Tool 2: get_patch_context (local tree-sitter, no SM call)
# ---------------------------------------------------------------------------

def _get_lines(source: str, line_start: int, line_end: int, context: int = 5) -> str:
    lines = source.split("\n")
    start = max(0, line_start - 1 - context)
    end = min(len(lines), line_end + context)
    numbered = [f"{i+1:4d}: {lines[i]}" for i in range(start, end)]
    return "\n".join(numbered)


def _find_symbol_range_ts(source: str, symbol: str) -> Optional[tuple[int, int]]:
    if not _TS_AVAILABLE:
        return None
    from tree_sitter import Language, Parser
    parser = Parser(_PY_LANGUAGE)
    tree = parser.parse(source.encode())

    def walk(node):
        if node.type in ("function_definition", "async_function_definition", "class_definition"):
            name_node = node.child_by_field_name("name")
            if name_node:
                name = source[name_node.start_byte:name_node.end_byte]
                if name == symbol:
                    return node.start_point[0] + 1, node.end_point[0] + 1
        for child in node.children:
            result = walk(child)
            if result:
                return result
        return None

    return walk(tree.root_node)


def _find_symbol_range_ast(source: str, symbol: str) -> Optional[tuple[int, int]]:
    import ast
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name == symbol:
                return node.lineno, getattr(node, "end_lineno", node.lineno)
    return None


def _get_dependencies(source: str, line_start: int, line_end: int) -> list[str]:
    """Extract called names within a symbol's body using ast."""
    import ast
    lines = source.split("\n")
    snippet = "\n".join(lines[line_start - 1:line_end])
    calls = []
    try:
        tree = ast.parse(snippet)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    calls.append(node.func.id)
                elif isinstance(node.func, ast.Attribute):
                    calls.append(node.func.attr)
    except SyntaxError:
        pass
    return list(set(calls))


@tool
def get_patch_context(file_path: str, symbol: str, repo_path: str = ".") -> str:
    """
    Retrieve the exact source lines for a named function or class, plus ±5 lines
    of surrounding context and list of symbols it calls.
    Returns JSON: {file, line_start, line_end, source_code, dependencies}.
    This is a local deterministic tool — no SM call.
    """
    full_path = os.path.join(repo_path, file_path)
    try:
        source = Path(full_path).read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return json.dumps({"error": str(e)})

    range_result = _find_symbol_range_ts(source, symbol) or _find_symbol_range_ast(source, symbol)
    if range_result is None:
        return json.dumps({"error": f"Symbol '{symbol}' not found in {file_path}"})

    line_start, line_end = range_result
    source_code = _get_lines(source, line_start, line_end, context=5)
    deps = _get_dependencies(source, line_start, line_end)

    return json.dumps({
        "file": file_path,
        "line_start": line_start,
        "line_end": line_end,
        "source_code": source_code,
        "dependencies": deps,
    })


# ---------------------------------------------------------------------------
# Tool 3: parse_execution_output (SM-backed)
# ---------------------------------------------------------------------------

_PARSE_PROMPTS = {
    "pytest": (
        "Parse this pytest output. Return ONLY a valid JSON object with these fields:\n"
        "  status ('pass' or 'fail')\n"
        "  total (int)\n"
        "  passed (int)\n"
        "  failed (int)\n"
        "  failures (list of {test_name, file, line, assertion_message, relevant_snippet})\n\n"
        "Output:\n"
    ),
    "python_error": (
        "Parse this Python traceback. Return ONLY a valid JSON object with these fields:\n"
        "  error_type (str)\n"
        "  message (str)\n"
        "  file (str)\n"
        "  line (int)\n"
        "  relevant_snippet (str, 5 lines around error)\n\n"
        "Output:\n"
    ),
    "lint": (
        "Parse this linting output. Return ONLY a valid JSON object with these fields:\n"
        "  issue_count (int)\n"
        "  critical_issues (list of {file, line, rule, message}, max 5)\n\n"
        "Output:\n"
    ),
}


@tool
def parse_execution_output(raw_output: str, task_type: str = "pytest") -> str:
    """
    Parse raw stdout/stderr from a test or build run into structured JSON.
    task_type must be one of: pytest, python_error, lint.
    The LM never sees the raw output — only this structured result.
    """
    prompt_prefix = _PARSE_PROMPTS.get(task_type, _PARSE_PROMPTS["pytest"])
    # Trim raw output to avoid blowing SM context
    trimmed = raw_output[:3000] if len(raw_output) > 3000 else raw_output
    prompt = prompt_prefix + trimmed

    response, usage = call_sm(prompt)
    _accum(usage)

    try:
        start = response.find("{")
        end = response.rfind("}") + 1
        if start >= 0 and end > start:
            return response[start:end]
    except Exception:
        pass
    return json.dumps({"raw_summary": response})


# ---------------------------------------------------------------------------
# Tool 4: find_related_tests (local tree-sitter, no SM call)
# ---------------------------------------------------------------------------

@tool
def find_related_tests(symbol: str, repo_path: str = ".") -> str:
    """
    Find test functions that reference a given symbol (function or class name).
    Returns JSON: {symbol, test_file, test_functions: [{name, line, brief_description}]}.
    Local deterministic tool — no SM call.
    """
    try:
        index = load_index(repo_path)
    except FileNotFoundError:
        return json.dumps({"symbol": symbol, "test_file": None, "test_functions": []})

    results = []
    repo_root = index.get("repo_path", repo_path)

    for rel_path in index.get("file_symbols", {}).keys():
        # Only look at test files
        basename = os.path.basename(rel_path)
        if not (basename.startswith("test_") or basename.endswith("_test.py")):
            continue

        full_path = os.path.join(repo_root, rel_path)
        try:
            source = Path(full_path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        if symbol not in source:
            continue

        # Find test functions referencing the symbol
        test_functions = _find_test_functions_for_symbol(source, symbol)
        if test_functions:
            results.append({
                "symbol": symbol,
                "test_file": rel_path,
                "test_functions": test_functions,
            })

    if not results:
        return json.dumps({"symbol": symbol, "test_file": None, "test_functions": []})
    return json.dumps(results[0] if len(results) == 1 else results)


def _find_test_functions_for_symbol(source: str, symbol: str) -> list[dict]:
    """Use ast to find test functions that call/reference the given symbol."""
    import ast
    results = []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return results

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not node.name.startswith("test_"):
            continue

        # Check if symbol appears anywhere in this function
        func_src = ast.unparse(node) if hasattr(ast, "unparse") else ""
        found = symbol in func_src

        if not found:
            # Fallback: check source lines
            lines = source.split("\n")
            func_lines = lines[node.lineno - 1:getattr(node, "end_lineno", node.lineno)]
            found = any(symbol in line for line in func_lines)

        if found:
            doc = ast.get_docstring(node) or ""
            results.append({
                "name": node.name,
                "line": node.lineno,
                "brief_description": doc[:100] if doc else f"Test referencing {symbol}",
            })

    return results


# ---------------------------------------------------------------------------
# Tool registry for LM
# ---------------------------------------------------------------------------

ALL_TOOLS = [query_codebase, get_patch_context, parse_execution_output, find_related_tests]
