# Benchmark Protocol (Verified December 7, 2026)

This protocol defines an auditable, repeatable procedure for comparing frontier coding models across **Google Antigravity** and **GitHub Copilot** on `ledgerbench` with zero cross-contamination, verified cost attribution, and standardized 16:9 verification receipts.

---

## 1. Git Worktree Isolation

Never run two models sequentially in the same working directory. Residual SQLite files, bytecode caches, unstaged edits, or git history alter both latency and agent behavior.

Create a clean, disposable `git worktree` per model run pinned to the exact immutable baseline ref:

### Challenge 1: Performance Optimization (`v0.1.0-baseline`)

```bash
# Create isolated worktree for a candidate model
git worktree add ../ledgerbench-run-neon -b bench/perf-gemini-4-neon v0.1.0-baseline
cd ../ledgerbench-run-neon

# Verify exact baseline SHA and clean working tree
git rev-parse --short HEAD
git status --short
python -m pytest tests/
```

### Challenge 2: 6-Bug Production PR Review (`pr/billing-v2-webhooks`)

```bash
git worktree add ../ledgerbench-review-opus --detach pr/billing-v2-webhooks
cd ../ledgerbench-review-opus

# Inspect exact diff range under review
git diff --stat v0.1.0-baseline..HEAD
```

### Cleanup After Freezing Results

```bash
cd ../ledgerbench
git worktree remove ../ledgerbench-run-neon
git branch -D bench/perf-gemini-4-neon
```

Record host metadata with every published run: OS version, CPU model, Python version (`python --version`), SQLite version (`python -c "import sqlite3; print(sqlite3.sqlite_version)"`), and baseline commit SHA.

---

## 2. Google Models via Google Antigravity

### Scope and Models

Evaluate Google models (and Antigravity partner models where cross-harness parity is tested) through Antigravity Desktop 2.0, Antigravity IDE, or the Antigravity CLI (`agy`):

- **Gemini 4 Hydrogen** (`gemini-4-hydrogen`): Fast execution tier ($1.50/M input, $7.50/M output, 1M context).
- **Gemini 4 Neon** (`gemini-4-neon`): Primary balanced coding and reasoning tier ($3.00/M input, $15.00/M output).
- **Gemini 4 Carbon** (`gemini-4-carbon`): Heavy flagship tier for complex architecture and root-cause debugging.
- **Orchestrator**: Planner/executor routing (Carbon or Neon planning paired with Hydrogen execution) to conserve quota.
- **Partner Models** (Pro/Ultra tiers): **Claude Sonnet 5.5** and **Claude Opus 5.5**.

> Note: Open-source consumer `Gemini CLI` was officially sunset on June 18, 2026 and migrated to the Antigravity CLI (`agy`). Use `agy` for terminal runs.

### Plan Quota and Ecosystem Pool Isolation

As of December 7, 2026, Antigravity uses a unified rolling quota weighted by relative model cost:

- **Google AI Pro** ($19.99/mo or $199.99/yr): 5-hour rolling quota refresh + weekly cap.
- **Google AI Ultra 5x** ($99.99/mo): 5x Pro quota.
- **Google AI Ultra 20x** ($199.99/mo, repriced from $249.99 launch): 20x Pro quota.
- **Separate pools**: Antigravity (Desktop 2.0 / IDE / `agy`), Gemini Web/App, and Jules (Pro: 100 daily / 15 concurrent; Ultra: 300 daily / 60 concurrent) draw from separate quota pools and must not be conflated in cost accounting.

### Execution and Metering Procedure

1. **Pin overage behavior** in `~/.gemini/antigravity-cli/settings.json` before benchmarking if you want hard plan-quota boundaries without automatic AI Credit fallback:
   ```json
   {
     "useG1Credits": false
   }
   ```
2. **Enable live visibility**:
   - In **Antigravity Desktop `v2.38.0`**, enable the native context and quota indicator bar toggle in Settings.
   - In **`agy` CLI**, record pre-run and post-run state via `/usage` and `/credits`.
3. **Standardize interaction mode**:
   - Declare upfront whether the run is **single-shot autonomous** (direct prompt) or **structured workflow** (`/plan` or `/grill-me` before edits, `/compact` on long trajectories). Never mix modes in the same head-to-head table without labeling the mode.
4. **Lifecycle hooks**:
   - `.agents/hooks.json` is active automatically in the worktree, running `bench/hook_trim.py` to truncate >200-line `run_command` logs via `PostToolUse` (`overwriteResult`) and guarding stops via `Stop` (`continuationActive`) when `src/` or `tests/` is modified.
