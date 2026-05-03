"""CLI entrypoint for the dual-model coding agent."""

import argparse
import json
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule

load_dotenv()

console = Console(highlight=False)

TASKS = [
    ("task1_bug_fix",   "Fix the discount bug in PaymentProcessor.calculate_total."),
    ("task2_feature",   "Add rate limiting (10 req/min per IP, sliding window) to the Middleware class and add tests."),
    ("task3_refactor",  "Refactor users.py and orders.py to use UserRepository and OrderRepository classes. Existing tests must pass."),
]


def _validate_env():
    if not os.environ.get("OPENROUTER_API_KEY"):
        console.print("[red]Missing OPENROUTER_API_KEY. Copy .env.example → .env and set your key.[/red]")
        sys.exit(1)


def _calc_cost(lm_usage: dict, sm_usage: dict) -> float:
    lm_in  = float(os.environ.get("LM_INPUT_PRICE_PER_M",  "3.00"))
    lm_out = float(os.environ.get("LM_OUTPUT_PRICE_PER_M", "15.00"))
    sm_in  = float(os.environ.get("SM_INPUT_PRICE_PER_M",  "0.14"))
    sm_out = float(os.environ.get("SM_OUTPUT_PRICE_PER_M", "0.28"))
    return (
        lm_usage.get("input",  0) * lm_in  / 1_000_000 +
        lm_usage.get("output", 0) * lm_out / 1_000_000 +
        sm_usage.get("input",  0) * sm_in  / 1_000_000 +
        sm_usage.get("output", 0) * sm_out / 1_000_000
    )


def run_task(task_description: str, repo_path: str, baseline: bool = False) -> dict:
    """Run the agent (dual or baseline) on a single task. Returns result dict."""
    from .graph import build_graph
    from .state import AgentState
    from . import logger

    repo_path = os.path.abspath(repo_path)
    if not os.path.isdir(repo_path):
        console.print(f"[red]Repo path not found: {repo_path}[/red]")
        sys.exit(1)

    mode = "baseline" if baseline else "dual-model"
    task_name = Path(repo_path).name
    logger.task_start(task_name, repo_path, mode)

    start_time = time.time()

    if baseline:
        from measurement.baseline_agent import run_baseline
        final_state = run_baseline(task_description, repo_path)
    else:
        graph = build_graph()
        initial_state: AgentState = {
            "task_description": task_description,
            "repo_path": repo_path,
            "codebase_map": "",
            "messages": [],
            "pending_tool_call": None,
            "last_tool_result": None,
            "patch_history": [],
            "test_results": [],
            "iteration_count": 0,
            "status": "running",
            "final_summary": None,
            "lm_token_usage": {"input": 0, "output": 0},
            "sm_token_usage": {"input": 0, "output": 0},
            "initial_route": "lm",
            "route_reason": "",
            "sm_attempted": False,
            "last_patch_author": "",
            "last_patch_success": False,
        }
        final_state = graph.invoke(initial_state, {"recursion_limit": 60})

    elapsed = time.time() - start_time

    lm_usage = final_state.get("lm_token_usage", {"input": 0, "output": 0})
    sm_usage = final_state.get("sm_token_usage", {"input": 0, "output": 0})
    test_results = final_state.get("test_results", [])
    last_test = test_results[-1] if test_results else {}
    success = (
        last_test.get("status") == "pass"
        or final_state.get("status") == "success"
    )

    return {
        "task":              task_name,
        "mode":              mode,
        "status":            final_state.get("status"),
        "success":           success,
        "final_summary":     final_state.get("final_summary"),
        "iterations":        final_state.get("iteration_count", 0),
        "patches_applied":   len(final_state.get("patch_history", [])),
        "lm_token_usage":    lm_usage,
        "sm_token_usage":    sm_usage,
        "cost":              _calc_cost(lm_usage, sm_usage),
        "wall_time_seconds": elapsed,
    }


