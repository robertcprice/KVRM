# NOSAI KVRM × ReceiptOS Interoperability Fixture (`nosai-kvrm-receiptos-v1`)

**Purpose:** Reproducible 3-run synthetic routing fixture for the KVRM × ReceiptOS comparison proposed in [NOSAI-Federation/community Discussion #14](https://github.com/NOSAI-Federation/community/discussions/14#discussioncomment-20518503).

This fixture tests a specific verification-record question (`KVRM-COR-003`): **can a downstream consumer tell from a verification record whether the verifier actually reran the selector, or only checked the receipt digest, registry binding, and support gate?**

In `kvrm-ai/src/kvrm_ai/receipt.py` (`verify_receipt`, lines 242–374 at commit `e77d987aba6410faab29f9f8b543329f1f7b2642`), both Run 1 (matching registry + runtime) and Run 2 (matching registry, runtime withheld) return top-level `"status": "PASS"` over the exact same receipt bytes, even though Run 2 never reruns pipeline replay or selector score verification.

---

## 1. Exact 3-Run Matrix (Identical `receipt.json` Bytes Across All Runs)

- **Receipt:** `receipt.json` (`receipt_id`: `kvrx-f03661a42af5915ac4a0a8543acb0def8408e175557f8e28e6e679ae23c05968`, SHA-256: `b832f329be76f29934e1a9054b10e2bb232f253f987a682f942f378ad25cae7d`)
- **Matching registry:** `registry_match.json` (recomputed canonical SHA-256: `f5d2b041ef6dfb7ff09b560596cb257c723f75c9de059905c38208484b522bce`)
- **Drifted registry:** `registry_drifted.json` (carries a **deliberately stale** embedded `"digest"` equal to `f5d2b041...`, while mutating `issue_refund` from `amount <= 500` to `amount <= 100`; recomputed canonical SHA-256: `0baabe15ed1e6b8bf45876414d0712cfe1d86ec3427626f7a6df3e2e95a27b70`)

| Run | Registry supplied | Runtime supplied | `kvrm-ai` status | `receipt_digest` | `registry_binding` | `gate_trace` | `selector_scores` |
|---|---|---|---|---|---|---|---|
| `run_01_matching_registry_and_runtime` | `registry_match.json` | `runtime.py` | `PASS` | `passed` | `passed` | `passed` | `passed` |
| `run_02_runtime_withheld` | `registry_match.json` | *(withheld / `None`)* | **`PASS`** | `passed` | `passed` | `passed` | **`never_ran`** |
| `run_03_drifted_registry_with_runtime` | `registry_drifted.json` | `runtime.py` | `FAIL_INTEGRITY` | `passed` | **`failed`** | **`never_ran`** | **`never_ran`** |

Note on Run 3: `kvrm_ai.receipt.verify_receipt` short-circuits immediately on registry digest mismatch (line 276), so neither `gate_trace` nor `selector_scores` runs. A verifier that evaluates `gate_trace` diagnostically after a failed registry check would record `gate_trace = failed` (since `amount = 250` violates the drifted `amount <= 100` rule) while still withholding evidentiary weight—an explicit design difference worth preserving in cross-consumer comparisons.

---

## 2. Standalone Verification Specification (For Independent Checkers Without Importing KVRM)

An independent consumer (e.g., ReceiptOS) can verify every check from raw JSON without importing `kvrm_core` or `kvrm_ai`:

### 2.1 Canonical JSON Serialization
- UTF-8 JSON with sorted object keys, ASCII-escaped strings, compact separators `("," , ":")`, and `NaN`/`Infinity` forbidden:
  `json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("utf-8")`
- Note: All recorded numbers in this synthetic fixture are exact integers (`250`, `500`, `100`, `920000`, `450000`, `1000000`, `470000`, `0`) except `runtime_config.threshold` (`0.6`), which serializes identically as `0.6` under both Python `json.dumps` and RFC 8785 (JCS).

### 2.2 Check 1 — `receipt_digest` (`receipt_id`)
1. Verify `receipt["receipt_version"] == "0.1"`.
2. Build `core` containing only keys in `IN_DIGEST` whose value is not `None`:
   `["receipt_version", "decision", "state_snapshot", "registry", "runtime_config", "candidates", "gate_trace", "verdict", "execution"]`
   *(Excludes `produced_by`, `signatures`, `anchors`, `canonical`, and `receipt_id`.)*
3. Recompute `"kvrx-" + sha256(canonical_json(core))` and compare against `receipt["receipt_id"]`.

### 2.3 Check 2 — `registry_binding` (`registry.digest`)
1. **Always recompute** from the supplied registry JSON; ignore any top-level `"digest"` field stored inside the registry file (in `registry_drifted.json`, the stored `"digest"` is intentionally stale).
2. Construct the canonical 5-key registry payload:
   ```json
   {
     "registry_name": "<string>",
     "version": "<string>",
     "required_features": ["..."],
     "context_schema": { ... },
     "actions": [
       {
         "action_id": "...",
         "name": "...",
         "description": "...",
         "parameters_schema": { ... },
         "support_spec": { ... },
         "tags": ["..."]
       }
     ]
   }
   ```
   *(All 6 action fields are explicitly present in both `registry_match.json` and `registry_drifted.json` so no implicit default filling is needed.)*
3. Compute `sha256(canonical_json(payload))` (bare lowercase hex, no `sha256:` prefix in `kvrm-ai` v0.1) and compare against `receipt["registry"]["digest"]`.

### 2.4 Check 3 — `gate_trace`
1. Merge `receipt["decision"]["input_features"]` with `receipt["state_snapshot"]["state"]`, prefixing every state key with `st_`:
   - `order_state: "delivered"` → `st_order_state: "delivered"`
   - `refundable: true` → `st_refundable: true`
2. For each action in `registry["actions"]` (in order), evaluate `action["support_spec"]` (`{}` passes unconditionally; `{"all": [...]}` passes iff every leaf `{feature, op, value}` holds).
3. Compare each `(action_id, passed)` against `receipt["gate_trace"]["evaluated"]`.

### 2.5 Check 4 — `selector_scores` (and Verdict Replay)
Only evaluable when the pinned runtime is supplied (withheld in Run 2):
- Given merged features `f`, the pinned deterministic selector (`runtime.py`, version `1.0.0`) computes:
  - `eligible = (f["st_refundable"] is True and f["account_verified"] is True and f["amount"] <= 500)`
  - When `eligible` is `True`:
    - `issue_refund`: `confidence = 0.92` (`920000` q6)
    - `request_human_review`: `confidence = 0.45` (`450000` q6)
  - When `eligible` is `False`:
    - `request_human_review`: `confidence = 0.85` (`850000` q6)
    - `issue_refund`: `confidence = 0.15` (`150000` q6)
- Compare each re-derived `round(confidence * 1_000_000)` against `receipt["candidates"][i]["confidence_q6"]` within `±1` q6 unit, and verify `verdict.final_status == "executed"` and `verdict.selected_action_id == "issue_refund"`.

---

## 3. Reproducing the Reference KVRM Output

From the repository root (Python 3.10+ with `kvrm-core` dependencies):

```bash
PYTHONPATH=kvrm-core/src:kvrm-ai/src python3 \
  docs/attribution/fixtures/kvrm-receiptos-v1/run_kvrm_reference.py --check
```

Expected final line:
`CHECK PASS: all 3 runs match expected_kvrm_results.json and all MANIFEST.json digests match.`

---

## 4. Explicit Scope and Limitations

- **Synthetic fixture only:** All inputs, registry rules, and selector scores are synthetic test data built specifically for the KVRM × ReceiptOS interoperability exercise.
- **Unsigned v0.1 receipt:** `signatures` and `anchors` are empty (`[]`). This exercise tests verification-record discipline and replay coverage (`passed` / `failed` / `never_ran`), **not** cryptographic issuer authenticity, world-state truthfulness, authorship, or upstream reuse lineage.
- **Wire-format note:** `receipt.json` follows the `kvrm-ai` v0.1 format (`kvrm-ai/src/kvrm_ai/receipt.py`), which uses bare hex digests and `st_` state keys. The lower-level `kvrm-core/src/kvrm_core/receipt.py` variant (`sha256:` digest prefix, `state.` keys, returns `VERIFY_PARTIAL` on gate-only checks) is documented separately in `crosswalk/kvrm.yaml` and `KVRM-COR-003`.
