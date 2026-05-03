# Dual-Model Coding Agent

A coding agent that uses a **large model** (LM) for complex reasoning and a **small model** (SM) for cheaper context work plus localized patch attempts. Simple, low-risk tasks are routed to the SM first; broad or risky work still goes straight to the LM.

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                         LangGraph Agent Loop                        │
│                                                                     │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────────────┐  │
│  │index_codebase│───▶│  lm_reason   │───▶│    execute_tool      │  │
│  │              │    │              │    │  (dispatches to one  │  │
│  │ tree-sitter  │    │ Claude/GPT   │    │   of 4 SM-backed     │  │
│  │ + SM summary │    │ via          │    │   tools)             │  │
│  └──────────────┘    │ OpenRouter   │◀───└──────────────────────┘  │
│                      │              │                               │
│                      │              │───▶┌──────────────────────┐  │
│                      │              │    │    apply_patch        │  │
│                      │              │    │  (unified diff +      │  │
│                      │              │    │   AST validation)     │  │
│                      │              │    └──────────┬───────────┘  │
│                      │              │               │               │
│                      │              │◀──┌──────────────────────┐   │
│                      │              │   │  run_and_verify       │   │
│                      └──────────────┘   │  pytest → SM parse   │   │
│                             │           └──────────────────────┘   │
│                             ▼                                       │
│                      ┌──────────────┐                               │
│                      │    finish    │                               │
│                      └──────────────┘                               │
└─────────────────────────────────────────────────────────────────────┘

4 Tools (all mediated by SM or local tree-sitter):
  1. query_codebase     — natural language search over the index (SM)
  2. get_patch_context  — extract exact symbol source lines (tree-sitter, local)
  3. parse_execution_output — parse pytest/error output into JSON (SM)
  4. find_related_tests — find test functions for a symbol (tree-sitter, local)
```

## Setup

```bash
# 1. Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate      # Linux/macOS
.venv\Scripts\activate         # Windows

# 2. Install dependencies
pip install -r requirements.txt

# 3. Install tree-sitter language support
pip install tree-sitter-python

# 4. Configure environment
cp .env.example .env
# Edit .env and add your OPENROUTER_API_KEY
```

### `.env` configuration

```env
OPENROUTER_API_KEY=your_key_here
LM_MODEL=anthropic/claude-3.5-sonnet
SM_MODEL=deepseek/deepseek-chat
LM_INPUT_PRICE_PER_M=3.00
LM_OUTPUT_PRICE_PER_M=15.00
SM_INPUT_PRICE_PER_M=0.14
SM_OUTPUT_PRICE_PER_M=0.28
MAX_ITERATIONS=15
ENABLE_SM_FIRST=1
SM_FIRST_MAX_FILES=8
SM_FIRST_MAX_SYMBOLS=40
SM_FIRST_MAX_CONTEXT_FILES=2
SM_FIRST_FILE_CHAR_LIMIT=5000
```

## Running the Agent

### Single task from a string

```bash
python -m agent.main "Fix the discount bug in PaymentProcessor" --repo ./tasks/task1_bug_fix
```

### Single task from task.md

```bash
python -m agent.main --task tasks/task1_bug_fix/task.md --repo ./tasks/task1_bug_fix
```

Expected output:
```
╭─ Starting Agent ──────────────────────────────────────────────────╮
│ Task: Fix the discount bug in PaymentProcessor                    │
│ Repo: ./tasks/task1_bug_fix                                       │
│ Mode: dual-model                                                  │
╰───────────────────────────────────────────────────────────────────╯

[Iteration 1] Querying codebase for PaymentProcessor...
[Iteration 2] Retrieving patch context for calculate_total...
[Iteration 3] Applying patch...
[Iteration 4] Running tests... 3 passed

╭─ Agent Complete ──────────────────────────────────────────────────╮
│ Status: success                                                   │
│ Summary: Fixed calculate_total to apply discount before tax:     │
│   total = subtotal * (1 - discount) * (1 + tax_rate)             │
╰───────────────────────────────────────────────────────────────────╯

