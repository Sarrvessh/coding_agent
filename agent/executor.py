"""Runs bash/pytest commands and captures output. Raw output never sent to LM."""

import subprocess
import os


def run_tests(repo_path: str, timeout: int = 30) -> str:
    """Run pytest on the repo's tests/ directory. Returns raw stdout+stderr."""
    tests_dir = os.path.join(repo_path, "tests")
    if not os.path.isdir(tests_dir):
        return "ERROR: tests/ directory not found"

    try:
        result = subprocess.run(
            ["python", "-m", "pytest", tests_dir, "-v", "--tb=short", "--no-header"],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=repo_path,
        )
        return (result.stdout + result.stderr).strip()
    except subprocess.TimeoutExpired:
        return "ERROR: pytest timed out after 30 seconds"
    except FileNotFoundError:
        return "ERROR: pytest not found. Ensure pytest is installed."
    except Exception as e:
        return f"ERROR: {e}"


def run_python(repo_path: str, file: str, timeout: int = 30) -> str:
    """Run a specific Python file and return stdout+stderr."""
    full_path = os.path.join(repo_path, file)
    if not os.path.isfile(full_path):
        return f"ERROR: File not found: {file}"

    try:
        result = subprocess.run(
            ["python", full_path],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=repo_path,
        )
        return (result.stdout + result.stderr).strip()
    except subprocess.TimeoutExpired:
        return f"ERROR: execution timed out after {timeout} seconds"
    except Exception as e:
        return f"ERROR: {e}"
