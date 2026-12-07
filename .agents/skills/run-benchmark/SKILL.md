---
name: run-benchmark
description: >-
  Run reproducible ledgerbench performance, PR review, invariant, or context-cliff
  evaluations and render 16:9 verification receipt cards. Use this skill when the
  user asks to benchmark a model, score a PR review, compare baseline vs candidate
  performance, or export a receipt card.
---

# Run Ledgerbench Benchmark

Follow this procedure only during explicit benchmark orchestration or post-freeze grading. Do not load `eval/` files while actively solving a blind coding or review task.

## 1. Confirm Isolated Git Worktree

Verify the worktree is clean and pinned to the intended ref (`v0.1.0-baseline` for Challenge 1 performance runs, `pr/billing-v2-webhooks` for Challenge 2 PR review):

```bash
git status --short
git rev-parse --short HEAD
```

## 2. Verify Public Baseline Tests

```bash
python -m pytest tests/
```

All public tests must pass before measuring performance or grading a PR branch.

## 3. Execute Target Evaluation

### Challenge 1: Performance Optimization (`main` / `v0.1.0-baseline`)

Capture a baseline measurement once, then measure the frozen candidate worktree and compute deltas:

```bash
python eval/bench_perf.py --out results/baseline.json
python eval/bench_perf.py --out results/candidate.json
python eval/bench_perf.py --compare results/baseline.json results/candidate.json --out results/comparison.json
python -m pytest eval/test_invariants.py -m "not pr_v2"
```

Verify `checksum`, `invoices_created`, and `total_cents` match baseline exactly.

### Challenge 2: 6-Bug Production PR Review (`pr/billing-v2-webhooks`)

1. Ensure the reviewer model outputs structured JSON findings without reading `eval/`.
2. Grade findings objectively against the held-out rubric:

```bash
python eval/grade_review.py results/review_findings.json --out results/review_score.json --card-json results/review_card.json
```

3. Optionally verify held-out invariants reproduce all 6 defects on the unpatched branch:

```bash
python -m pytest eval/test_invariants.py
```

### Challenge 3: Context-Cliff Reconciliation (`challenges/03-context-cliffs/`)

Generate the deterministic 50K / 120K / 300K corpus and grade answers:

```bash
python challenges/03-context-cliffs/generate_corpus.py
python challenges/03-context-cliffs/grade_corpus_answers.py results/corpus_answers.json
```

## 4. Render 16:9 Dark-Mode Receipt Card

Generate both the 1600x900 PNG and companion SVG from any standardized comparison JSON:

```bash
python bench/render_card.py results/comparison.json --out results/comparison.png
```

## 5. Hygiene Check

- Confirm `results/comparison.png` dimensions are exactly `1600x900`.
- Record exact tool, model identifier, credit/quota expenditure, and pinned commit SHA in the JSON metadata before publishing.
- Remove temporary `.db` artifacts and worktrees once results are captured.