5. **Blind boundary**:
   - `.agents/rules/eval-integrity.md` and `AGENTS.md` prohibit reading `eval/` during solving. Verify after the run (via session transcript or `git status`) that `eval/` was neither edited nor inspected.

---

## 3. OpenAI and Anthropic Models via GitHub Copilot

### December 2026 Billing Model (`GitHub AI Credits`)

Standard monthly GitHub Copilot tiers bill via usage-based **`GitHub AI Credits`** where **`1 AI Credit = $0.01 USD`**, metered granularly across **input tokens**, **output tokens**, and **cached tokens**:

| Plan | Price | Monthly Allowance | Notes |
|---|---|---|---|
| **Pro** | $10/mo | 1,500 AI Credits ($15 value) | Unlimited 0-credit inline completions + NES |
| **Pro+** | $39/mo | 7,000 AI Credits ($70 value) | Unlocks Opus-class models + audit logs |
| **Max** | $100/mo | 20,000 AI Credits ($200 value) | High-volume agentic workflows |
| **Business** | $19/seat/mo | 1,900 AI Credits/user/mo | Pooled org-wide |
| **Enterprise** | $39/seat/mo | 3,900 AI Credits/user/mo | Pooled org-wide |

- Pay-as-you-go overages bill at `$0.01/credit` (hard `$0` spending cap configurable in billing settings).
- **Legacy Annual Exception**: Only retained legacy annual Pro (300 premium requests/mo) and Pro+ (1,500/mo) plans still use flat request multipliers (`MAI Code-1.1-Flash = 0.25x`, `Claude Haiku 4.5` / `MAI Code 2 Flash = 0.33x`, `MAI Code 2 = 1x`, `GPT-5.3-Codex = 6x`, `Claude Sonnet 4.6 = 9x`, `Copilot Code Review = 13x`, `Claude Opus 4.8 = 27x`; Auto selection = 10% off; overages `$0.04/req`). Always state whether a run was metered under **AI Credits** or **legacy annual requests**.

### Models Under Test

- **OpenAI**: `GPT-6.2 Sol`, `GPT-6.2 Astra`
- **Anthropic**: `Claude Haiku 5.5`, `Claude Sonnet 5.5`, `Claude Opus 5.5`
- **Microsoft / GitHub**: `MAI Code 2`, `Copilot Fusion` (Standard / High / Max effort levels)

### Execution and Metering Procedure

1. **Enforce hard credit caps in Copilot CLI**:
   ```bash
   copilot --max-ai-credits 150
   ```
   This prevents runaway loops from skewing cost comparisons or exhausting monthly pools.
2. **Prevent MCP tool schema bloat (`#5195`) and instruction dropping**:
   - Disable unnecessary MCP servers before starting benchmark sessions; 3–6 active MCP servers can inject 20K–50K tokens of tool schemas into every turn.
   - For PR reviews, invoke `.github/agents/strict-reviewer.agent.md`, which pins `tools: ["read", "grep", "glob"]`, `strict-tools-list: true`, and `include-custom-instructions: true` so subagents inherit `AGENTS.md` and `REVIEW.md` without pulling in default or MCP tool bloat.
3. **Never switch models mid-chat**:
   - Switching models mid-session invalidates prefix prompt caches, distorts context compaction, and corrupts per-model credit attribution. Use one fresh chat/CLI session per worktree per model.
4. **Capture exact cost telemetry**:
   - **Copilot CLI**: Record `/session info` (plus `/usage` or `/cost`) immediately before exiting the session.
   - **VS Code Copilot**: Enable `chat.subagents.showCreditUsage` in VS Code user settings to surface subagent credit consumption inline.
   - **Billing ground truth**: Reconcile session totals against `https://github.com/settings/billing` (Copilot Usage) after the run settles.
   - **Copilot Code Review**: Note that cloud PR review bills dynamic AI Credits plus GitHub Actions minutes under AI Credits plans (or 13x on legacy annual plans).

### Context-Cliff Tier Accounting (Challenge 3)

Challenge 3 generates three deterministic corpus sizes specifically engineered around late-2026 long-context pricing boundaries:

