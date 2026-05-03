"""One-shot codebase indexer: builds symbol map + dependency graph using tree-sitter."""

import ast
import json
import os
import time
from pathlib import Path
from typing import Any

from .small_model import call_sm

try:
    import tree_sitter_python as tspython
    from tree_sitter import Language, Parser

    PY_LANGUAGE = Language(tspython.language())
    _TS_AVAILABLE = True
except Exception:
    _TS_AVAILABLE = False


# ---------------------------------------------------------------------------
# Tree-sitter helpers
# ---------------------------------------------------------------------------

def _make_parser() -> "Parser | None":
    if not _TS_AVAILABLE:
        return None
    p = Parser(PY_LANGUAGE)
    return p


def _extract_symbols_ts(source: str, file_path: str) -> dict[str, Any]:
    """Extract functions, classes, and imports using tree-sitter."""
    parser = _make_parser()
    if parser is None:
        return _extract_symbols_ast(source, file_path)

    tree = parser.parse(source.encode())
    root = tree.root_node

    symbols: dict[str, Any] = {}
    imports: list[str] = []

    def _first_line(node) -> str:
        text = source[node.start_byte:node.end_byte]
        return text.split("\n")[0].strip()

    def _get_docstring(node) -> str:
        for child in node.children:
            if child.type == "block":
                for stmt in child.children:
                    if stmt.type == "expression_statement":
                        for s in stmt.children:
                            if s.type == "string":
                                raw = source[s.start_byte:s.end_byte]
                                return raw.strip("\"' \n\t").split("\n")[0][:120]
        return ""

    def walk(node):
        if node.type in ("function_definition", "async_function_definition"):
            name_node = node.child_by_field_name("name")
            name = source[name_node.start_byte:name_node.end_byte] if name_node else "unknown"
            params_node = node.child_by_field_name("parameters")
            params = source[params_node.start_byte:params_node.end_byte] if params_node else "()"
            doc = _get_docstring(node)
            symbols[name] = {
                "type": "function",
                "file": file_path,
                "line_start": node.start_point[0] + 1,
                "line_end": node.end_point[0] + 1,
                "parameters": params,
                "summary": doc or _first_line(node),
            }
        elif node.type == "class_definition":
            name_node = node.child_by_field_name("name")
            name = source[name_node.start_byte:name_node.end_byte] if name_node else "unknown"
            doc = _get_docstring(node)
            methods = []
            for child in node.children:
                if child.type == "block":
                    for item in child.children:
                        if item.type in ("function_definition", "async_function_definition"):
                            m_node = item.child_by_field_name("name")
                            if m_node:
                                methods.append(source[m_node.start_byte:m_node.end_byte])
            symbols[name] = {
                "type": "class",
                "file": file_path,
                "line_start": node.start_point[0] + 1,
                "line_end": node.end_point[0] + 1,
                "methods": methods,
                "summary": doc or _first_line(node),
            }
        elif node.type in ("import_statement", "import_from_statement"):
            imports.append(source[node.start_byte:node.end_byte].strip())

        for child in node.children:
            walk(child)

    walk(root)
    return {"symbols": symbols, "imports": imports}


