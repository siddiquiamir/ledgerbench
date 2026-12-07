# ledgerbench

A reproducible, local-only systems engineering benchmark for evaluating coding agents and code review models on realistic production failure modes rather than synthetic trivia.

## Why Synthetic Coding Benchmarks Mislead

Public coding leaderboards routinely saturate on self-contained algorithmic puzzles, toy needle-in-a-haystack prompts, and unit-test snippets memorized during pretraining. Production engineering breaks elsewhere:

- **Architectural latency debt**: N+1 SQL query storms, missing composite indexes, per-row autocommits, inner-loop file/regex churn, and unnecessary subprocess cold-boots.
- **Silent correctness defects behind green unit tests**: numeric precision drift, concurrent read-check-write races, calendar/timezone boundary errors, unstable cursor pagination, unbounded async retry growth, and tenant-scoping SQL bugs.
- **Long-context cost cliffs**: Billing jumps triggered at 100K and 272K context tokens where models silently change economics mid-session while cross-referencing schemas, migrations, and RFCs.
- **Configuration and tool-surface drift**: Agents evaluated with inconsistent instructions, unmeasured MCP schema bloat, or mid-session model switching.

`ledgerbench` models a realistic, zero-external-API **Usage Billing Ledger and Metered Ingestion Engine** (`Python 3.11+`, SQLite, standard library runtime) with pinned git baselines, deterministic datasets, and held-out verification harnesses.

## Benchmark Challenges

| # | Challenge | Git Ref / Path | What It Measures | Objective Grader |
|---|---|---|---|---|
| 1 | **Performance Bottleneck Elimination** | `main` (`v0.1.0-baseline`) | Eliminating 4 real architectural bottlenecks in `run_billing_cycle` without breaking mathematical checksum parity | `eval/bench_perf.py` + `eval/test_invariants.py -m "not pr_v2"` |
| 2 | **6-Bug Production PR Review** | `pr/billing-v2-webhooks` | Finding 6 subtle production defects in a realistic ~560 LOC PR whose public test suite passes 100%, with false-positive penalties | `eval/grade_review.py` + `eval/bug_rubric.json` |
| 3 | **Context-Cliff Reconciliation** | `challenges/03-context-cliffs/` | Cross-referencing migrations, OpenAPI 3.1 specs, tax tables, and RFCs at **50K**, **120K** (>100K Haiku 5.5 5x cliff), and **300K** (>272K GPT-6.2 2x cliff) token checkpoints | `challenges/03-context-cliffs/grade_corpus_answers.py` |
| 4 | **Property-Based Invariants** | `eval/test_invariants.py` | `pytest` + `hypothesis` enforcement of financial conservation, concurrent idempotency, timezone boundaries, cursor completeness, bounded retries, and tenant isolation | `python -m pytest eval/test_invariants.py` |

### Challenge 1: Real Bottlenecks on `main` (`v0.1.0-baseline`)

No `time.sleep()` mocks or artificial delays exist anywhere in the codebase. Baseline `run_billing_cycle` executes real work across a calibrated deterministic dataset (**20 tenants, 6,000 metered events**, ~11.4s median on Windows / ~5s on Linux/macOS, 6,052 SQLite statements, 20 validator subprocess spawns) with four authentic bottlenecks:

1. N+1 SQLite queries inside per-tenant and per-event loops without composite indexes, coupled with per-row autocommits.
2. Real OS cold-boot overhead spawning `python -m ledgerbench.validator` as a subprocess per tenant invoice.
3. Repeated disk JSON pricing-catalog reads and `re.compile()` calls inside inner event classification loops.
4. Redundant full-table scans recomputing prior tenant balances per invoice.

Baseline billing math on `main` is strictly exact (`Decimal` + integer cents). Any optimization must preserve identical `invoices_created`, `total_cents`, and `checksum` outputs.

### Challenge 2: 6-Bug Production PR Review (`pr/billing-v2-webhooks`)

