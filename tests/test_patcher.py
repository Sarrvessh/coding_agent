"""Tests for the unified diff patcher."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from agent.patcher import apply_patch


ORIGINAL_CONTENT = '''\
def calculate_total(subtotal, tax_rate, discount):
    total = subtotal * (1 + tax_rate - discount)
    return round(total, 2)
'''

VALID_PATCH = '''\
--- a/src/calc.py
+++ b/src/calc.py
@@ -1,3 +1,3 @@
 def calculate_total(subtotal, tax_rate, discount):
-    total = subtotal * (1 + tax_rate - discount)
+    total = subtotal * (1 - discount) * (1 + tax_rate)
     return round(total, 2)
'''

INVALID_SYNTAX_PATCH = '''\
--- a/src/calc.py
+++ b/src/calc.py
@@ -1,3 +1,4 @@
 def calculate_total(subtotal, tax_rate, discount):
-    total = subtotal * (1 + tax_rate - discount)
+    total = subtotal * (1 - discount) * (1 + tax_rate)
+    this is not valid python !!!@@@
     return round(total, 2)
'''


class TestApplyPatch:
    def test_valid_patch_changes_file(self, tmp_path):
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        calc_file = src_dir / "calc.py"
        calc_file.write_text(ORIGINAL_CONTENT, encoding="utf-8")

        result = apply_patch(str(tmp_path), VALID_PATCH)

        assert result["success"] is True
        assert "src/calc.py" in result["files_modified"] or "src\\calc.py" in result["files_modified"]
        new_content = calc_file.read_text(encoding="utf-8")
        assert "(1 - discount) * (1 + tax_rate)" in new_content
        assert "(1 + tax_rate - discount)" not in new_content

    def test_valid_patch_removes_backup(self, tmp_path):
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        calc_file = src_dir / "calc.py"
        calc_file.write_text(ORIGINAL_CONTENT, encoding="utf-8")

        apply_patch(str(tmp_path), VALID_PATCH)

        assert not (src_dir / "calc.py.bak").exists()

    def test_invalid_syntax_patch_rolls_back(self, tmp_path):
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        calc_file = src_dir / "calc.py"
        calc_file.write_text(ORIGINAL_CONTENT, encoding="utf-8")

        result = apply_patch(str(tmp_path), INVALID_SYNTAX_PATCH)

        assert result["success"] is False
        assert "syntax" in result["error"].lower() or "SyntaxError" in result.get("error", "")
        # File should be restored to original
        restored = calc_file.read_text(encoding="utf-8")
        assert restored == ORIGINAL_CONTENT

    def test_empty_patch_returns_error(self, tmp_path):
        result = apply_patch(str(tmp_path), "")
        assert result["success"] is False
        assert result["error"]

    def test_patch_nonexistent_file_creates_it(self, tmp_path):
        patch = '''\
--- a/src/new_file.py
+++ b/src/new_file.py
@@ -0,0 +1,3 @@
+def hello():
+    return "world"
+
'''
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        result = apply_patch(str(tmp_path), patch)
        assert result["success"] is True
        assert (src_dir / "new_file.py").exists()

    def test_result_contains_files_modified(self, tmp_path):
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        (src_dir / "calc.py").write_text(ORIGINAL_CONTENT, encoding="utf-8")

        result = apply_patch(str(tmp_path), VALID_PATCH)
        assert len(result["files_modified"]) == 1

    def test_unparseable_diff_returns_error(self, tmp_path):
        result = apply_patch(str(tmp_path), "this is not a valid unified diff at all")
        assert result["success"] is False
