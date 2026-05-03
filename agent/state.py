from typing import TypedDict, Optional


class AgentState(TypedDict):
    task_description: str
    repo_path: str
    codebase_map: str           # ~500 token thumbnail summary of the index
    messages: list              # LangChain message history for LM
    pending_tool_call: Optional[dict]
    last_tool_result: Optional[dict]
    patch_history: list         # Unified diffs applied so far
    test_results: list          # Digest of each test run
    iteration_count: int
    status: str                 # "running" | "success" | "failed" | "max_iter"
    final_summary: Optional[str]
    # Measurement fields — never sent to LM
    lm_token_usage: dict        # {"input": int, "output": int}
    sm_token_usage: dict        # {"input": int, "output": int}
    initial_route: str          # "sm_first" | "lm"
    route_reason: str
    sm_attempted: bool
    last_patch_author: str      # "sm" | "lm" | ""
    last_patch_success: bool