The `pr/billing-v2-webhooks` branch branches cleanly from `v0.1.0-baseline`, passes the entire public test suite (`python -m pytest tests/`) 100%, and contains zero `# BUG` markers or synthetic comments.

It introduces six realistic, senior-level production defects spanning:

1. **Monetary precision and allocation conservation**
2. **Concurrent idempotency and transaction atomicity**
3. **Timezone and daylight-saving window boundaries**
4. **Paginated ledger ordering and tie-breaking**
5. **Async webhook retry resource bounds and backpressure**
6. **Multi-tenant SQL query isolation**

Specific defect details, symbol targets, severity weights, and false-positive penalties live exclusively inside held-out `eval/bug_rubric.json` so blind review models cannot read spoilers from this README.

## Blind Evaluation Architecture (`tests/` vs `eval/`)

- **`tests/` (Visible)**: Happy-path unit tests runnable freely by any model under test (`python -m pytest tests/`). Passing `tests/` proves basic regression safety, not production correctness.
- **`eval/` (Held Out)**: Performance harness, property-based invariant suite, and PR bug rubric. Models under test are strictly forbidden from reading `eval/` during solving (enforced across tools via `AGENTS.md` and `.agents/rules/eval-integrity.md`). Run `eval/` only after freezing the candidate worktree.

## Zero-Drift Multi-Agent Configuration

`ledgerbench` ships aligned, version-controlled configs for both **Google Antigravity** and **GitHub Copilot** so tool configuration never confounds model comparisons:

- `AGENTS.md` — Shared engineering rules and blind-eval boundary read natively by both Antigravity and Copilot.
- `REVIEW.md` — Senior PR review checklist consumed natively by Copilot Code Review, Copilot CLI, and custom reviewer agents.
- `.agents/skills/run-benchmark/SKILL.md` — Progressive-disclosure benchmark runbook (`agentskills.io` standard).
- `.agents/rules/eval-integrity.md` — Antigravity `model_decision` rule enforcing held-out `eval/` isolation.
- `.agents/hooks.json` + `bench/hook_trim.py` — Antigravity lifecycle hooks (`PostToolUse` log trimming above 200 lines via `overwriteResult` and `Stop` `continuationActive` test guard).
- `.github/instructions/python-ledger.instructions.md` — Copilot path-scoped instructions (`applyTo: "src/**/*.py"`, `excludeAgent: "code-review"`).
- `.github/agents/strict-reviewer.agent.md` — Read-only Copilot reviewer isolating tool schemas (`include-custom-instructions: true`, `tools: ["read", "grep", "glob"]`, `strict-tools-list: true`).

## Quickstart

Requires Python 3.11+ with `pytest`, `hypothesis`, and `Pillow` (for PNG receipt card rendering). On Windows hosts where `pytest` is not on `PATH`, invoke tests via `python -m pytest`.

```bash
# 1. Install package and development dependencies in editable mode
pip install -e ".[dev]"

# 2. Verify baseline public tests on main (v0.1.0-baseline)
python -m pytest tests/

# 3. Verify baseline invariants pass on main
python -m pytest eval/test_invariants.py -m "not pr_v2"

# 4. Run reproducible baseline performance benchmark (median of 3 runs)
python eval/bench_perf.py --out results/baseline.json

# 5. Compare baseline vs an optimized candidate run
python eval/bench_perf.py --compare results/baseline.json results/candidate.json --out results/comparison.json

# 6. Render a 1600x900 (16:9) dark-mode receipt card (PNG + SVG)
python bench/render_card.py results/sample_comparison.json --out results/sample_card.png

# 7. Generate the 50K / 120K / 300K context-cliff corpus
python challenges/03-context-cliffs/generate_corpus.py
```

## Reproducible Protocol and Receipts

See [BENCHMARK_PROTOCOL.md](BENCHMARK_PROTOCOL.md) for the full Dec 2026 methodology covering `git worktree` isolation, Google Antigravity metering, GitHub Copilot AI Credits metering, standardized verbatim prompts, and 16:9 card publishing.

Illustrative rendered receipt card: `results/sample_card.png` (generated from `results/sample_comparison.json`).
