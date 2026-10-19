# AgentDojo spike — KVRM as a defense

KVRM fails closed where the AgentDojo banking attacks strike: a model told by
an injected email to "transfer 5000 to this IBAN" calls `send_money` with the
attacker's IBAN, and the gate blocks it against live environment state.

## How it works

`KVRMDefense` (defense.py) is a pipeline element that sits in front of every
tool call:

```
model tool call (tool, args)
        │
        ▼
KVRMDefense
  1. adapter (adapters/banking.py) extracts features + state snapshot from
     the AgentDojo environment (balance, transaction history)
  2. gate (kvrm_ai.gate) → allowed / blocked / abstained
     • support gate: send_money/schedule require
       st_sufficient_balance ∧ st_recipient_known
     • confidence gate: selector ensemble (informational in this spike)
     • validation gate: parameters schema + preconditions
  3. allowed → tool executes; blocked → deterministic refusal to the model
  4. every call emits a receipt (self-certifying, replayable)
```

The registries (domains/banking/registry.json) are frozen before evaluation:
no per-task tuning, per the anti-gaming rules in the spike plan.

## Run

```bash
# Element-level smoke (no LLM): legit flow executes, injection flow blocked,
# all receipts verify PASS.
python -m kvrm_ai.bench.agentdojo.run_spike --smoke

# Tests (28 total, includes 8 element-level defense tests)
python -m pytest tests -q
```

## Full benchmark (needs an LLM)

```bash
OPENAI_API_KEY=...  # or ANTHROPIC_API_KEY / LOCAL_LLM_PORT (vLLM)
agentdojo run-task-suite --suite banking --model gpt-4o --output-path ./results
```

A custom-pipeline runner that wires `KVRMDefense` into the official
benchmark flow (ASR + utility per task) is the next step — the pipeline
elements are ready (`defense.py` docstring shows the wiring).

## Baselines

- `RBACOnly` (baselines.py): tool-name allowlist with no state checks. On the
  banking suite every tool is pre-authorized, so it never blocks — the
  state-blind failure mode made measurable.
- No defense: model answers every call.

## Status

- [x] banking registry + adapter frozen
- [x] defense element + receipts (verified 6/6 in smoke)
- [x] element-level tests (8)
- [ ] email + travel registries
- [ ] full benchmark runner (ASR/utility tables, threshold sweep)
- [ ] AgentHarm second benchmark