def run_all_tasks():
    """
    Run all 3 tasks under BOTH dual-model and baseline modes, then print
    the full side-by-side comparison table.
    """
    from . import logger
    from measurement.report import print_full_comparison

    tasks_dir = Path(__file__).parent.parent / "tasks"

    # ── DUAL-MODEL pass ─────────────────────────────────────────────────────
    console.print()
    console.print(Rule("[bold bright_cyan]DUAL-MODEL  (LM + SM context tools)[/bold bright_cyan]",
                       style="bright_cyan"))
    dual_results = []
    for task_dir, fallback_desc in TASKS:
        task_md = tasks_dir / task_dir / "task.md"
        desc = task_md.read_text(encoding="utf-8").strip() if task_md.exists() else fallback_desc
        result = run_task(desc, str(tasks_dir / task_dir), baseline=False)
        dual_results.append(result)

    # ── BASELINE pass ────────────────────────────────────────────────────────
    console.print()
    console.print(Rule("[bold bright_yellow]BASELINE  (LM only — reads raw files)[/bold bright_yellow]",
                       style="bright_yellow"))
    baseline_results = []
    for task_dir, fallback_desc in TASKS:
        task_md = tasks_dir / task_dir / "task.md"
        desc = task_md.read_text(encoding="utf-8").strip() if task_md.exists() else fallback_desc
        result = run_task(desc, str(tasks_dir / task_dir), baseline=True)
        baseline_results.append(result)

    # ── Comparison ───────────────────────────────────────────────────────────
    console.print()
    console.print(Rule("[bold white]COMPARISON[/bold white]", style="white"))
    print_full_comparison(dual_results, baseline_results)


def main():
    parser = argparse.ArgumentParser(
        description="Dual-model coding agent",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python -m agent.main "Fix the discount bug" --repo ./tasks/task1_bug_fix
  python -m agent.main --task tasks/task1_bug_fix/task.md --repo ./tasks/task1_bug_fix
  python -m agent.main --run-all           # dual + baseline, then comparison
  python -m agent.main --baseline-only     # baseline only on all 3 tasks
        """,
    )
    parser.add_argument("task", nargs="?",  help="Task description string")
    parser.add_argument("--repo", "-r",      help="Path to repository", default=".")
    parser.add_argument("--task", "-t",      dest="task_file", help="Path to task.md file")
    parser.add_argument("--run-all",         action="store_true",
                        help="Run all 3 tasks with BOTH dual-model and baseline, then compare")
    parser.add_argument("--baseline-only",   action="store_true",
                        help="Run all 3 tasks with baseline (LM-only) agent")
    parser.add_argument("--dual-only",       action="store_true",
                        help="Run all 3 tasks with dual-model agent only (no baseline)")

    args = parser.parse_args()
    _validate_env()

    if args.run_all:
        run_all_tasks()

    elif args.baseline_only:
        from measurement.report import print_full_comparison
        tasks_dir = Path(__file__).parent.parent / "tasks"
        results = []
        for task_dir, fallback_desc in TASKS:
            task_md = tasks_dir / task_dir / "task.md"
            desc = task_md.read_text(encoding="utf-8").strip() if task_md.exists() else fallback_desc
            results.append(run_task(desc, str(tasks_dir / task_dir), baseline=True))
        print_full_comparison([], results)

    elif args.dual_only:
        from measurement.report import print_full_comparison
        tasks_dir = Path(__file__).parent.parent / "tasks"
        results = []
        for task_dir, fallback_desc in TASKS:
            task_md = tasks_dir / task_dir / "task.md"
            desc = task_md.read_text(encoding="utf-8").strip() if task_md.exists() else fallback_desc
            results.append(run_task(desc, str(tasks_dir / task_dir), baseline=False))
        print_full_comparison(results, [])

    else:
        task_description = args.task
        if args.task_file:
            task_description = Path(args.task_file).read_text(encoding="utf-8").strip()
        if not task_description:
            parser.error("Provide a task description or --task path/to/task.md")
        result = run_task(task_description, args.repo)
        console.print_json(json.dumps({
            k: v for k, v in result.items()
            if k not in ("lm_token_usage", "sm_token_usage")
        }, default=str))


if __name__ == "__main__":
    main()
