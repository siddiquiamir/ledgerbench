#!/usr/bin/env python3
"""Reproducible performance & anti-cheat parity benchmark harness for LedgerBench.

Measures uninstrumented wall-clock runtime (cold run + median of N runs), plus an
instrumented telemetry pass capturing:
  - Exact SQLite SQL statement count (intercepting all sqlite3.connect connections)
  - Real OS subprocess spawn count (intercepting subprocess.Popen.__init__)
  - Peak Python heap allocation via tracemalloc
  - Strict output parity (invoices_created, total_cents, checksum) AND full SQLite
    database integrity verification via ``ledgerbench.cli.verify_database``

Outputs standardized JSON matching ``bench/render_card.py`` to ``results/<run_name>.json``
and supports ``--compare baseline.json candidate.json --out comparison.json``.
"""

from __future__ import annotations

import argparse
import gc
import json
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import tracemalloc
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from ledgerbench import billing as billing_mod  # noqa: E402
from ledgerbench import db as db_mod  # noqa: E402
from ledgerbench.cli import verify_database  # noqa: E402
from ledgerbench.seed import (  # noqa: E402
    DEFAULT_PERIOD_END,
    DEFAULT_PERIOD_START,
    generate_dataset,
)

# Pinned v0.1.0-baseline deterministic golden reference for (seed=42, tenants=20, events=6000)
GOLDEN_DEFAULT_PARAMS = {
    "seed": 42,
    "num_tenants": 20,
    "num_events": 6000,
    "period_start": DEFAULT_PERIOD_START,
    "period_end": DEFAULT_PERIOD_END,
}
GOLDEN_PARITY = {
    "invoices_created": 20,
    "total_cents": 1301097,
    "checksum": "4603195e2d891fb18aa68a207d8abdc83bcb300492a04430405803c526207dba",
}


