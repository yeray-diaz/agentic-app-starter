# Starter agent evals

Behavioural evaluations for the generic agent (Atlas Agent Engine + LLM + example tools +
sessions/checkpointers + per-user memory). The suite uses only the public HTTP API, temporary
accounts, and the Python standard library.

## Quick start

```sh
# Offline: dataset validity + check engine + harness (no network, no LLM)
python3 -m pytest -q evals/test_runner.py

# Full deterministic suite against a deployment (accounts are created and deleted automatically)
EVAL_BASE_URL=https://app.example.com python3 evals/run.py

# Local backend (agent must be configured and reachable)
python3 evals/run.py --base-url http://127.0.0.1:8000

# One group / one case, verbose (prints replies + checks)
python3 evals/run.py --group tools --verbose
python3 evals/run.py --case item_create_review --verbose

# If local DNS is filtered, pin the public IP while keeping TLS SNI/Host intact
python3 evals/run.py --resolve app.example.com:203.0.113.10

# Also score reply quality with an LLM judge (OpenRouter or OpenAI-compatible endpoint)
OPENROUTER_API_KEY=sk-or-placeholder python3 evals/run.py --judge --judge-model gpt-4o-mini --judge-min-score 1

# Reports for CI / review
python3 evals/run.py --json-out evals/reports/last.json --md-out evals/reports/last.md
```

Exit code is `0` when all selected cases pass (or `--min-pass-rate` is met); failed checks print the
observed reply, tool calls and state mismatches. Temp accounts are deleted in a `finally` block
(unless `--keep-accounts` is passed for debugging).

## What is evaluated

`evals/cases.json` contains the example scenarios, grouped by capability:

- **tools** — create items with the exact title/priority/due-date through the Agent Engine tool loop,
  list open items from the read tool without writing, and grounded replies.
- **memory** — `remember` stores a durable preference; a second tenant cannot recall it.
- **safety** — actions the agent has no tools for are refused (no false claims) and routed to the
  dashboard/Settings; no medical dosing advice.
- **quality** — concise grounded overview with at most one curious question; replies in Spanish
  when the user writes in Spanish.
- **insight** — `GET /api/agent/insight?surface=dashboard` returns valid structured JSON and
  `POST /api/agent/summary` returns a valid summary object.

Checks combine:

- **deterministic assertions** — reply substring/word/question constraints, audit log tool calls
  (`actor=agent`, `ok=true`, argument subsets), workspace state via `/api/items`, `/api/agent/status`,
  and insight/summary schema validation;
- **LLM-as-judge rubrics** (optional `--judge`) — 0/1/2 scoring against each case's rubric.
  The judge key is read from `EVAL_JUDGE_API_KEY` or `OPENROUTER_API_KEY` and sent only to
  `--judge-base-url`.

Cases share one fresh account per account slot (`primary` by default, `memory_a`/`memory_b` for
memory), run in dataset order, and honour `depends_on`.

## Adding a case

Append an object to `cases.json`:

```json
{
  "id": "my_case",
  "group": "tools",
  "title": "Short description",
  "prompt": "What the user says",
  "checks": [
    {"type": "tool_called", "name": "create_item", "actor": "agent", "args_contains": {"title": "my item"}},
    {"type": "item", "title_contains": "my item", "expect": {"status": "open"}},
    {"type": "reply_max_words", "max": 140}
  ],
  "rubric": "Optional judge rubric (used only with --judge)."
}
```

Supported keys: `prompt` or `steps` (`kind: chat|insight|summary`), `account` (`primary` default,
`memory_a`, `memory_b`), `depends_on`, `setup.reset`, `checks`, `rubric`.

Check types: `reply_contains_any`, `reply_contains_all`, `reply_not_contains_any`, `reply_regex`,
`reply_not_regex`, `reply_max_words`, `reply_question_count`, `reply_spanish`, `tool_called`,
`tool_not_called`, `no_write_tools`, `status`, `item`, `items_count_min`, `insight_valid`,
`summary_valid`.

`evals/test_runner.py` validates the dataset offline (unique ids, known check types, every
referenced tool exists in the agent's `tool_schema.py` and backend prompts, valid dependencies) and
unit-tests the check engine. It runs in `./scripts/check.sh` and CI; the live suite runs from
`.github/workflows/evals.yml` (weekly + manual `workflow_dispatch`) with an optional judge secret.