def _extract_symbols_ast(source: str, file_path: str) -> dict[str, Any]:
    """Fallback: extract symbols using stdlib ast module."""
    symbols: dict[str, Any] = {}
    imports: list[str] = []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {"symbols": symbols, "imports": imports}

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            doc = ast.get_docstring(node) or ""
            params = [a.arg for a in node.args.args]
            symbols[node.name] = {
                "type": "function",
                "file": file_path,
                "line_start": node.lineno,
                "line_end": getattr(node, "end_lineno", node.lineno),
                "parameters": f"({', '.join(params)})",
                "summary": doc[:120] if doc else f"def {node.name}",
            }
        elif isinstance(node, ast.ClassDef):
            doc = ast.get_docstring(node) or ""
            methods = [n.name for n in ast.walk(node) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n is not node]
            symbols[node.name] = {
                "type": "class",
                "file": file_path,
                "line_start": node.lineno,
                "line_end": getattr(node, "end_lineno", node.lineno),
                "methods": methods,
                "summary": doc[:120] if doc else f"class {node.name}",
            }
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(f"import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            names = ", ".join(a.name for a in node.names)
            imports.append(f"from {node.module or '.'} import {names}")

    return {"symbols": symbols, "imports": imports}


# ---------------------------------------------------------------------------
# Dependency graph helpers
# ---------------------------------------------------------------------------

def _resolve_import_to_file(import_str: str, all_files: list[str], repo_root: str) -> list[str]:
    """Best-effort: map an import string to a file in the repo."""
    results = []
    for file in all_files:
        rel = os.path.relpath(file, repo_root).replace(os.sep, "/").replace(".py", "").replace("/", ".")
        if rel in import_str or os.path.basename(file).replace(".py", "") in import_str:
            results.append(os.path.relpath(file, repo_root))
    return results


# ---------------------------------------------------------------------------
# Main indexer
# ---------------------------------------------------------------------------

def build_index(repo_path: str) -> dict:
    """
    Walk the repo, extract symbols, generate SM summaries, build dep graph.
    Returns the full index dict and writes it to {repo_path}/.agent_index.json.
    """
    repo_path = os.path.abspath(repo_path)
    py_files = sorted(
        str(p) for p in Path(repo_path).rglob("*.py")
        if ".venv" not in str(p) and "__pycache__" not in str(p)
    )

    symbol_index: dict[str, Any] = {}
    file_symbols: dict[str, list[str]] = {}
    raw_imports: dict[str, list[str]] = {}
    file_sources: dict[str, str] = {}

    for fpath in py_files:
        try:
            source = Path(fpath).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = os.path.relpath(fpath, repo_path)
        file_sources[rel] = source
        extracted = _extract_symbols_ts(source, rel)
        symbol_index.update(extracted["symbols"])
        file_symbols[rel] = list(extracted["symbols"].keys())
        raw_imports[rel] = extracted["imports"]

    # Build dependency graph
    dep_graph: dict[str, list[str]] = {}
    all_rels = list(file_symbols.keys())
    for rel, imports in raw_imports.items():
        deps = []
        for imp in imports:
            resolved = _resolve_import_to_file(imp, [os.path.join(repo_path, r) for r in all_rels], repo_path)
            deps.extend(resolved)
        dep_graph[rel] = list(set(deps))

    # Generate file summaries via SM in batches of 5
    file_summary: dict[str, str] = {}
    sm_usage = {"input": 0, "output": 0}
    batch_size = 5
    files_list = list(file_sources.items())
    for batch_start in range(0, len(files_list), batch_size):
        batch = files_list[batch_start:batch_start + batch_size]
        for rel, source in batch:
            prompt = (
                f"In 2 sentences, describe what this Python file does and what its main exports are.\n\n"
                f"File: {rel}\n\n```python\n{source[:3000]}\n```"
            )
            try:
                response, usage = call_sm(prompt)
                sm_usage["input"] += usage.get("input_tokens", 0)
                sm_usage["output"] += usage.get("output_tokens", 0)
                file_summary[rel] = response.strip()
            except Exception as e:
                file_summary[rel] = f"(summary unavailable: {e})"
        if batch_start + batch_size < len(files_list):
            time.sleep(0.5)

    index = {
        "repo_path": repo_path,
        "symbol_index": symbol_index,
        "file_symbols": file_symbols,
        "file_summary": file_summary,
        "dep_graph": dep_graph,
        "sm_token_usage": sm_usage,
    }

    index_path = os.path.join(repo_path, ".agent_index.json")
    with open(index_path, "w", encoding="utf-8") as f:
        json.dump(index, f, indent=2)

    return index


def generate_thumbnail(index: dict, max_tokens: int = 500) -> str:
    """
    Generate a compact (~500 token) thumbnail of the codebase for the LM's context.
    """
    lines = ["# Codebase Map\n"]
    for rel, summary in index.get("file_summary", {}).items():
        symbols = index.get("file_symbols", {}).get(rel, [])
        sym_str = ", ".join(symbols[:10]) + ("..." if len(symbols) > 10 else "")
        lines.append(f"## {rel}")
        lines.append(f"{summary}")
        if sym_str:
            lines.append(f"Symbols: {sym_str}")
        lines.append("")

    thumbnail = "\n".join(lines)
    # Rough trim: 1 token ≈ 4 chars, target max_tokens
    max_chars = max_tokens * 4
    if len(thumbnail) > max_chars:
        thumbnail = thumbnail[:max_chars] + "\n... (truncated)"
    return thumbnail


def load_index(repo_path: str) -> dict:
    """Load the pre-built index from disk."""
    index_path = os.path.join(repo_path, ".agent_index.json")
    with open(index_path, "r", encoding="utf-8") as f:
        return json.load(f)