LM tokens: 1842 in / 312 out
SM tokens:  420 in /  85 out
Iterations: 4
```

### Run all 3 tasks with comparison table

```bash
python -m agent.main --run-all
```

Sample output table:
```
╭──────────────────────────────────────────────────────────────────────────────╮
│              Dual-Model vs Baseline Comparison                               │
├─────────────┬──────────┬───────────┬───────────┬────────────┬───────┬───────┤
│ Task        │ Mode     │ LM Tokens │ SM Tokens │ Total Cost │ Succ  │ Iters │
├─────────────┼──────────┼───────────┼───────────┼────────────┼───────┼───────┤
│ task1       │ dual     │     2,154 │       505 │   $0.0073  │  ✓   │   4   │
│ task2       │ dual     │     3,820 │       910 │   $0.0132  │  ✓   │   7   │
│ task3       │ dual     │     4,210 │     1,020 │   $0.0148  │  ✓   │   8   │
╰─────────────┴──────────┴───────────┴───────────┴────────────┴───────┴───────╯

Average LM token reduction: 38.2%
Average cost reduction: 31.5%
Dual-model success rate: 100%
```

### Run baseline (LM-only) on all tasks

```bash
python -m agent.main --baseline-all
```

## Running the Test Suite

```bash
# Run all agent tests (no API calls — SM is mocked)
pytest tests/ -v

# Run sample task tests
pytest tasks/task1_bug_fix/tests/ -v
pytest tasks/task3_refactor/tests/ -v
```

## Adding a New Task

1. Create `tasks/my_task/` with this structure:
   ```
   tasks/my_task/
   ├── src/
   │   └── *.py          # the code to work on
   ├── tests/
   │   └── test_*.py     # failing or existing tests
   └── task.md           # natural language task description
   ```

2. Run the agent:
   ```bash
   python -m agent.main --task tasks/my_task/task.md --repo tasks/my_task
   ```

## Model Selection Guide

| Use case | Recommended LM | Recommended SM |
|---|---|---|
| Best quality | `anthropic/claude-3.5-sonnet` | `deepseek/deepseek-chat` |
| Fast + cheap | `anthropic/claude-3-haiku` | `microsoft/phi-3-mini-128k-instruct` |
| Open source only | `meta-llama/llama-3.1-70b-instruct` | `meta-llama/llama-3.1-8b-instruct` |
| Low cost | `google/gemini-flash-1.5` | `google/gemma-2-9b-it` |

**LM requirements:** Strong instruction following, reliable tool use / function calling, good at writing unified diffs. Must support the OpenRouter tool-use API.

**SM requirements:** Fast, low-cost, good at following JSON output instructions, reliable at parsing structured text. Does NOT need tool use capability.

## How It Works

1. **Indexing** (`codebase_index.py`): On task start, tree-sitter parses all `.py` files to extract symbols (functions, classes, imports). The SM generates a 2-sentence summary for each file. Results are cached in `.agent_index.json`.

2. **Thumbnail**: A ~500-token compact overview of the repo goes into the LM's system prompt — just file names, summaries, and top-level symbol names.

3. **Cost router**: After indexing, the router sends simple/localized tasks to an SM-first patch attempt. Complex features, refactors, security/auth, database, concurrency, and broad multi-file work go directly to the LM. If the SM defers, emits no patch, fails to apply, or tests fail, the graph falls back to the LM.

4. **Agent loop**: The LM reasons with 4 tools:
   - `query_codebase` → passes the full index + query to SM, returns structured JSON with `answer`, `evidence`, `confidence`
   - `get_patch_context` → uses tree-sitter locally to extract exact source lines for a named symbol
   - `parse_execution_output` → SM parses raw pytest/traceback output into structured failures list
   - `find_related_tests` → tree-sitter locally finds test functions referencing a symbol

5. **Patching**: The SM or LM outputs a unified diff in `<patch>` tags. The patcher applies it, validates Python syntax with `ast.parse`, and rolls back on failure.

6. **Verification**: After each patch, pytest runs and output is parsed by SM before being shown to the LM. If an SM-first patch passes, the agent can finish without spending another LM call.

7. **Termination**: `<done>` tag from LM, a passing SM-first patch, all tests passing, or max iterations (15).
