"""Centralized Rich logger for the agent — clean, timestamped step-by-step output."""

import time
from rich.console import Console
from rich.rule import Rule
from rich.panel import Panel
from rich.text import Text

_console = Console(highlight=False)

# Icons for each event type (ASCII equivalents for Windows compatibility)
_ICONS = {
    "index":   "[INDEX]",
    "lm":      "[LM]",
    "tool":    "[TOOL]",
    "patch":   "[PATCH]",
    "test":    "[TEST]",
    "success": "[SUCCESS]",
    "fail":    "[FAIL]",
    "warn":    "[WARN]",
    "info":    "[INFO]",
    "start":   "[START]",
    "compare": "[COMPARE]",
}


def _ts() -> str:
    return time.strftime("%H:%M:%S")


def rule(title: str, style: str = "bright_blue"):
    _console.print(Rule(f"[bold {style}]{title}[/bold {style}]", style=style))


def task_start(task_name: str, repo_path: str, mode: str):
    _console.print()
    rule(f"{_ICONS['start']} {task_name}  [{mode.upper()}]")
    _console.print(f"  [dim]repo:[/dim] {repo_path}")
    _console.print(f"  [dim]mode:[/dim] [bold cyan]{mode}[/bold cyan]")
    _console.print()


def indexing(file_count: int):
    _console.print(f"[dim]{_ts()}[/dim]  {_ICONS['index']} [bold]Indexing[/bold]  scanning {file_count} Python file(s)…")


def index_done(symbol_count: int, file_count: int):
    _console.print(
        f"[dim]{_ts()}[/dim]  {_ICONS['index']} [bold]Index ready[/bold]  "
        f"[green]{symbol_count} symbols[/green] across [green]{file_count} file(s)[/green]"
    )


def lm_thinking(iteration: int, max_iter: int):
    _console.print(
        f"[dim]{_ts()}[/dim]  {_ICONS['lm']} [bold]LM reasoning[/bold]  "
        f"[yellow]iter {iteration}/{max_iter}[/yellow]"
    )


def route_decision(route: str, reason: str):
    label = "SM first" if route == "sm_first" else "LM"
    _console.print(
        f"[dim]{_ts()}[/dim]  {_ICONS['compare']} [bold]Cost route[/bold]  "
        f"[cyan]{label}[/cyan]  [dim]{reason[:100]}[/dim]"
    )


def sm_thinking():
    _console.print(
        f"[dim]{_ts()}[/dim]  {_ICONS['tool']} [bold]SM patch attempt[/bold]  "
        "[yellow]localized task[/yellow]"
    )


def sm_deferred(reason: str):
    _console.print(
        f"[dim]{_ts()}[/dim]  {_ICONS['warn']} [bold]SM deferred[/bold]  "
        f"[dim]{reason[:120]}[/dim]"
    )


def lm_tool_call(tool_name: str, key_arg: str = ""):
    detail = f"  [dim]({key_arg})[/dim]" if key_arg else ""
    _console.print(
        f"[dim]{_ts()}[/dim]  {_ICONS['lm']} [bold cyan] -> tool call:[/bold cyan] "
        f"[cyan]{tool_name}[/cyan]{detail}"
    )


def lm_patch():
    _console.print(
        f"[dim]{_ts()}[/dim]  {_ICONS['lm']} [bold magenta] -> writing patch[/bold magenta]"
    )


def lm_done(summary: str):
    short = summary[:120] + "…" if len(summary) > 120 else summary
    _console.print(
        f"[dim]{_ts()}[/dim]  {_ICONS['lm']} [bold green] -> done[/bold green]  [dim]{short}[/dim]"
    )


def lm_failed(reason: str):
    short = reason[:120] + "…" if len(reason) > 120 else reason
    _console.print(
        f"[dim]{_ts()}[/dim]  {_ICONS['lm']} [bold red] -> failed[/bold red]  [dim]{short}[/dim]"
    )


def lm_max_iter():
    _console.print(
        f"[dim]{_ts()}[/dim]  {_ICONS['warn']} [bold red]Max iterations reached[/bold red]"
    )


def tool_result(tool_name: str, answer_snippet: str = "", success: bool = True):
    icon = _ICONS["tool"]
    color = "green" if success else "red"
    mark = "[PASS]" if success else "[FAIL]"
    detail = f"  [dim]{answer_snippet[:100]}[/dim]" if answer_snippet else ""
    _console.print(
        f"[dim]{_ts()}[/dim]  {icon} [bold]Tool result[/bold] "
        f"[{color}]{mark} {tool_name}[/{color}]{detail}"
    )


def patch_applying(files: list[str]):
    names = ", ".join(files) if files else "…"
    _console.print(
        f"[dim]{_ts()}[/dim]  {_ICONS['patch']} [bold]Applying patch[/bold]  [dim]{names}[/dim]"
    )


def patch_result(success: bool, files: list[str], error: str = ""):
    if success:
        names = ", ".join(files)
        _console.print(
            f"[dim]{_ts()}[/dim]  {_ICONS['patch']} [green]Patch applied[/green]  "
            f"[dim]{names}[/dim]"
        )
    else:
        _console.print(
            f"[dim]{_ts()}[/dim]  {_ICONS['patch']} [red]Patch failed[/red]  "
            f"[dim]{error[:120]}[/dim]"
        )


def test_running():
    _console.print(
        f"[dim]{_ts()}[/dim]  {_ICONS['test']} [bold]Running tests[/bold]…"
    )


def test_result(status: str, passed: int, failed: int, total: int):
    if status == "pass" or failed == 0:
        color, icon = "green", _ICONS["success"]
    else:
        color, icon = "red", _ICONS["fail"]
    _console.print(
        f"[dim]{_ts()}[/dim]  {icon} [bold]Tests:[/bold] "
        f"[{color}]{passed}/{total} passed[/{color}]"
        + (f"  [red]{failed} failed[/red]" if failed > 0 else "")
    )


def task_summary(
    mode: str,
    status: str,
    iterations: int,
    lm_in: int, lm_out: int,
    sm_in: int, sm_out: int,
    cost: float,
    elapsed: float,
):
    ok = status == "success"
    border = "green" if ok else "red"
    status_str = f"[{'green' if ok else 'red'}]{status}[/{'green' if ok else 'red'}]"
    _console.print(Panel(
        f"  Status : {status_str}\n"
        f"  Iters  : {iterations}\n"
        f"  LM     : {lm_in:,} in  /  {lm_out:,} out  tokens\n"
        f"  SM     : {sm_in:,} in  /  {sm_out:,} out  tokens\n"
        f"  Cost   : [yellow]${cost:.4f}[/yellow]\n"
        f"  Time   : {elapsed:.1f}s",
        title=f"[bold]{mode.upper()} summary[/bold]",
        border_style=border,
        expand=False,
    ))
    _console.print()
