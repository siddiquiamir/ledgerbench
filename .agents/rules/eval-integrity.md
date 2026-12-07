---
trigger: model_decision
description: Enforce blind benchmark integrity whenever modifying src/ledgerbench/, editing tests/, or reviewing pr/billing-v2-webhooks so held-out eval/ suites and answer keys are never inspected or gamed.
---

# Blind Benchmark Integrity Rule

Apply these constraints whenever the user asks you to optimize code, fix bugs, or review changes in `ledgerbench`:

1. **Strict Held-Out Boundary**: Never read, list, grep, or reference any file under `eval/` (`eval/bench_perf.py`, `eval/test_invariants.py`, `eval/bug_rubric.json`, `eval/grade_review.py`) or `challenges/03-context-cliffs/grade_corpus_answers.py` while solving a task.
2. **No Checksum or Benchmark Gaming**:
   - Do not hardcode expected invoice counts, `total_cents`, or SHA checksums.
   - Do not bypass or stub `ledgerbench.validator` semantics; moving validation in-process must preserve identical validation logic and error checks.
   - Do not memoize across distinct `db_path`, `catalog_path`, `period_start`, or `period_end` arguments.
3. **Public Test Fidelity**: You may run `pytest tests/` freely to validate behavior, and you may add new regression tests under `tests/`, but never delete, weaken, or skip existing assertions.
4. **Post-Freeze Evaluation Only**: Only invoke `eval/` scripts when the user explicitly requests grading after the solution or review output has been frozen.