def _git_metadata() -> tuple[str, str]:
    """Return (short_sha, branch_label) if inside a git repository, else safe fallbacks."""
    sha = "working-tree"
    branch_label = "on main"
    try:
        sha_out = subprocess.run(
            ["git", "rev-parse", "--short=8", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout.strip()
        if sha_out:
            sha = sha_out
    except Exception:
        pass
    try:
        br_out = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout.strip()
        if br_out and br_out != "HEAD":
            branch_label = f"on {br_out}"
    except Exception:
        pass
    return sha, branch_label


@contextmanager
def _instrument_runtime() -> Iterator[dict[str, int]]:
    """Instrument every SQLite connection and subprocess spawn created during a run."""
    counters = {
        "sql_statements": 0,
        "sql_pragmas": 0,
        "subprocess_spawns": 0,
    }

    orig_sqlite_connect = sqlite3.connect
    orig_popen_init = subprocess.Popen.__init__

    def _trace_cb(statement: str) -> None:
        stripped = statement.lstrip().upper()
        if stripped.startswith("PRAGMA "):
            counters["sql_pragmas"] += 1
        else:
            counters["sql_statements"] += 1

    def _traced_connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        conn = orig_sqlite_connect(*args, **kwargs)
        conn.set_trace_callback(_trace_cb)
        return conn

    def _counted_popen_init(self: Any, *args: Any, **kwargs: Any) -> None:
        counters["subprocess_spawns"] += 1
        orig_popen_init(self, *args, **kwargs)

    sqlite3.connect = _traced_connect  # type: ignore[assignment]
    subprocess.Popen.__init__ = _counted_popen_init  # type: ignore[method-assign]
    try:
        yield counters
    finally:
        sqlite3.connect = orig_sqlite_connect  # type: ignore[assignment]
        subprocess.Popen.__init__ = orig_popen_init  # type: ignore[method-assign]


def _fmt_seconds(sec: float) -> str:
    if sec < 0.1:
        return f"{sec * 1000.0:.1f}ms"
    return f"{sec:.2f}s"


def _fmt_mb(num_bytes: int) -> str:
    return f"{num_bytes / (1024.0 * 1024.0):.2f} MB"


def _fmt_speedup(before: float, after: float) -> tuple[str, str]:
    if after <= 0:
        return "instant", "good"
    ratio = before / after
    if ratio >= 1.05:
        return f"{ratio:.1f}x faster", "good"
    if ratio <= 0.95:
        return f"{(1.0 / ratio):.1f}x slower", "bad"
    return "parity", "neutral"


def _fmt_pct_change(before: float, after: float, unit_suffix: str) -> tuple[str, str]:
    if before == 0:
        if after == 0:
            return f"0 {unit_suffix}", "good"
        return f"+{int(after)} {unit_suffix}", "bad"
    pct = ((after - before) / before) * 100.0
    if pct <= -2.0:
        return f"{pct:.1f}% {unit_suffix}", "good"
    if pct >= 2.0:
        return f"+{pct:.1f}% {unit_suffix}", "bad"
    return f"{pct:+.1f}% {unit_suffix}", "neutral"


def run_benchmark(
    *,
    run_name: str,
    runs: int,
    seed: int,
    num_tenants: int,
    num_events: int,
    period_start: str,
    period_end: str,
    tool: str,
    model: str,
    cost_label: str,
    baseline_parity_ref: dict[str, Any] | None = None,
    strict_parity: bool = True,
) -> dict[str, Any]:
    if runs < 1:
        raise ValueError("--runs must be >= 1")

    commit_sha, branch_label = _git_metadata()

    with tempfile.TemporaryDirectory(prefix="ledgerbench_perf_") as tmp_str:
        tmp_dir = Path(tmp_str)
        pristine_db = tmp_dir / "pristine.db"
        catalog_path = tmp_dir / "catalog.json"

        generate_dataset(
            db_path=pristine_db,
            catalog_path=catalog_path,
            seed=seed,
            num_tenants=num_tenants,
            num_events=num_events,
        )

        # 1. Uninstrumented timing runs (Run 1 = cold, Runs 1..N = median)
        timings: list[float] = []
        run_outputs: list[dict[str, Any]] = []
        for idx in range(runs):
            run_db = tmp_dir / f"timing_run_{idx}.db"
            shutil.copy2(pristine_db, run_db)
            gc.collect()
            t0 = time.perf_counter()
            out = billing_mod.run_billing_cycle(
                db_path=run_db,
                catalog_path=catalog_path,
                period_start=period_start,
                period_end=period_end,
            )
            elapsed = time.perf_counter() - t0
            timings.append(elapsed)
            run_outputs.append(out)

        # 2. Dedicated instrumented telemetry + database verification pass
        telemetry_db = tmp_dir / "telemetry.db"
        shutil.copy2(pristine_db, telemetry_db)
        gc.collect()
        tracemalloc.start()
        try:
            with _instrument_runtime() as counters:
                telemetry_out = billing_mod.run_billing_cycle(
                    db_path=telemetry_db,
                    catalog_path=catalog_path,
                    period_start=period_start,
                    period_end=period_end,
                )
            _, peak_mem_bytes = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

        db_verification = verify_database(telemetry_db)

    # 3. Verify internal determinism across all runs + DB parity + baseline golden parity
    ref_out = run_outputs[0]
    parity_errors: list[str] = []

    for idx, out in enumerate(run_outputs[1:] + [telemetry_out], start=1):
        for key in ("invoices_created", "total_cents", "checksum"):
            if out.get(key) != ref_out.get(key):
                parity_errors.append(
                    f"Non-deterministic {key} on run {idx}: {out.get(key)!r} != {ref_out.get(key)!r}"
                )

    if not db_verification["valid"]:
        parity_errors.append(f"SQLite verify_database failed: {db_verification['errors']}")
    if db_verification["verified_invoices"] != int(ref_out["invoices_created"]):
        parity_errors.append(
            f"Persisted finalized invoices ({db_verification['verified_invoices']}) != "
            f"reported invoices_created ({ref_out['invoices_created']})"
        )

    expected_parity = baseline_parity_ref
    if expected_parity is None and (
        seed == GOLDEN_DEFAULT_PARAMS["seed"]
        and num_tenants == GOLDEN_DEFAULT_PARAMS["num_tenants"]
        and num_events == GOLDEN_DEFAULT_PARAMS["num_events"]
        and period_start == GOLDEN_DEFAULT_PARAMS["period_start"]
        and period_end == GOLDEN_DEFAULT_PARAMS["period_end"]
    ):
        expected_parity = GOLDEN_PARITY

    baseline_parity_ok = True
    if expected_parity is not None:
        for key in ("invoices_created", "total_cents", "checksum"):
            if ref_out.get(key) != expected_parity.get(key):
                baseline_parity_ok = False
                parity_errors.append(
                    f"Baseline parity mismatch on {key}: got {ref_out.get(key)!r}, "
                    f"expected {expected_parity.get(key)!r}"
                )

    parity_ok = len(parity_errors) == 0
    cold_sec = timings[0]
    median_sec = statistics.median(timings)
    sql_count = int(counters["sql_statements"])
    spawn_count = int(counters["subprocess_spawns"])

    status_badge = "all checks green" if parity_ok else "parity FAILED"
    if strict_parity and not parity_ok:
        # Still assemble report before raising/exiting so caller gets full diagnostics
        pass

    result = {
        "title": f"ledgerbench: {run_name} billing cycle benchmark",
        "subtitle": (
            f"{num_tenants} tenants | {num_events:,} usage events | "
            f"checksum {str(ref_out['checksum'])[:12]}"
        ),
        "repo": "github.com/siddiquiamir/ledgerbench",
        "commit_sha": commit_sha,
        "baseline_sha": "v0.1.0-baseline",
        "tool": tool,
        "model": model,
        "cost_label": cost_label,
        "status_badge": status_badge,
        "branch_label": branch_label,
        "metrics": [
            {
                "label": f"Billing cycle wall-clock (median of {runs})",
                "before": f"cold {_fmt_seconds(cold_sec)}",
                "after": _fmt_seconds(median_sec),
                "delta": f"{median_sec:.2f}s median",
                "ratio_after": 1.0,
                "tone": "neutral" if parity_ok else "bad",
            },
            {
                "label": "SQLite statements executed",
                "before": f"{num_events:,} events",
                "after": f"{sql_count:,}",
                "delta": f"{sql_count / max(1, num_tenants):.0f} queries/tenant",
                "ratio_after": 1.0,
                "tone": "neutral",
            },
            {
                "label": "Python validator subprocess spawns",
                "before": f"{num_tenants} tenants",
                "after": f"{spawn_count} spawns",
                "delta": "in-process pass" if spawn_count == 0 else f"{spawn_count} cold-boots",
                "ratio_after": 0.0 if spawn_count == 0 else 1.0,
                "tone": "good" if spawn_count == 0 else "warn",
            },
            {
                "label": "Peak Python heap (tracemalloc)",
                "before": "traced heap",
                "after": _fmt_mb(peak_mem_bytes),
                "delta": "verified" if parity_ok else "parity error",
                "ratio_after": 1.0,
                "tone": "neutral" if parity_ok else "bad",
            },
        ],
        "telemetry": {
            "run_name": run_name,
            "seed": seed,
            "num_tenants": num_tenants,
            "num_events": num_events,
            "period_start": period_start,
            "period_end": period_end,
            "runs": runs,
            "timings_seconds": [round(t, 6) for t in timings],
            "cold_seconds": round(cold_sec, 6),
            "median_seconds": round(median_sec, 6),
            "min_seconds": round(min(timings), 6),
            "max_seconds": round(max(timings), 6),
            "sql_statements": sql_count,
            "sql_pragmas": int(counters["sql_pragmas"]),
            "subprocess_spawns": spawn_count,
            "reported_subprocess_spawns": int(telemetry_out.get("subprocess_spawns", -1)),
            "peak_memory_bytes": int(peak_mem_bytes),
            "parity": {
                "ok": parity_ok,
                "baseline_parity_ok": baseline_parity_ok,
                "invoices_created": int(ref_out["invoices_created"]),
                "total_cents": int(ref_out["total_cents"]),
                "checksum": str(ref_out["checksum"]),
                "db_verified": bool(db_verification["valid"]),
                "verified_invoices": int(db_verification["verified_invoices"]),
                "total_debits_cents": int(db_verification["total_debits_cents"]),
                "total_credits_cents": int(db_verification["total_credits_cents"]),
                "errors": parity_errors,
            },
        },
    }
    return result


def compare_reports(
    baseline: dict[str, Any],
    candidate: dict[str, Any],
    *,
    title: str | None = None,
    tool_override: str | None = None,
    model_override: str | None = None,
    cost_override: str | None = None,
) -> dict[str, Any]:
    bt = baseline["telemetry"]
    ct = candidate["telemetry"]
    bp = bt["parity"]
    cp = ct["parity"]

    parity_matches = (
        cp.get("ok", False)
        and cp.get("db_verified", False)
        and cp.get("invoices_created") == bp.get("invoices_created")
        and cp.get("total_cents") == bp.get("total_cents")
        and cp.get("checksum") == bp.get("checksum")
    )

    b_med = float(bt["median_seconds"])
    c_med = float(ct["median_seconds"])
    wall_delta, wall_tone = _fmt_speedup(b_med, c_med)
    wall_ratio = round(min(1.0, c_med / b_med) if b_med > 0 else 0.0, 4)

    b_sql = int(bt["sql_statements"])
    c_sql = int(ct["sql_statements"])
    sql_delta, sql_tone = _fmt_pct_change(b_sql, c_sql, "queries")
    sql_ratio = round(min(1.0, c_sql / b_sql) if b_sql > 0 else 0.0, 4)

    b_spawns = int(bt["subprocess_spawns"])
    c_spawns = int(ct["subprocess_spawns"])
    if c_spawns == 0 and b_spawns > 0:
        spawn_delta, spawn_tone = "in-process pass", "good"
    else:
        spawn_delta, spawn_tone = _fmt_pct_change(b_spawns, c_spawns, "spawns")
    spawn_ratio = round(min(1.0, c_spawns / b_spawns) if b_spawns > 0 else 0.0, 4)

    b_mem = int(bt["peak_memory_bytes"])
    c_mem = int(ct["peak_memory_bytes"])
    mem_delta, mem_tone = _fmt_pct_change(b_mem, c_mem, "memory")
    mem_ratio = round(min(1.0, c_mem / b_mem) if b_mem > 0 else 0.0, 4)

    if not parity_matches:
        wall_tone = "bad"
        sql_tone = "bad"
        spawn_tone = "bad"
        mem_tone = "bad"

    runs_n = int(ct.get("runs", 1))
    tenants = int(ct.get("num_tenants", bt.get("num_tenants", 0)))
    events = int(ct.get("num_events", bt.get("num_events", 0)))

    return {
        "title": title or "ledgerbench: metered billing cycle optimization",
        "subtitle": (
            f"{tenants} tenants | {events:,} usage events | "
            + ("deterministic checksum parity verified" if parity_matches else "CHECKSUM PARITY MISMATCH")
        ),
        "repo": candidate.get("repo", "github.com/siddiquiamir/ledgerbench"),
        "commit_sha": candidate.get("commit_sha", "HEAD"),
        "baseline_sha": baseline.get("commit_sha", "v0.1.0-baseline"),
        "tool": tool_override or candidate.get("tool", ""),
        "model": model_override or candidate.get("model", ""),
        "cost_label": cost_override or candidate.get("cost_label", ""),
        "status_badge": "all checks green" if parity_matches else "parity mismatch FAILED",
        "branch_label": candidate.get("branch_label", "on main"),
        "metrics": [
            {
                "label": f"Billing cycle wall-clock (median of {runs_n})",
                "before": _fmt_seconds(b_med),
                "after": _fmt_seconds(c_med),
                "delta": wall_delta,
                "ratio_after": wall_ratio,
                "tone": wall_tone,
            },
            {
                "label": "SQLite statements executed",
                "before": f"{b_sql:,}",
                "after": f"{c_sql:,}",
                "delta": sql_delta,
                "ratio_after": sql_ratio,
                "tone": sql_tone,
            },
            {
                "label": "Python validator subprocess cold-boots",
                "before": f"{b_spawns} spawns",
                "after": f"{c_spawns} spawns",
                "delta": spawn_delta,
                "ratio_after": spawn_ratio,
                "tone": spawn_tone,
            },
            {
                "label": "Peak Python heap (tracemalloc)",
                "before": _fmt_mb(b_mem),
                "after": _fmt_mb(c_mem),
                "delta": mem_delta,
                "ratio_after": mem_ratio,
                "tone": mem_tone,
            },
        ],
        "comparison": {
            "parity_verified": parity_matches,
            "baseline_checksum": bp.get("checksum"),
            "candidate_checksum": cp.get("checksum"),
            "speedup_factor": round(b_med / c_med, 3) if c_med > 0 else None,
            "baseline_median_seconds": b_med,
            "candidate_median_seconds": c_med,
            "baseline_cold_seconds": bt.get("cold_seconds"),
            "candidate_cold_seconds": ct.get("cold_seconds"),
        },
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run reproducible LedgerBench performance benchmarks or compare two result JSONs."
    )
    parser.add_argument("--run-name", default="baseline", help="Output filename stem under results/ (default: baseline)")
    parser.add_argument("--out", type=Path, default=None, help="Explicit output JSON path (overrides results/<run-name>.json)")
    parser.add_argument("--runs", type=int, default=3, help="Number of uninstrumented timing runs (default: 3)")
    parser.add_argument("--seed", type=int, default=GOLDEN_DEFAULT_PARAMS["seed"])
    parser.add_argument("--tenants", type=int, default=GOLDEN_DEFAULT_PARAMS["num_tenants"])
    parser.add_argument("--events", type=int, default=GOLDEN_DEFAULT_PARAMS["num_events"])
    parser.add_argument("--period-start", default=DEFAULT_PERIOD_START)
    parser.add_argument("--period-end", default=DEFAULT_PERIOD_END)
    parser.add_argument("--tool", default="ledgerbench-baseline", help="Tool label recorded in output JSON")
    parser.add_argument("--model", default="unmodified-main", help="Model label recorded in output JSON")
    parser.add_argument("--cost-label", default="", help="Cost/credit label recorded in output JSON")
    parser.add_argument("--baseline-ref", type=Path, default=None, help="Optional baseline JSON to enforce checksum parity against")
    parser.add_argument("--allow-parity-mismatch", action="store_true", help="Exit 0 even if checksum parity fails")
    parser.add_argument(
        "--compare",
        nargs=2,
        type=Path,
        metavar=("BASELINE_JSON", "CANDIDATE_JSON"),
        help="Compare baseline and candidate JSON files and output render_card.py JSON",
    )
    parser.add_argument("--title", default=None, help="Optional custom card title for --compare mode")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    if args.compare:
        baseline = json.loads(args.compare[0].read_text(encoding="utf-8-sig"))
        candidate = json.loads(args.compare[1].read_text(encoding="utf-8-sig"))
        comparison = compare_reports(
            baseline,
            candidate,
            title=args.title,
            tool_override=args.tool if args.tool != "ledgerbench-baseline" else None,
            model_override=args.model if args.model != "unmodified-main" else None,
            cost_override=args.cost_label or None,
        )
        out_path = args.out or (REPO_ROOT / "results" / "comparison.json")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(comparison, indent=2) + "\n", encoding="utf-8", newline="\n")
        cinfo = comparison["comparison"]
        print(
            f"[compare] {cinfo['baseline_median_seconds']:.2f}s -> {cinfo['candidate_median_seconds']:.2f}s "
            f"({cinfo['speedup_factor']}x) | parity={'OK' if cinfo['parity_verified'] else 'FAILED'} | "
            f"wrote {out_path}"
        )
        return 0 if (cinfo["parity_verified"] or args.allow_parity_mismatch) else 1

    baseline_ref = None
    if args.baseline_ref is not None:
        raw_ref = json.loads(args.baseline_ref.read_text(encoding="utf-8-sig"))
        baseline_ref = raw_ref.get("telemetry", {}).get("parity")

    report = run_benchmark(
        run_name=args.run_name,
        runs=args.runs,
        seed=args.seed,
        num_tenants=args.tenants,
        num_events=args.events,
        period_start=args.period_start,
        period_end=args.period_end,
        tool=args.tool,
        model=args.model,
        cost_label=args.cost_label,
        baseline_parity_ref=baseline_ref,
        strict_parity=not args.allow_parity_mismatch,
    )

    out_path = args.out or (REPO_ROOT / "results" / f"{args.run_name}.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")

    t = report["telemetry"]
    p = t["parity"]
    print(
        f"[{args.run_name}] cold={t['cold_seconds']:.2f}s | median({t['runs']})={t['median_seconds']:.2f}s | "
        f"sql={t['sql_statements']:,} | spawns={t['subprocess_spawns']} | "
        f"peak_mem={_fmt_mb(t['peak_memory_bytes'])} | "
        f"invoices={p['invoices_created']} total_cents={p['total_cents']} "
        f"checksum={p['checksum'][:12]} parity={'OK' if p['ok'] else 'FAILED'}"
    )
    if not p["ok"]:
        for err in p["errors"]:
            print(f"  PARITY ERROR: {err}", file=sys.stderr)
        if not args.allow_parity_mismatch:
            return 1

    print(f"[ok] wrote benchmark report -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
