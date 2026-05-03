"""Rich comparison table — dual-model vs baseline, side by side."""

import os
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.text import Text
from rich import box

console = Console(highlight=False)


def _tok(usage: dict) -> int:
    return usage.get("input", 0) + usage.get("output", 0)


def _cost(r: dict) -> float:
    return r.get("cost", 0.0)


def _pct(a: float, b: float) -> str:
    """Percentage change from b to a (positive = reduction)."""
    if b == 0:
        return "—"
    pct = (b - a) / b * 100
    color = "green" if pct > 0 else "red"
    sign = "▼" if pct > 0 else "▲"
    return f"[{color}]{sign}{abs(pct):.1f}%[/{color}]"


def print_full_comparison(dual_results: list[dict], baseline_results: list[dict]):
    """
    Print a full Rich comparison of dual-model vs baseline results.
    Either list may be empty (single-mode run).
    """
    # ── Main table ────────────────────────────────────────────────────────────
    table = Table(
        title="[bold white]Dual-Model vs Baseline — Token & Cost Comparison[/bold white]",
        box=box.ROUNDED,
        show_lines=True,
        header_style="bold bright_white on grey23",
        border_style="bright_blue",
    )
    table.add_column("Task",         style="cyan",    no_wrap=True, min_width=16)
    table.add_column("Mode",         style="magenta", no_wrap=True)
    table.add_column("LM tokens",    justify="right")
    table.add_column("SM tokens",    justify="right")
    table.add_column("Total tokens", justify="right")
    table.add_column("Cost (USD)",   justify="right", style="yellow")
    table.add_column("Success",      justify="center")
    table.add_column("Iters",        justify="right")
    table.add_column("Time (s)",     justify="right")

    TASK_LABELS = {
        "task1_bug_fix":   "Bug Fix",
        "task2_feature":   "Feature",
        "task3_refactor":  "Refactor",
    }

    def _row(r: dict, mode_label: str, mode_color: str):
        lm_tok  = _tok(r.get("lm_token_usage", {}))
        sm_tok  = _tok(r.get("sm_token_usage", {}))
        success = r.get("success", False)
        suc_str = "[green]✓  pass[/green]" if success else "[red]✗  fail[/red]"
        table.add_row(
            TASK_LABELS.get(r.get("task", ""), r.get("task", "?")),
            f"[{mode_color}]{mode_label}[/{mode_color}]",
            f"{lm_tok:,}",
            f"{sm_tok:,}",
            f"{lm_tok + sm_tok:,}",
            f"${_cost(r):.4f}",
            suc_str,
            str(r.get("iterations", "?")),
            f"{r.get('wall_time_seconds', 0):.1f}",
        )

    # Interleave dual / baseline rows grouped by task
    task_names = []
    for r in dual_results:
        if r["task"] not in task_names:
            task_names.append(r["task"])
    for r in baseline_results:
        if r["task"] not in task_names:
            task_names.append(r["task"])

    dual_by_task     = {r["task"]: r for r in dual_results}
    baseline_by_task = {r["task"]: r for r in baseline_results}

    for task in task_names:
        if task in dual_by_task:
            _row(dual_by_task[task], "dual-model", "bright_cyan")
        if task in baseline_by_task:
            _row(baseline_by_task[task], "baseline",   "bright_yellow")

    console.print(table)

    # ── Delta table (only when both modes ran) ───────────────────────────────
    shared = [t for t in task_names if t in dual_by_task and t in baseline_by_task]
    if shared:
        delta = Table(
            title="[bold white]Token & Cost Delta  (dual vs baseline)[/bold white]",
            box=box.SIMPLE_HEAVY,
            show_lines=False,
            header_style="bold bright_white on grey23",
            border_style="white",
        )
        delta.add_column("Task",           style="cyan",  no_wrap=True, min_width=16)
        delta.add_column("LM Δ",           justify="right")
        delta.add_column("Total tok Δ",    justify="right")
        delta.add_column("Cost Δ",         justify="right")
        delta.add_column("LM reduction",   justify="right")
        delta.add_column("Cost reduction", justify="right")

        lm_pcts, cost_pcts = [], []
        for task in shared:
            d  = dual_by_task[task]
            b  = baseline_by_task[task]
            d_lm  = _tok(d.get("lm_token_usage", {}))
            b_lm  = _tok(b.get("lm_token_usage", {}))
            d_tot = _tok(d.get("lm_token_usage", {})) + _tok(d.get("sm_token_usage", {}))
            b_tot = _tok(b.get("lm_token_usage", {})) + _tok(b.get("sm_token_usage", {}))
            d_c   = _cost(d)
            b_c   = _cost(b)

            lm_p   = _pct(d_lm, b_lm)
            cost_p = _pct(d_c, b_c)

            if b_lm  > 0: lm_pcts.append((b_lm  - d_lm)  / b_lm  * 100)
            if b_c   > 0: cost_pcts.append((b_c  - d_c)  / b_c   * 100)

            def _delta_str(d_val, b_val, fmt=","):
                diff = d_val - b_val
                col  = "green" if diff < 0 else "red"
                sign = "+" if diff > 0 else ""
                return f"[{col}]{sign}{diff:{fmt}}[/{col}]"

            delta.add_row(
                TASK_LABELS.get(task, task),
                _delta_str(d_lm,  b_lm),
                _delta_str(d_tot, b_tot),
                f"[{'green' if d_c < b_c else 'red'}]{'−' if d_c < b_c else '+'}${abs(d_c - b_c):.4f}[/{'green' if d_c < b_c else 'red'}]",
                lm_p,
                cost_p,
            )

        console.print()
        console.print(delta)

        # ── Summary stats ─────────────────────────────────────────────────────
        dual_success = sum(1 for t in shared if dual_by_task[t].get("success")) / len(shared) * 100
        base_success = sum(1 for t in shared if baseline_by_task[t].get("success")) / len(shared) * 100
        avg_lm_red   = sum(lm_pcts)   / len(lm_pcts)   if lm_pcts   else 0.0
        avg_cost_red = sum(cost_pcts) / len(cost_pcts) if cost_pcts else 0.0

        console.print(Panel(
            f"  [bold]Avg LM token reduction :[/bold]  "
            f"[{'green' if avg_lm_red > 0 else 'red'}]{'▼' if avg_lm_red > 0 else '▲'}"
            f"{abs(avg_lm_red):.1f}%[/{'green' if avg_lm_red > 0 else 'red'}]\n"
            f"  [bold]Avg cost reduction     :[/bold]  "
            f"[{'green' if avg_cost_red > 0 else 'red'}]{'▼' if avg_cost_red > 0 else '▲'}"
            f"{abs(avg_cost_red):.1f}%[/{'green' if avg_cost_red > 0 else 'red'}]\n"
            f"  [bold]Dual-model success     :[/bold]  "
            f"[{'green' if dual_success == 100 else 'yellow'}]{dual_success:.0f}%[/{'green' if dual_success == 100 else 'yellow'}]\n"
            f"  [bold]Baseline success       :[/bold]  "
            f"[{'green' if base_success == 100 else 'yellow'}]{base_success:.0f}%[/{'green' if base_success == 100 else 'yellow'}]",
            title="[bold white]Overall Summary[/bold white]",
            border_style="bright_blue",
            expand=False,
        ))

    elif dual_results:
        dual_suc = sum(1 for r in dual_results if r.get("success")) / len(dual_results) * 100
        total_cost = sum(_cost(r) for r in dual_results)
        console.print(Panel(
            f"  Mode           : [bright_cyan]dual-model[/bright_cyan]\n"
            f"  Tasks run      : {len(dual_results)}\n"
            f"  Success rate   : [{'green' if dual_suc == 100 else 'yellow'}]{dual_suc:.0f}%[/{'green' if dual_suc == 100 else 'yellow'}]\n"
            f"  Total cost     : [yellow]${total_cost:.4f}[/yellow]",
            title="[bold white]Summary[/bold white]",
            border_style="bright_cyan",
            expand=False,
        ))

    elif baseline_results:
        base_suc = sum(1 for r in baseline_results if r.get("success")) / len(baseline_results) * 100
        total_cost = sum(_cost(r) for r in baseline_results)
        console.print(Panel(
            f"  Mode           : [bright_yellow]baseline[/bright_yellow]\n"
            f"  Tasks run      : {len(baseline_results)}\n"
            f"  Success rate   : [{'green' if base_suc == 100 else 'yellow'}]{base_suc:.0f}%[/{'green' if base_suc == 100 else 'yellow'}]\n"
            f"  Total cost     : [yellow]${total_cost:.4f}[/yellow]",
            title="[bold white]Summary[/bold white]",
            border_style="bright_yellow",
            expand=False,
        ))


# Keep old name working for any imports that used it
def print_report(results: list[dict]):
    dual = [r for r in results if r.get("mode", "dual") == "dual" or "mode" not in r]
    base = [r for r in results if r.get("mode") == "baseline"]
    print_full_comparison(dual, base)
