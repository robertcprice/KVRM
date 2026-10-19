# kvrm-core

kvrm-core is the Phase 1 KVRM substrate for bounded decisions over finite audited action spaces.

What it is:
- registry-constrained decision runtime
- abstention and fallback aware
- deterministic validation and execution
- JSON-serializable audit logs
- reusable core for future demos

What it is not:
- a domain demo
- an end-to-end LLM system
- a claim of formal verification
- a replacement for domain-specific safety engineering

Core runtime order:
1. load registry
2. normalize input features
3. generate selector candidates
4. calibrate confidence
5. abstain if below threshold
6. validate the same immutable feature snapshot against the strict registry
   `context_schema`, then validate the chosen action's parameters, support spec,
   and preconditions
7. execute deterministic action or safe fallback
8. emit audit record

Key modules:
- `registry.py` - registry loading, validation, digesting
- `selectors.py` - baseline selectors
- `calibration.py` - thresholding and rejection primitives
- `validation.py` - deterministic validation checks
- `execution.py` - deterministic execution interface
- `runtime.py` - orchestration
- `logging.py` - audit serialization
- `artifacts.py` - standard run artifacts

Quickstart:
```bash
# From the KVRM repo root:
pip install -e kvrm-core/ -e kvrm-bench/
python -m pytest tests/kvrm_core -q
```

Toy assets:
- `examples/toy_registry.json`
- `examples/toy_cases.jsonl`

These exist only to validate the foundation, not to serve as a flagship demo.

`KVRMRuntime` takes a private deep snapshot of the registry and one deep input-
feature snapshot for final validation. The standard `DeterministicValidator`
is evaluated against that registry snapshot and a copy of its precondition
mapping captured at construction. Execution receives a fresh copy of the
candidate whose action and parameters were validated. Schema,
validator, and executor exceptions are converted to non-executing results;
validation is never retried with fewer arguments after an exception.

Legacy validators whose `validate` method accepts only a candidate remain
supported through signature inspection. Because they cannot inspect features,
the runtime independently applies the snapshotted action, parameter, and support
contract before calling them. Feature-aware custom validators, custom
preconditions, and executors are part of the trusted computing base and must be
thread-safe. The caller must not mutate the original registry concurrently with
runtime construction or execution: digest checks detect persistent changes but
are not a lock and cannot prove the absence of transient/ABA mutation. An
executor failure result also cannot undo side effects an executor performed
before reporting or raising the failure.

## License

MIT — see [LICENSE](LICENSE).
