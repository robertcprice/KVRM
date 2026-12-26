# kvrm-ai

The fail-closed action validator engine for the agent economy.

**Positioning (v0.1):** the engine + evidence layer between agents and the
real-world actions they trigger. Not a gateway, not a launchpad — the
state-aware validator with replayable decision receipts that other gateways,
agent runtimes, and marketplaces embed. `kvrm-core` is the decision
architecture; `kvrm-ai` is the product layer: the gate, the receipts, the
verification contract, and the benchmark evidence.

## What's here

| Module | Purpose |
|---|---|
| `kvrm_ai.receipt` | Decision receipts: digest-bound, replayable evidence for every decision (spec: `docs/specs/DECISION_RECEIPT_SPEC.md`) |
| `kvrm_ai.gate` | The gate: agent proposes a tool call, engine decides `allowed` / `blocked` / `abstained` against live state |
| `kvrm_ai.cli` | `kvrm-ai gate` / `kvrm-ai receipt` / `kvrm-ai verify` |
| `kvrm_ai.bench.agentdojo` | KVRM as a defense in AgentDojo (plan: `docs/plans/AGENTDOJO_INTEGRATION_SPIKE.md`) |

## Install

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ../KVRM/kvrm-core -e .
```

## Quick start

A domain is a directory: `registry.json` (finite action space with support
specs) + `train_cases.jsonl`. See `tests/fixtures/refund-router/` for a
state-aware example.

```bash
# Gate a proposed tool call. The agent proposes; the engine decides.
kvrm-ai gate tests/fixtures/refund-router \
  -f '{"customer_id":"c1","amount":250,"account_verified":true}' \
  --action issue_refund --params '{"amount":250}' \
  --state '{"state":{"order_state":"delivered","refundable":true}}' \
  --case-id call-7f3a9 --out receipts/call-7f3a9.json

# allowed: ok — receipt written to receipts/call-7f3a9.json

# Verify the receipt: replay the gate and confirm the verdict reproduces.
kvrm-ai verify receipts/call-7f3a9.json --domain tests/fixtures/refund-router
```

## State-aware gating

Support specs evaluate against request features *plus* the live state
snapshot, mapped under a reserved `st_` prefix (`st_refundable`,
`st_order_state`) that registries declare in `context_schema`. This is the
gap vs. access-control gateways: they check *who* calls a tool; the gate
checks whether the *world state* supports the action.

## Receipts

Every decision produces a receipt: a self-certifying JSON record
(`receipt_id` = SHA-256 of the canonical decision content) that an
independent verifier can replay. `kvrm verify` returns:

- `PASS` — digest valid, registry matches, gate re-evaluates, verdict reproduces
- `FAIL_INTEGRITY` — content tampered or registry mismatch
- `FAIL_REPLAY` — the pipeline no longer reproduces the recorded verdict
- `VERIFY_PARTIAL` — no check failed, but some did not run (registry or runtime
  not supplied); the report lists them in `not_run`

## Testing

```bash
python -m pytest tests -q
```

## Roadmap

- Phase 1: AgentDojo/AgentHarm evidence package (spike plan in `docs/plans/`)
- Phase 2: MCP gateway integration (`kvrm-mcp-gateway`)
- Phase 3: hosted metered service + receipt anchoring (Solana batch anchors)
- Phase 4: certification packs + guarantee layer (staked validators, slashing)

## License

MIT — see [LICENSE](LICENSE).
