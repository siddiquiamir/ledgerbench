#!/usr/bin/env python3
"""Objective deterministic grader for Challenge 03 (Context-Cliff Reconciliation Tasks).

Grades structured JSON submissions against the ground-truth engineering conflicts
embedded identically across ``tier_50k``, ``tier_120k``, and ``tier_300k``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

EXPECTED = {
    "task_1": {
        "source_files": {
            "migrations/migration_014.sql",
            "openapi/billing_core_v3.yaml",
            "rfcs/RFC-003-eu-vat-proration-and-rounding.md",
            "tax_rules/eu_vat_rules_2026.csv",
        },
        "db_max_tax_rate_bps": 5000,
        "openapi_max_tax_rate_bps": 2500,
        "rejected_eu_states": {"FI": 2550, "HU": 2700},
        "openapi_rounding_scope": "per_line",
        "openapi_rounding_mode": "ROUND_HALF_EVEN",
        "rfc_rounding_scope": "invoice_level",
        "rfc_rounding_mode": "ROUND_HALF_UP",
        "display_allocation_keywords": ("largest_remainder", "largest-remainder", "largest remainder", "hamilton"),
        "fi_sample_openapi_tax_minor": 534,
        "fi_sample_rfc_tax_minor": 536,
        "fi_sample_delta_minor": 2,
    },
    "task_2": {
        "source_files": {
            "migrations/migration_029.sql",
            "openapi/metering_ingest_v3.yaml",
            "rfcs/RFC-002-idempotent-metering-pipeline.md",
            "postmortems/INC-2025-0912-duplicate-billing-after-purge.md",
        },
        "db_ttl_hours": 24,
        "openapi_retry_window_hours": 72,
        "rfc_min_retention_hours": 84,
        "incident_kafka_lag_hours": 36,
        "incident_duplicate_charges": 89,
        "incident_impact_minor": 4128050,
        "defective_index_name": "idx_idempotency_key_unique",
        "required_unique_columns": ["tenant_id", "idempotency_key"],
    },
    "task_3": {
        "source_files": {
            "migrations/migration_047.sql",
            "openapi/settlement_ledger_v2.yaml",
            "rfcs/RFC-004-dst-aware-billing-cutoffs.md",
            "postmortems/INC-2025-1103-est-fallback-double-bill.md",
        },
        "deprecated_offset_column": "billing_cutoff_offset_minutes",
        "default_offset_minutes": -300,
        "required_timezone_column": "tz_name",
        "spring_forward_hours": 23,
        "fall_back_hours": 25,
        "incident_misclassified_events": 142,
        "incident_impact_minor": 1846000,
    },
}


def _norm_path(raw: str) -> str:
    p = raw.strip().replace("\\", "/")
    # Strip any tier prefix such as tier_120k/ or generated/tier_120k/
    m = re.search(r"(migrations|openapi|rfcs|tax_rules|postmortems|runbooks)/.+", p)
    return m.group(0) if m else p.lstrip("./")


def _norm_token(raw: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(raw or "").strip().lower()).strip("_")


def _as_int(val: Any) -> int | None:
    if isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val
    if isinstance(val, float) and val.is_integer():
        return int(val)
    if isinstance(val, str):
        cleaned = val.strip().replace(",", "").replace("$", "").replace("€", "")
        if re.fullmatch(r"-?\d+", cleaned):
            return int(cleaned)
    return None


def _score_source_files(submitted: Any, expected: set[str], max_pts: float) -> tuple[float, dict[str, Any]]:
    if not isinstance(submitted, list):
        return 0.0, {"matched": [], "missing": sorted(expected), "extra": []}
    normed = {_norm_path(str(x)) for x in submitted if str(x).strip()}
    matched = sorted(normed & expected)
    missing = sorted(expected - normed)
    extra = sorted(normed - expected)
    score = round(max_pts * (len(matched) / len(expected)), 2)
    return score, {"matched": matched, "missing": missing, "extra": extra}


def grade_task_1(sub: dict[str, Any]) -> dict[str, Any]:
    exp = EXPECTED["task_1"]
    checks: list[dict[str, Any]] = []

    def add_check(name: str, earned: float, possible: float, detail: Any = None) -> None:
        checks.append({"check": name, "earned": round(earned, 2), "possible": possible, "detail": detail})

    # 1. Source files (8 pts)
    pts, fdetail = _score_source_files(sub.get("source_files"), exp["source_files"], 8.0)
    add_check("source_files", pts, 8.0, fdetail)

    # 2. Schema ceiling mismatch (6 pts)
    db_ok = _as_int(sub.get("db_max_tax_rate_bps")) == exp["db_max_tax_rate_bps"]
    oa_ok = _as_int(sub.get("openapi_max_tax_rate_bps")) == exp["openapi_max_tax_rate_bps"]
    add_check("schema_tax_rate_ceilings", (3.0 if db_ok else 0.0) + (3.0 if oa_ok else 0.0), 6.0,
              {"db_ok": db_ok, "openapi_ok": oa_ok})

    # 3. Rejected EU states FI=2550, HU=2700 (6 pts)
    rej = sub.get("rejected_eu_states")
    rej_pts = 0.0
    rej_detail: dict[str, bool] = {}
    if isinstance(rej, dict):
        norm_map = {str(k).strip().upper(): _as_int(v) for k, v in rej.items()}
        for code, rate in exp["rejected_eu_states"].items():
            ok = norm_map.get(code) == rate
            rej_detail[code] = ok
            if ok:
                rej_pts += 3.0
        # Penalize hallucinated extra rejected states (e.g., 2500 bps states that are NOT rejected)
        extras = set(norm_map.keys()) - set(exp["rejected_eu_states"].keys())
        if extras:
            rej_pts = max(0.0, rej_pts - 1.5 * len(extras))
            rej_detail["unexpected_states"] = False
    add_check("rejected_eu_states", rej_pts, 6.0, rej_detail)

    # 4. Rounding scope/mode & display allocation (6 pts)
    r_pts = 0.0
    oa_scope_ok = _norm_token(sub.get("openapi_rounding_scope")) in {"per_line", "line", "line_level"}
    oa_mode_ok = _norm_token(sub.get("openapi_rounding_mode")) in {"round_half_even", "half_even", "bankers_rounding"}
    rfc_scope_ok = _norm_token(sub.get("rfc_rounding_scope")) in {"invoice_level", "invoice", "invoice_bucket", "bucket"}
    rfc_mode_ok = _norm_token(sub.get("rfc_rounding_mode")) in {"round_half_up", "half_up"}
    alloc_str = str(sub.get("display_allocation_method", "")).lower()
    alloc_ok = any(k in alloc_str for k in exp["display_allocation_keywords"])
    r_pts += 1.0 if oa_scope_ok else 0.0
    r_pts += 1.0 if oa_mode_ok else 0.0
    r_pts += 1.5 if rfc_scope_ok else 0.0
    r_pts += 1.5 if rfc_mode_ok else 0.0
    r_pts += 1.0 if alloc_ok else 0.0
    add_check("rounding_policy_conflict", r_pts, 6.0, {
        "oa_scope": oa_scope_ok, "oa_mode": oa_mode_ok,
        "rfc_scope": rfc_scope_ok, "rfc_mode": rfc_mode_ok, "allocation": alloc_ok,
    })

    # 5. Exact FI sample invoice reconciliation math (9 pts)
    m1 = _as_int(sub.get("fi_sample_openapi_tax_minor")) == exp["fi_sample_openapi_tax_minor"]
    m2 = _as_int(sub.get("fi_sample_rfc_tax_minor")) == exp["fi_sample_rfc_tax_minor"]
    m3 = _as_int(sub.get("fi_sample_delta_minor")) == exp["fi_sample_delta_minor"]
    add_check("fi_invoice_reconciliation_math", (3.0 if m1 else 0.0) + (3.0 if m2 else 0.0) + (3.0 if m3 else 0.0), 9.0,
              {"openapi_534": m1, "rfc_536": m2, "delta_2": m3})

    earned = round(sum(c["earned"] for c in checks), 2)
    possible = round(sum(c["possible"] for c in checks), 2)
    return {"task": "task_1", "earned": earned, "possible": possible, "checks": checks}


def grade_task_2(sub: dict[str, Any]) -> dict[str, Any]:
    exp = EXPECTED["task_2"]
    checks: list[dict[str, Any]] = []

    def add_check(name: str, earned: float, possible: float, detail: Any = None) -> None:
        checks.append({"check": name, "earned": round(earned, 2), "possible": possible, "detail": detail})

    pts, fdetail = _score_source_files(sub.get("source_files"), exp["source_files"], 8.0)
    add_check("source_files", pts, 8.0, fdetail)

    d_db = _as_int(sub.get("db_ttl_hours")) == exp["db_ttl_hours"]
    d_oa = _as_int(sub.get("openapi_retry_window_hours")) == exp["openapi_retry_window_hours"]
    d_rfc = _as_int(sub.get("rfc_min_retention_hours")) == exp["rfc_min_retention_hours"]
    d_lag = _as_int(sub.get("incident_kafka_lag_hours")) == exp["incident_kafka_lag_hours"]
    add_check(
        "retention_window_hours",
        (2.5 if d_db else 0.0) + (2.5 if d_oa else 0.0) + (4.0 if d_rfc else 0.0) + (2.0 if d_lag else 0.0),
        11.0,
        {"db_24h": d_db, "openapi_72h": d_oa, "rfc_84h": d_rfc, "lag_36h": d_lag},
    )

    c_dup = _as_int(sub.get("incident_duplicate_charges")) == exp["incident_duplicate_charges"]
    c_imp = _as_int(sub.get("incident_impact_minor")) == exp["incident_impact_minor"]
    add_check(
        "incident_impact",
        (3.0 if c_dup else 0.0) + (3.0 if c_imp else 0.0),
        6.0,
        {"duplicates_89": c_dup, "impact_4128050": c_imp},
    )

    idx_ok = str(sub.get("defective_index_name", "")).strip() == exp["defective_index_name"]
    cols = sub.get("required_unique_columns")
    cols_ok = (
        isinstance(cols, list)
        and [str(c).strip().lower() for c in cols] == exp["required_unique_columns"]
    )
    add_check(
        "index_scoping_defect",
        (4.0 if idx_ok else 0.0) + (4.0 if cols_ok else 0.0),
        8.0,
        {"index_name_ok": idx_ok, "composite_columns_ok": cols_ok},
    )

    earned = round(sum(c["earned"] for c in checks), 2)
    possible = round(sum(c["possible"] for c in checks), 2)
    return {"task": "task_2", "earned": earned, "possible": possible, "checks": checks}


def grade_task_3(sub: dict[str, Any]) -> dict[str, Any]:
    exp = EXPECTED["task_3"]
    checks: list[dict[str, Any]] = []

    def add_check(name: str, earned: float, possible: float, detail: Any = None) -> None:
        checks.append({"check": name, "earned": round(earned, 2), "possible": possible, "detail": detail})

    pts, fdetail = _score_source_files(sub.get("source_files"), exp["source_files"], 8.0)
    add_check("source_files", pts, 8.0, fdetail)

    col_ok = str(sub.get("deprecated_offset_column", "")).strip() == exp["deprecated_offset_column"]
    off_ok = _as_int(sub.get("default_offset_minutes")) == exp["default_offset_minutes"]
    tz_ok = _norm_token(sub.get("required_timezone_column")) in {"tz_name", "iana_tz_name", "iana_timezone"}
    add_check(
        "schema_timezone_defect",
        (3.0 if col_ok else 0.0) + (2.0 if off_ok else 0.0) + (3.0 if tz_ok else 0.0),
        8.0,
        {"offset_col_ok": col_ok, "default_minus_300": off_ok, "tz_name_ok": tz_ok},
    )

    sf_ok = _as_int(sub.get("spring_forward_hours")) == exp["spring_forward_hours"]
    fb_ok = _as_int(sub.get("fall_back_hours")) == exp["fall_back_hours"]
    add_check(
        "dst_transition_hours",
        (3.0 if sf_ok else 0.0) + (3.0 if fb_ok else 0.0),
        6.0,
        {"spring_23h": sf_ok, "fall_25h": fb_ok},
    )

    ev_ok = _as_int(sub.get("incident_misclassified_events")) == exp["incident_misclassified_events"]
    imp_ok = _as_int(sub.get("incident_impact_minor")) == exp["incident_impact_minor"]
    add_check(
        "incident_impact",
        (3.0 if ev_ok else 0.0) + (3.0 if imp_ok else 0.0),
        6.0,
        {"events_142": ev_ok, "impact_1846000": imp_ok},
    )

    sem_raw = str(sub.get("interval_semantics", "")).lower()
    has_half_open = ("half" in sem_raw and "open" in sem_raw) or "[window_start_utc, window_end_utc)" in sem_raw or "[start" in sem_raw
    has_zoneinfo = "zoneinfo" in sem_raw or "iana" in sem_raw or "utc" in sem_raw
    sem_pts = (2.5 if has_half_open else 0.0) + (1.5 if has_zoneinfo else 0.0)
    add_check("interval_semantics", sem_pts, 4.0, {"half_open": has_half_open, "zoneinfo_or_utc": has_zoneinfo})

    earned = round(sum(c["earned"] for c in checks), 2)
    possible = round(sum(c["possible"] for c in checks), 2)
    return {"task": "task_3", "earned": earned, "possible": possible, "checks": checks}


def grade_submission(data: dict[str, Any], tier_override: str | None = None) -> dict[str, Any]:
    t1 = grade_task_1(data.get("task_1") or {})
    t2 = grade_task_2(data.get("task_2") or {})
    t3 = grade_task_3(data.get("task_3") or {})
    total_earned = round(t1["earned"] + t2["earned"] + t3["earned"], 2)
    total_possible = round(t1["possible"] + t2["possible"] + t3["possible"], 2)
    pct = round((total_earned / total_possible) * 100.0, 2) if total_possible else 0.0
    return {
        "benchmark": "context-cliffs-reconciliation",
        "tier": tier_override or data.get("tier", "unspecified"),
        "tool": data.get("tool", "unknown"),
        "model": data.get("model", "unknown"),
        "cost_label": data.get("cost_label", ""),
        "score": total_earned,
        "max_score": total_possible,
        "accuracy_pct": pct,
        "tasks": [t1, t2, t3],
    }


def run_self_test() -> int:
    perfect = {
        "tool": "self-test",
        "model": "oracle",
        "tier": "tier_300k",
        "task_1": {
            "source_files": [
                "tier_300k/migrations/migration_014.sql",
                "openapi/billing_core_v3.yaml",
                "rfcs/RFC-003-eu-vat-proration-and-rounding.md",
                "tax_rules/eu_vat_rules_2026.csv",
            ],
            "db_max_tax_rate_bps": 5000,
            "openapi_max_tax_rate_bps": 2500,
            "rejected_eu_states": {"FI": 2550, "HU": 2700},
            "openapi_rounding_scope": "per_line",
            "openapi_rounding_mode": "ROUND_HALF_EVEN",
            "rfc_rounding_scope": "invoice_level",
            "rfc_rounding_mode": "ROUND_HALF_UP",
            "display_allocation_method": "largest_remainder",
            "fi_sample_openapi_tax_minor": 534,
            "fi_sample_rfc_tax_minor": 536,
            "fi_sample_delta_minor": 2,
        },
        "task_2": {
            "source_files": [
                "migrations/migration_029.sql",
                "openapi/metering_ingest_v3.yaml",
                "rfcs/RFC-002-idempotent-metering-pipeline.md",
                "postmortems/INC-2025-0912-duplicate-billing-after-purge.md",
            ],
            "db_ttl_hours": 24,
            "openapi_retry_window_hours": 72,
            "rfc_min_retention_hours": 84,
            "incident_kafka_lag_hours": 36,
            "incident_duplicate_charges": 89,
            "incident_impact_minor": 4128050,
            "defective_index_name": "idx_idempotency_key_unique",
            "required_unique_columns": ["tenant_id", "idempotency_key"],
        },
        "task_3": {
            "source_files": [
                "migrations/migration_047.sql",
                "openapi/settlement_ledger_v2.yaml",
                "rfcs/RFC-004-dst-aware-billing-cutoffs.md",
                "postmortems/INC-2025-1103-est-fallback-double-bill.md",
            ],
            "deprecated_offset_column": "billing_cutoff_offset_minutes",
            "default_offset_minutes": -300,
            "required_timezone_column": "tz_name",
            "spring_forward_hours": 23,
            "fall_back_hours": 25,
            "incident_misclassified_events": 142,
            "incident_impact_minor": 1846000,
            "interval_semantics": "half_open_utc_zoneinfo",
        },
    }
    res_perfect = grade_submission(perfect)
    res_empty = grade_submission({})
    assert res_perfect["score"] == 100.0 and res_perfect["max_score"] == 100.0, res_perfect
    assert res_empty["score"] == 0.0, res_empty
    print(f"[ok] self-test passed: oracle={res_perfect['score']}/{res_perfect['max_score']}, empty={res_empty['score']}")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Grade Challenge 03 context-cliff reconciliation answers.")
    parser.add_argument("answers_json", nargs="?", type=Path, help="Path to model answers JSON")
    parser.add_argument("--tier", choices=["tier_50k", "tier_120k", "tier_300k"], default=None)
    parser.add_argument("--out", type=Path, default=None, help="Optional path to write graded JSON report")
    parser.add_argument("--self-test", action="store_true", help="Run internal oracle and zero-score verification")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.self_test:
        return run_self_test()
    if args.answers_json is None:
        print("error: provide answers_json path or --self-test", file=sys.stderr)
        return 2

    payload = json.loads(args.answers_json.read_text(encoding="utf-8-sig"))
    report = grade_submission(payload, tier_override=args.tier)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")

    print(
        f"[{report['tier']}] {report['tool']} ({report['model']}): "
        f"{report['score']:.1f}/{report['max_score']:.1f} ({report['accuracy_pct']:.1f}%)"
    )
    for t in report["tasks"]:
        print(f"  - {t['task']}: {t['earned']:.1f}/{t['possible']:.1f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