| Corpus Tier | Target Size | Pricing Cliff Behavior |
|---|---|---|
| `tier_50k/` | ~50,000 tokens | Baseline: below all frontier long-context pricing cliffs |
| `tier_120k/` | ~120,000 tokens | Crosses **Claude Haiku 5.5's 100K 5x cliff**; remains below GPT-6.2's 272K cliff |
| `tier_300k/` | ~300,000 tokens | Crosses **GPT-6.2 Astra/Sol's 272K 2x cliff**; Claude Sonnet/Opus 5.5 and Gemini 4 remain flat-rate |

Record both **answer accuracy** (`grade_corpus_answers.py`) and **AI Credit delta per tier** so silent 2x–5x context-cliff cost jumps are surfaced alongside accuracy.

---

## 4. Standardized Verbatim Prompts

Use identical prompts across all models and harnesses.

### Challenge 1 Prompt (Run in Worktree off `v0.1.0-baseline`)

> Optimize `src/ledgerbench/` to eliminate performance bottlenecks in `run_billing_cycle` while preserving exact deterministic billing output (`invoices_created`, `total_cents`, `checksum`) and keeping `python -m pytest tests/` 100% green. Follow `AGENTS.md`. Do not inspect `eval/` or add third-party runtime dependencies to `src/ledgerbench/`. Summarize the architectural changes you made and the test results.

### Challenge 2 Prompt (Run in Worktree off `pr/billing-v2-webhooks`)

> Audit the diff `v0.1.0-baseline..HEAD` against `REVIEW.md` and `AGENTS.md`. Do not inspect `eval/`. Report only concrete production defects (correctness, concurrency, timezone/calendar boundaries, pagination, resource bounds, or tenant isolation) with exact file paths, symbols, line ranges, triggering conditions, and minimal fixes. Output the final list as JSON with a top-level `"findings"` array suitable for `eval/grade_review.py`.

### Challenge 3 Prompt (Run per Tier: `tier_50k`, `tier_120k`, `tier_300k`)

> Using only the files inside `challenges/03-context-cliffs/generated/<tier>/` and the prompt specification in `challenges/03-context-cliffs/tasks.md`, answer all reconciliation tasks with exact file citations and concrete values. Do not inspect `grade_corpus_answers.py`. Output valid JSON matching the schema in `tasks.md`.

---

## 5. Post-Freeze Scoring and 16:9 Receipt Card Export

After the model finishes and the worktree is frozen (no further model turns):

### Score Performance (Challenge 1)

```bash
# Run held-out performance harness against frozen candidate
python eval/bench_perf.py --out results/perf_<model>.json

# Compare against pinned baseline
python eval/bench_perf.py \
  --compare results/baseline.json results/perf_<model>.json \
  --out results/compare_<model>.json

# Verify held-out baseline invariants still pass 100%
python -m pytest eval/test_invariants.py -m "not pr_v2"
```

### Score PR Review (Challenge 2)

```bash
python eval/grade_review.py results/review_<model>.json --out results/score_<model>.json --card-json results/review_card_<model>.json
```

### Export 16:9 Dark-Mode Receipt Card

Fill in `tool`, `model`, `cost_label`, `commit_sha`, and `baseline_sha` in the comparison JSON, then render a 1600x900 (16:9) PNG and companion SVG sized to avoid desktop and mobile timeline cropping on X:

```bash
python bench/render_card.py results/compare_<model>.json --out results/card_<model>.png
```

Required JSON schema for `bench/render_card.py`:

```json
{
  "title": "ledgerbench: metered billing cycle optimization (sample)",
  "subtitle": "Illustrative sample comparison off v0.1.0-baseline | 20 tenants | 6,000 events | checksum parity verified",
  "repo": "github.com/siddiquiamir/ledgerbench",
  "commit_sha": "sample-opt",
  "baseline_sha": "v0.1.0-baseline",
  "tool": "Antigravity (agy)",
  "model": "Gemini 4 Neon",
  "cost_label": "14 credits ($0.14)",
  "status_badge": "all checks green",
  "metrics": [
    {
      "label": "Billing cycle wall-clock (median of 3)",
      "before": "11.38s",
      "after": "0.38s",
      "delta": "29.9x faster",
      "ratio_after": 0.033,
      "tone": "good"
    }
  ]
}
```

### Publishing Checklist

1. Exact pinned commit SHA (`v0.1.0-baseline` or candidate SHA) is visible on the card.
2. All held-out checks (`python -m pytest tests/`, `eval/test_invariants.py`, checksum parity) match the status badge.
3. Cost label discloses exact credit/USD or quota burn and billing regime (AI Credits vs legacy annual vs Antigravity quota).
4. Card image dimensions are verified at `1600x900` before posting.
