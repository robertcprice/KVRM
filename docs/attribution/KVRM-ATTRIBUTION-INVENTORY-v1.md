# KVRM Attribution Inventory, Version 1

**Status:** Self-declared review draft (`v1`), prepared `2026-12-18`.  
**Scope:** Tracked public repository [`robertcprice/KVRM`](https://github.com/robertcprice/KVRM) at commit [`5765ec5342fbbf9378c18cbb2f00e669afbbe5e6`](https://github.com/robertcprice/KVRM/tree/5765ec5342fbbf9378c18cbb2f00e669afbbe5e6) (excluding gitignored local experimental directories), plus public GitHub PR/release records and the merged NOSAI vocabulary crosswalk at [`88aa8e634f9c046320ed5b16ee0752c65334ba47`](https://github.com/NOSAI-Federation/agent-governance-vocabulary/commit/88aa8e634f9c046320ed5b16ee0752c65334ba47).  
**Companion machine-readable record:** [`KVRM-ATTRIBUTION-INVENTORY-v1.json`](./KVRM-ATTRIBUTION-INVENTORY-v1.json).  
**Supersedes:** `null` (first version; future corrections will publish a new version superseding `v1` rather than mutating historical records in place).

> **What this inventory establishes:** What the KVRM maintainer declares the repository builds on, who contributed recorded commits/reviews in public platform history, which artifacts and pinned hashes exist at `5765ec5342fbbf9378c18cbb2f00e669afbbe5e6`, and which provenance boundaries cannot be established.  
> **What this inventory does not establish:** Completeness, independent third-party verification, priority, authorship beyond cited platform records, licensing compliance of downstream users, or NOSAI Federation endorsement.

---

## 1. Scope, Pinned Snapshots, and Method

### 1.1 Pinned Repositories and Artifacts

| Artifact / Repository | Pinned Reference | SHA-256 (exact file bytes) | Notes |
|---|---|---|---|
| `robertcprice/KVRM` (`main` scope of this inventory) | [`5765ec5342fbbf9378c18cbb2f00e669afbbe5e6`](https://github.com/robertcprice/KVRM/tree/5765ec5342fbbf9378c18cbb2f00e669afbbe5e6) | — | Public MIT repository; verified `2026-12-18` |
| `robertcprice/KVRM` (`v0.1.0` historical release tag) | [`ae6888ed67ad0b0237583b9261b951999a3932a8`](https://github.com/robertcprice/KVRM/releases/tag/v0.1.0) | `5a48b7dcfe73f666fb7773f90c3c7b9e1a423634ee4112b772ca85ba4e8e390c` (`KVRM-paper-v0.1.0.pdf`, 315,314 bytes) | Immutable historical release covering the 9-domain / 610-case snapshot prior to `7f56fa36` |
| Flagship working manuscript draft (12 domains / 682 cases) | [`docs/papers/KVRM_FLAGSHIP_PAPER_DRAFT.md`](https://github.com/robertcprice/KVRM/blob/5765ec5342fbbf9378c18cbb2f00e669afbbe5e6/docs/papers/KVRM_FLAGSHIP_PAPER_DRAFT.md) | `5d4b8c589356b6dd0d8ce597777d54fefb99e18ae0000168e2ab7ffd8b85acc5` | Updated in [`7f56fa36268c9278279ee839c90cd0297e07a5b9`](https://github.com/robertcprice/KVRM/commit/7f56fa36268c9278279ee839c90cd0297e07a5b9); compiled 18-page PDF (`317,567` bytes) has SHA-256 `18163fab271787f6b87b97d5ab64aa4581b3bbd583c347f5a10fc8f72e308fa4` |
| Decision Receipt Specification v0.1 | [`docs/specs/DECISION_RECEIPT_SPEC.md`](https://github.com/robertcprice/KVRM/blob/5765ec5342fbbf9378c18cbb2f00e669afbbe5e6/docs/specs/DECISION_RECEIPT_SPEC.md) | `f06f7f32abd7a892e74f8104b603313719e84546a6359939fd30baf61995c523` | MIT (code) / CC-BY-4.0 (spec); published in [`a4b5017a4446e7d046462a8aa92881d7a5c19254`](https://github.com/robertcprice/KVRM/commit/a4b5017a4446e7d046462a8aa92881d7a5c19254) |
| Committed receipt vectors (`kvrm-ai/receipts/`) | `supported.json`, `blocked.json`, `gate-allowed.json`, `gate-blocked.json` at `5765ec5342fbbf9378c18cbb2f00e669afbbe5e6` | `2d6e5b9bb462b3ee168cd6423945c9468d0e1d657bd3a2082a5fc1bfacfa55af` / `7495adf5f8d78adc103842f5cdac42becac88d86a5ef424b35fe01ed078ee4db` / `05f429d71754eb09edb1477382b7fe8c4047979396e4263145c17440f96e7388` / `2be096bd48fd08736ce74dae16af480a70846740b7caabc86eb4162ae44552d7` | Regenerated from `kvrm-ai/tests/fixtures/refund-router` in `5765ec53` |
| Pinned dependency lockfile | [`requirements-lock.txt`](https://github.com/robertcprice/KVRM/blob/5765ec5342fbbf9378c18cbb2f00e669afbbe5e6/requirements-lock.txt) | `5723135f17fcf7ef9e5a0a4108df224e9c1d0aa6ba66c63f6bc9b2fb93f75a1c` | Python dependency snapshot |
| Bibliography | [`docs/papers/kvrm_refs.bib`](https://github.com/robertcprice/KVRM/blob/5765ec5342fbbf9378c18cbb2f00e669afbbe5e6/docs/papers/kvrm_refs.bib) | `68ff5c3116b59744ae9ef12934f7fae9a137b6db76097c58a4cd93386871bd12` | 11 cited academic references |
| NOSAI crosswalk (`crosswalk/kvrm.yaml`) | [`NOSAI-Federation/agent-governance-vocabulary@88aa8e634f9c046320ed5b16ee0752c65334ba47`](https://github.com/NOSAI-Federation/agent-governance-vocabulary/commit/88aa8e634f9c046320ed5b16ee0752c65334ba47) | — | Apache-2.0 crosswalk file ([PR #210](https://github.com/NOSAI-Federation/agent-governance-vocabulary/pull/210)) |

### 1.2 Method and AI-Assistance Disclosure

This inventory was compiled on `2026-12-18` by inspecting git history (`git log`, `git shortlog`), GitHub PR and release records, `pyproject.toml` files, `requirements-lock.txt`, `docs/papers/kvrm_refs.bib`, `docs/specs/DECISION_RECEIPT_SPEC.md`, and `kvrm-core`/`kvrm-ai` receipt source files. Drafting and SHA-256 computation were AI-assisted under Robert Price's review; independent third-party review has **not** yet occurred (`external_reviews: []`).

**Record counts overlap and are not proportions.** The companion JSON contains 33 records spanning human contributors (2), external reviews (1), software libraries (7), external evaluated baselines (1), referenced standards (5), cited academic prior art (11), recorded corrections (3), and explicit unestablished boundaries (3). Counts must not be read as a share of original versus inherited work.

---

## 2. Recorded Human Contributors and External Reviews

| ID | Contributor | Entity | Role(s) | Pinned Evidence | What it establishes / does not establish |
|---|---|---|---|---|---|
| `KVRM-CON-001` | Robert Price (`@robertcprice`) | individual | `original_design`, `implementation`, `source_author` | 23 commits on `robertcprice/KVRM` through [`5765ec5342fbbf9378c18cbb2f00e669afbbe5e6`](https://github.com/robertcprice/KVRM/commits/5765ec5342fbbf9378c18cbb2f00e669afbbe5e6) | Establishes primary repository authorship and maintenance in git history; does not separate human-written from AI-assisted lines (see §6). |
| `KVRM-CON-002` | Muntaser Syed (`@jemsbhai`) | individual | `implementation`, `validation`, `formalization` | [PR #1](https://github.com/robertcprice/KVRM/pull/1), commit [`05262b44c0c82f360143e3fb073140a9db6de3ec`](https://github.com/robertcprice/KVRM/commit/05262b44c0c82f360143e3fb073140a9db6de3ec) merged in [`85fe4dc8a4f5a7010dd19f98bd8a934554fb8663`](https://github.com/robertcprice/KVRM/commit/85fe4dc8a4f5a7010dd19f98bd8a934554fb8663) (`2026-06-19`) | Establishes authorship of Z3 SMT registry verification (`kvrm-core/src/kvrm_core/verify.py`, 546 lines), `kvrm verify` CLI wiring, optional `[verify]` extra, and 13-case test suite (`tests/kvrm_core/test_verify.py`). Does not imply co-authorship of the June 11 solo manuscript `KVRM_FLAGSHIP_PAPER_DRAFT.md`. |
| `KVRM-REV-001` | Tymofii Pidlisnyi (`@aeoess`) | individual | `validation`, `bug_reporting` | [NOSAI PR #210](https://github.com/NOSAI-Federation/agent-governance-vocabulary/pull/210) review comments (`2026-10-19` to `2026-10-26`), merged in [`88aa8e634f9c046320ed5b16ee0752c65334ba47`](https://github.com/NOSAI-Federation/agent-governance-vocabulary/commit/88aa8e634f9c046320ed5b16ee0752c65334ba47) | Independently ran `kvrm-ai verify --domain tests/fixtures/refund-router` against `a4b5017a`, caught stale `registry.digest` (`591a5bf0...`) in `kvrm-ai/receipts/*.json` (prompting fix commit `5765ec53`), caught stale `KvrmMcpGateway.check_tool_call` citation (`gate_mcp_call`), and caught `"attested"` vs. `"recorded"` wording relative to `DECISION_RECEIPT_SPEC.md` §8. Establishes a crosswalk and vector review; does **not** constitute a full codebase audit or NOSAI endorsement. |

---

## 3. Open-Source Libraries and External Evaluated Models

These are standard upstream dependencies declared in `pyproject.toml` and `requirements-lock.txt`, or external models evaluated strictly as comparison baselines. Dependency usage is recorded separately from architectural design lineage.

| ID | Dependency / Model | Pinned Version / Spec | License | Role in KVRM |
|---|---|---|---|---|
| `KVRM-LIB-001` | `pydantic` (`pydantic_core`) | `2.13.4` (`requirements-lock.txt`), `>=2.0` (`kvrm-core`, `kvrm-ai`) | MIT | Typed schema validation (`RegistrySpec`, `ActionSpec`, `AuditRecord`). |
| `KVRM-LIB-002` | `scikit-learn` + `joblib` | `1.9.0` / `1.5.3` (`requirements-lock.txt`) | BSD-3-Clause | Optional compact learned selector (1 of KVRM's hybrid evidence sources) and `.joblib` artifact serialization. KVRM's deterministic support gate and receipt verifier do not depend on `scikit-learn`. |
| `KVRM-LIB-003` | `numpy` + `scipy` | `2.4.6` / `1.17.1` (`requirements-lock.txt`) | BSD-3-Clause | Numeric array operations and statistical benchmark routines. |
| `KVRM-LIB-004` | `z3-solver` | `>=4.12` (`kvrm-core[verify]`, optional extra) | MIT | SMT solver backing `kvrm-core/src/kvrm_core/verify.py` (contributed in PR #1). |
| `KVRM-LIB-005` | `shap` | `0.52.0` (`requirements-lock.txt`, `kvrm-bench`) | MIT | Compact selector interpretability analysis in benchmark suite. |
| `KVRM-LIB-006` | `fastapi`, `uvicorn`, `click`, `httpx`, `mcp` | `0.136.3`, `0.49.0`, `8.4.1`, `0.28.1` (`requirements-lock.txt`), `mcp` (`kvrm-ai[gateway]`) | MIT / BSD-3-Clause | HTTP service (`kvrm-server`), CLI (`kvrm-ai[cli]`), and optional MCP gateway adapter (`kvrm-ai[gateway]`). |
| `KVRM-LIB-007` | `pytest` | `9.0.3` (`requirements-lock.txt`) | MIT | Automated test suite runner. |
| `KVRM-EXT-001` | Ollama + `gemma4:e2b` and `qwen3.5:0.8b` | Local Ollama tags evaluated on 8-domain subset (586 cases); exact digest unrecorded at evaluation time (`revision_status: unpinned_runtime_tag`) | External model licenses (not redistributed) | Evaluated strictly as external small-model structured-output baselines in `KVRM_FLAGSHIP_PAPER_DRAFT.md`; weights are neither bundled nor derived from. |

---

## 4. Standards and External Specifications Referenced

| ID | Standard / Specification | Relationship | Exact Boundary (What KVRM does / does not claim) |
|---|---|---|---|
| `KVRM-STD-001` | RFC 8785 (JSON Canonicalization Scheme, JCS) | `referenced` (partial alignment, not full conformance) | Cited in `DECISION_RECEIPT_SPEC.md` §5 as the cross-language float-serialization target for recorded inputs. Current Python implementations (`kvrm-core/src/kvrm_core/receipt.py` line 78; `kvrm-ai/src/kvrm_ai/receipt.py` line 66) use `json.dumps(..., sort_keys=True, ensure_ascii=True, separators=(",", ":"))` (`implementation-defined` in `crosswalk/kvrm.yaml`), **not** a full RFC 8785 serializer. |
| `KVRM-STD-002` | FIPS 180-4 (SHA-256) | `implemented_via_stdlib` (`hashlib.sha256`) | Used for `receipt_id` (`kvrx-<sha256>`), `registry.digest`, `runtime_config.config_digest`, and `execution.output_hash`. Provides tamper-evident content addressing only—**not** cryptographic authenticity. |
| `KVRM-STD-003` | ISO 8601 / RFC 3339 | `implemented_via_stdlib` | UTC timestamps (`decision.requested_at`, `state_snapshot.fetched_at`). Self-reported clock values; no external timestamp authority or chain anchor is active in v0.1 (`anchors: []`). |
| `KVRM-STD-004` | NOSAI `agent-governance-vocabulary` v0.2.0 | `mapped_via_crosswalk` ([PR #210](https://github.com/NOSAI-Federation/agent-governance-vocabulary/pull/210)) | `crosswalk/kvrm.yaml` maps KVRM onto v0.2.0 (`1 partial`, `1 structural`, `1 false_analog`, remaining `no_mapping`). Mapping records overlap and non-overlap; no certification or adoption is claimed. |
| `KVRM-STD-005` | Citation File Format (CFF) 1.2.0 | `implemented` (`CITATION.cff`) | Machine-readable citation metadata format. |

---

## 5. Academic Prior Art Cited in `docs/papers/kvrm_refs.bib`

All 11 entries are verified in [`docs/papers/kvrm_refs.bib`](https://github.com/robertcprice/KVRM/blob/5765ec5342fbbf9378c18cbb2f00e669afbbe5e6/docs/papers/kvrm_refs.bib) (`sha256:68ff5c3116b59744ae9ef12934f7fae9a137b6db76097c58a4cd93386871bd12`) and cited in `KVRM_FLAGSHIP_PAPER_DRAFT.md` §1 (Related Work). These represent conceptual prior art and contrast points, not code reuse.

| ID | BibTeX Key | Citation | Role in Manuscript |
|---|---|---|---|
| `KVRM-PA-001` | `meyer1992designbycontract` | Meyer (1992), *Applying "Design by Contract"*, IEEE Computer 25(10):40–51 | Conceptual lineage for explicit precondition/support contracts at execution boundaries. |
| `KVRM-PA-002` | `bartocci2018specification` | Bartocci et al. (2018), *Specification-Based Monitoring of Cyber-Physical Systems*, Lectures on Runtime Verification, pp. 135–175 | Conceptual lineage for runtime specification monitoring. |
| `KVRM-PA-003` | `hendrycks2017baseline` | Hendrycks & Gimpel (2017), *A Baseline for Detecting Misclassified and Out-of-Distribution Examples in Neural Networks*, ICLR 2017 | Contrasted prior art (statistical OOD detection vs. explicit support envelopes). |
| `KVRM-PA-004` | `liang2018odin` | Liang, Li & Srikant (2018), *Enhancing The Reliability of Out-of-distribution Image Detection in Neural Networks*, ICLR 2018 | Contrasted prior art (OOD detection). |
| `KVRM-PA-005` | `ren2019likelihood` | Ren et al. (2019), *Likelihood Ratios for Out-of-Distribution Detection*, NeurIPS 2019 | Contrasted prior art (OOD detection). |
| `KVRM-PA-006` | `lewis2020rag` | Lewis et al. (2020), *Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks*, NeurIPS 2020 | Contrasted prior art (retrieval used as bounded evidence source rather than open-ended generation). |
| `KVRM-PA-007` | `scholak2021picard` | Scholak, Schucher & Bahdanau (2021), *PICARD: Parsing Incrementally for Constrained Auto-Regressive Decoding from Language Models*, EMNLP 2021 | Contrasted prior art (syntactic constrained decoding vs. executable action-registry contracts). |
| `KVRM-PA-008` | `rebedea2023nemoguardrails` | Rebedea et al. (2023), *NeMo Guardrails: A Toolkit for Controllable and Safe LLM Applications with Programmable Rails*, arXiv:2310.10501 | Contrasted prior art (programmable conversational guardrails vs. deterministic finite-action boundaries). |
| `KVRM-PA-009` | `schick2023toolformer` | Schick et al. (2023), *Toolformer: Language Models Can Teach Themselves to Use Tools*, NeurIPS 2023 (arXiv:2302.04761) | Contrasted prior art (agentic tool use). |
| `KVRM-PA-010` | `yao2023react` | Yao et al. (2023), *ReAct: Synergizing Reasoning and Acting in Language Models*, ICLR 2023 (arXiv:2210.03629) | Contrasted prior art (agentic tool use / reasoning loops). |
| `KVRM-PA-011` | `gao2024ragsurvey` | Gao et al. (2024), *Retrieval-Augmented Generation for Large Language Models: A Survey*, arXiv:2312.10997 | Survey citation for RAG positioning. |

---

## 6. Known Corrections, Limitations, and What We Cannot Establish

### 6.1 Corrections Recorded During Self-Audit and External Review

1. **`KVRM-COR-001` — `v0.1.0` release vs. `main` benchmark scope drift (caught `2026-12-18`):** GitHub release [`v0.1.0`](https://github.com/robertcprice/KVRM/releases/tag/v0.1.0) (`ae6888ed`, `KVRM-paper-v0.1.0.pdf`) and `CITATION.cff` at `ae6888ed` described the 9-domain / 610-case snapshot, while commit [`7f56fa36268c9278279ee839c90cd0297e07a5b9`](https://github.com/robertcprice/KVRM/commit/7f56fa36268c9278279ee839c90cd0297e07a5b9) expanded the canonical suite and `KVRM_FLAGSHIP_PAPER_DRAFT.md` to 12 domains / 682 cases without re-tagging the release or updating `CITATION.cff`. `v0.1.0` is preserved unchanged as a historical artifact; `CITATION.cff` is updated for `0.1.1` alongside the 12-domain PDF (`sha256:18163fab271787f6b87b97d5ab64aa4581b3bbd583c347f5a10fc8f72e308fa4`).
2. **`KVRM-COR-002` — Stale receipt registry digest in `a4b5017a` (caught by `@aeoess`, `2026-10-19`):** Initial receipts under `kvrm-ai/receipts/` failed `kvrm-ai verify --domain tests/fixtures/refund-router` with `FAIL_INTEGRITY` due to a stale registry digest (`591a5bf0...`). Fixed in [`5765ec5342fbbf9378c18cbb2f00e669afbbe5e6`](https://github.com/robertcprice/KVRM/commit/5765ec5342fbbf9378c18cbb2f00e669afbbe5e6).
3. **`KVRM-COR-003` — Wire/verifier difference between `kvrm-core` and `kvrm-ai` (documented explicitly):** In `kvrm-core/src/kvrm_core/receipt.py` (lines 157–211), `verify_receipt(receipt, registry)` returns `VERIFY_PARTIAL` when integrity, registry digest, and gate replay pass because selector scoring has not been re-run. In `kvrm-ai/src/kvrm_ai/receipt.py` (lines 242–374), `verify_receipt(receipt, registry=..., runtime=None)` returns `PASS` after integrity, registry digest, and gate replay (and returns `VERIFY_PARTIAL` when `registry is None`). Consumers must not treat those two verifier states as identical without checking whether `runtime` replay ran.

### 6.2 What We Cannot Establish

1. **`KVRM-GAP-001` — Line-level human vs. AI-assistant authoring boundaries (`revision_status: unrecorded_at_authoring`):** Portions of KVRM code, tests, documentation, and this inventory were created or edited with AI coding assistants (Claude Code / Codex / Antigravity sessions) under Robert Price's direction. Exact session transcripts and per-line human/AI attribution were not logged at authoring time and cannot be reconstructed retroactively.
2. **`KVRM-GAP-002` — Pre-`86cb12db` granular commit chronology (`revision_status: pre_public_history_unavailable`):** The public repository was initialized in a single baseline commit (`86cb12dbe113fb9497fc02ff3b1b0ac1e162ac3f`, `2026-06-11`) from earlier local prototypes. Public git history cannot independently prove earlier creation timestamps or intermediate edits prior to `2026-06-11`.
3. **`KVRM-GAP-003` — Independent codebase audit, cryptographic issuer authenticity, and production deployments:** KVRM DecisionReceipt v0.1 is unsigned (`signatures: []`, `anchors: []`). It establishes internal consistency and deterministic replay against a supplied registry—not issuer identity, world-state truthfulness, authorship, or external reuse lineage. No third-party security audit or external production deployment is claimed. *(Exact Ollama model weight digests for external baselines are recorded separately under `KVRM-EXT-001` with `revision_status: unpinned_runtime_tag`.)*
