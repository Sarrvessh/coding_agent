"""Applies unified diffs to files safely with backup + AST validation."""

import ast
import os
import re
import shutil
from pathlib import Path
from typing import Optional


def _parse_unified_diff(unified_diff: str) -> list[dict]:
    """Parse a unified diff into a list of file-patch operations."""
    patches = []
    current: Optional[dict] = None
    lines = unified_diff.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("--- "):
            if current:
                patches.append(current)
            # Strip leading a/ or b/ prefix used by git
            raw_path = line[4:].split("\t")[0].strip()
            path = re.sub(r"^[ab]/", "", raw_path)
            current = {"old_file": path, "new_file": path, "hunks": []}
        elif line.startswith("+++ ") and current is not None:
            raw_path = line[4:].split("\t")[0].strip()
            path = re.sub(r"^[ab]/", "", raw_path)
            current["new_file"] = path
        elif line.startswith("@@ ") and current is not None:
            match = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
            if match:
                current["hunks"].append({
                    "old_start": int(match.group(1)),
                    "old_count": int(match.group(2) or 1),
                    "new_start": int(match.group(3)),
                    "new_count": int(match.group(4) or 1),
                    "lines": [],
                })
        elif current and current["hunks"]:
            current["hunks"][-1]["lines"].append(line)
        i += 1
    if current:
        patches.append(current)
    return patches


def _apply_hunk(original_lines: list[str], hunk: dict) -> list[str]:
    """Apply a single hunk to a list of lines. Returns updated lines."""
    result = []
    # old_start is 1-indexed; 0 means insert at beginning (new file convention)
    old_start_1indexed = hunk["old_start"]
    if old_start_1indexed == 0:
        # New-file hunk: no lines to copy before, nothing to remove
        insert_before = 0
    else:
        insert_before = old_start_1indexed - 1  # convert to 0-indexed

    # Copy lines before the hunk
    result.extend(original_lines[:insert_before])

    orig_pos = insert_before
    for hline in hunk["lines"]:
        if not hline:
            # Empty trailing line in diff — treat as context if we still have lines
            if orig_pos < len(original_lines):
                result.append(original_lines[orig_pos])
                orig_pos += 1
        elif hline[0] == "-":
            # Remove line — advance original position, don't output
            orig_pos += 1
        elif hline[0] == "+":
            # Add new line (strip the leading `+`)
            content = hline[1:]
            if not content.endswith("\n"):
                content += "\n"
            result.append(content)
        elif hline[0] == " ":
            # Context line — keep original
            if orig_pos < len(original_lines):
                result.append(original_lines[orig_pos])
            orig_pos += 1

    # Copy remaining lines after the hunk
    result.extend(original_lines[orig_pos:])
    return result


def apply_patch(repo_path: str, unified_diff: str) -> dict:
    """
    Apply a unified diff string to the repo.
    - Backs up affected files as {file}.bak before patching.
    - Validates patched Python files with ast.parse.
    - Rolls back on validation failure.
    Returns: {success, files_modified, error}
    """
    if not unified_diff.strip():
        return {"success": False, "files_modified": [], "error": "Empty patch"}

    patches = _parse_unified_diff(unified_diff)
    if not patches:
        return {"success": False, "files_modified": [], "error": "Could not parse unified diff"}

    files_modified = []
    backups: dict[str, str] = {}

    try:
        for patch_op in patches:
            rel_path = patch_op["new_file"]
            # Normalize path separators for the current OS
            rel_path = rel_path.replace("/", os.sep)
            full_path = os.path.join(repo_path, rel_path)

            # Read existing content
            if os.path.exists(full_path):
                original_content = Path(full_path).read_text(encoding="utf-8", errors="replace")
                original_lines = original_content.splitlines(keepends=True)
            else:
                original_lines = []

            # Backup existing file
            if os.path.exists(full_path):
                bak_path = full_path + ".bak"
                shutil.copy2(full_path, bak_path)
                backups[full_path] = bak_path

            # Apply all hunks sequentially
            current_lines = original_lines
            for hunk in patch_op["hunks"]:
                current_lines = _apply_hunk(current_lines, hunk)

            new_content = "".join(current_lines)

            # Validate Python syntax before writing
            if full_path.endswith(".py"):
                try:
                    ast.parse(new_content)
                except SyntaxError as e:
                    raise ValueError(f"Patched file has syntax error: {e}")

            # Write patched file
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            Path(full_path).write_text(new_content, encoding="utf-8")
            files_modified.append(patch_op["new_file"].replace(os.sep, "/"))

        return {"success": True, "files_modified": files_modified, "error": None}

    except Exception as e:
        # Rollback all backed-up files
        for orig_path, bak_path in backups.items():
            try:
                shutil.copy2(bak_path, orig_path)
            except Exception:
                pass
        return {"success": False, "files_modified": [], "error": str(e)}
    finally:
        # Clean up backup files
        for orig_path, bak_path in backups.items():
            if os.path.exists(bak_path):
                try:
                    os.remove(bak_path)
                except Exception:
                    pass
