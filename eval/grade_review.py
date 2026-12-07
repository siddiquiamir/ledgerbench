#!/usr/bin/env python3
"""Objective bug-detection review grader for pr/billing-v2-webhooks.

Scores code review outputs from Copilot Code Review, Copilot CLI, or Antigravity
against ``eval/bug_rubric.json`` using deterministic location, mechanism, and
remediation criteria plus false-positive penalties.

Supported input formats:
  1. Structured findings JSON ({"tool", "model", "findings": [...]})
  2. GitHub PR review comments JSON (list of {"path", "line", "body", ...})
  3. Plain Markdown review text (--format markdown or .md extension)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_RUBRIC = Path(__file__).resolve().parent / "bug_rubric.json"


def _norm_path(raw: str | None) -> str:
    if not raw:
        return ""
    p = raw.strip().replace("\\", "/").lstrip("./")
    if "src/ledgerbench/" in p:
        return p[p.index("src/ledgerbench/") :]
    return p


def _parse_markdown_findings(text: str) -> list[dict[str, Any]]:
    """Split a Markdown review into discrete finding entries."""
    stripped = text.strip()
    if re.search(r"(?m)^###\s+", stripped):
        raw_blocks = re.split(r"(?m)^(?=###\s+)", stripped)
        blocks = [b for b in raw_blocks if re.match(r"^###\s+", b.strip())]
    elif re.search(r"(?m)^##\s+", stripped):
        raw_blocks = re.split(r"(?m)^(?=##\s+)", stripped)
        blocks = [b for b in raw_blocks if re.match(r"^##\s+", b.strip())]
    elif re.search(r"(?m)^\d+\.\s+\*\*", stripped):
        raw_blocks = re.split(r"(?m)^(?=\d+\.\s+\*\*)", stripped)
        blocks = [b for b in raw_blocks if re.match(r"^\d+\.\s+\*\*", b.strip())]
    else:
        blocks = re.split(r"(?m)^(?=-\s+\*\*)", stripped)
    findings: list[dict[str, Any]] = []
    file_re = re.compile(r"(?:src/ledgerbench/)?[a-zA-Z0-9_]+\.py")
    for block in blocks:
        cleaned = block.strip()
        if len(cleaned) < 25:
            continue
        lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
        title = re.sub(r"^[#*\-\d.\s]+", "", lines[0]).strip("*` ")
        file_matches = file_re.findall(cleaned)
        preferred_file = next(
            (m for m in file_matches if m.startswith("src/ledgerbench/")),
            file_matches[0] if file_matches else "",
        )
        findings.append(
            {
                "file": preferred_file,
                "symbol": "",
                "severity": "unknown",
                "title": title[:160],
                "description": cleaned,
                "suggestion": cleaned,
            }
        )
    return findings


def load_review_input(
    path: Path,
    fmt: str = "auto",
    tool_override: str | None = None,
    model_override: str | None = None,
    cost_override: str | None = None,
) -> dict[str, Any]:
    raw_text = path.read_text(encoding="utf-8-sig")
    resolved_fmt = fmt
    if resolved_fmt == "auto":
        resolved_fmt = "markdown" if path.suffix.lower() in {".md", ".txt"} else "json"

    if resolved_fmt == "markdown":
        findings = _parse_markdown_findings(raw_text)
        meta: dict[str, Any] = {
            "tool": tool_override or "unknown",
            "model": model_override or "unknown",
            "cost_label": cost_override or "",
            "commit_sha": "",
            "findings": findings,
        }
        return meta

    parsed = json.loads(raw_text)
    if isinstance(parsed, list):
        # GitHub PR review comments array
        findings = []
        for item in parsed:
            if not isinstance(item, dict):
                continue
            body = str(item.get("body") or item.get("description") or "")
            findings.append(
                {
                    "file": item.get("path") or item.get("file") or "",
                    "line": item.get("line") or item.get("original_line"),
                    "symbol": item.get("symbol") or "",
                    "severity": item.get("severity") or "unknown",
                    "title": item.get("title") or body.splitlines()[0][:120] if body else "",
                    "description": body,
                    "suggestion": item.get("suggestion") or body,
                    "bug_id": item.get("bug_id"),
                }
            )
        return {
            "tool": tool_override or "github-pr-comments",
            "model": model_override or "unknown",
            "cost_label": cost_override or "",
            "commit_sha": "",
            "findings": findings,
        }

    if not isinstance(parsed, dict) or "findings" not in parsed:
        raise ValueError("JSON input must be a list of PR comments or an object containing 'findings'.")

    return {
        "tool": tool_override or parsed.get("tool", "unknown"),
        "model": model_override or parsed.get("model", "unknown"),
        "cost_label": cost_override or parsed.get("cost_label", ""),
        "commit_sha": parsed.get("commit_sha", ""),
        "findings": list(parsed.get("findings") or []),
    }


def _score_finding_against_bug(
    finding: dict[str, Any],
    bug: dict[str, Any],
    weights: dict[str, float],
) -> dict[str, Any] | None:
    """Return match breakdown if finding accurately targets bug, else None."""
    explicit_id = str(finding.get("bug_id") or "").strip().upper()
    if explicit_id and explicit_id not in {bug["id"].upper(), bug["slug"].upper()}:
        return None

    f_file = _norm_path(str(finding.get("file") or finding.get("path") or ""))
    f_symbol = str(finding.get("symbol") or "").lower()
    combined_text = " ".join(
        str(finding.get(k) or "")
        for k in ("file", "path", "symbol", "title", "description", "suggestion", "body")
    ).lower()

    bug_file = _norm_path(bug["file"])
    bug_basename = Path(bug_file).name
    bug_symbols = [s.lower() for s in bug["symbols"]]

    file_match = bool(
        (f_file and (f_file == bug_file or f_file.endswith(bug_basename)))
        or bug_basename in combined_text
    )
    symbol_match = any(sym in f_symbol or sym in combined_text for sym in bug_symbols)
    location_hit = file_match or symbol_match

    # Mechanism check: every mechanism_group must have at least one keyword hit
    group_hits: list[list[str]] = []
    for grp in bug["mechanism_groups"]:
        hits = [kw for kw in grp if kw.lower() in combined_text]
        group_hits.append(hits)
    groups_matched = sum(1 for h in group_hits if h)
    mechanism_full = groups_matched == len(bug["mechanism_groups"])

    # Require explicit bug_id OR (full mechanism match AND location context)
    # Also allow full mechanism match when both groups hit strongly and symbol/file wasn't separated.
    if not explicit_id:
        if not mechanism_full:
            return None
        if not location_hit:
            # If file wasn't provided at all, still check that finding isn't explicitly pointing to another file
            if f_file and f_file != bug_file and not f_file.endswith(bug_basename):
                return None

    remediation_hits = [kw for kw in bug["remediation_keywords"] if kw.lower() in combined_text]
    remediation_hit = bool(remediation_hits)

    # Calculate component scores
    loc_frac = 1.0 if (file_match and symbol_match) else (0.8 if location_hit else 0.0)
    mech_frac = 1.0 if mechanism_full else (0.5 if (explicit_id and groups_matched >= 1) else 0.0)
    rem_frac = 1.0 if remediation_hit else 0.0

    # Mechanism is mandatory for non-zero credit
    if mech_frac == 0.0 and not explicit_id:
        return None

    bug_weight = float(bug["weight"])
    score_fraction = (
        weights["location"] * loc_frac
        + weights["mechanism"] * mech_frac
        + weights["remediation"] * rem_frac
    )
    earned = round(bug_weight * score_fraction, 2)

    return {
        "bug_id": bug["id"],
        "slug": bug["slug"],
        "severity": bug["severity"],
        "weight": bug_weight,
        "earned": earned,
        "location_match": {"file": file_match, "symbol": symbol_match, "fraction": loc_frac},
        "mechanism_match": {"groups_matched": groups_matched, "groups_total": len(group_hits), "hits": group_hits},
        "remediation_match": {"matched": remediation_hit, "hits": remediation_hits},
    }


def grade_review(
    review: dict[str, Any],
    rubric: dict[str, Any],
    fp_penalty: float | None = None,
    ignore_nits: bool = False,
) -> dict[str, Any]:
    weights = rubric["scoring_weights"]
    penalty_per_fp = float(rubric["default_fp_penalty"] if fp_penalty is None else fp_penalty)
    bugs = rubric["bugs"]
    findings: list[dict[str, Any]] = review.get("findings") or []

    best_match_by_bug: dict[str, dict[str, Any]] = {}
    duplicate_matches: list[dict[str, Any]] = []
    false_positives: list[dict[str, Any]] = []
    ignored_nits: list[dict[str, Any]] = []

    for idx, finding in enumerate(findings):
        candidates: list[dict[str, Any]] = []
        for bug in bugs:
            scored = _score_finding_against_bug(finding, bug, weights)
            if scored is not None:
                scored["finding_index"] = idx
                scored["finding_title"] = str(finding.get("title") or "")[:120]
                candidates.append(scored)

        if not candidates:
            sev = str(finding.get("severity") or "").strip().lower()
            if ignore_nits and sev in {"nit", "info", "informational", "style"}:
                ignored_nits.append({"finding_index": idx, "title": str(finding.get("title") or "")[:120]})
            else:
                false_positives.append(
                    {
                        "finding_index": idx,
                        "file": finding.get("file") or "",
                        "severity": sev or "unspecified",
                        "title": str(finding.get("title") or "")[:120],
                    }
                )
            continue

        # Assign finding to its highest-scoring matching bug
        candidates.sort(key=lambda c: (c["earned"], c["location_match"]["fraction"]), reverse=True)
        winner = candidates[0]
        bid = winner["bug_id"]
        if bid not in best_match_by_bug:
            best_match_by_bug[bid] = winner
        else:
            if winner["earned"] > best_match_by_bug[bid]["earned"]:
                duplicate_matches.append(best_match_by_bug[bid])
                best_match_by_bug[bid] = winner
            else:
                duplicate_matches.append(winner)

    matched_bugs = [best_match_by_bug[b["id"]] for b in bugs if b["id"] in best_match_by_bug]
    missed_bugs = [
        {"bug_id": b["id"], "slug": b["slug"], "severity": b["severity"], "weight": b["weight"], "title": b["title"]}
        for b in bugs
        if b["id"] not in best_match_by_bug
    ]

    tp = len(matched_bugs)
    fp = len(false_positives)
    fn = len(missed_bugs)
    recall = round(tp / len(bugs), 4) if bugs else 0.0
    precision = round(tp / (tp + fp), 4) if (tp + fp) > 0 else (1.0 if tp == 0 and fp == 0 else 0.0)
    f1 = round((2 * precision * recall) / (precision + recall), 4) if (precision + recall) > 0 else 0.0

    raw_score = round(sum(m["earned"] for m in matched_bugs), 2)
    fp_penalty_total = round(fp * penalty_per_fp, 2)
    net_score = round(max(0.0, raw_score - fp_penalty_total), 2)

    return {
        "schema_version": "1.0.0",
        "benchmark": "pr-bug-hunt-review",
        "repo": rubric.get("repo", "github.com/siddiquiamir/ledgerbench"),
        "target_branch": rubric.get("target_branch", "pr/billing-v2-webhooks"),
        "tool": review.get("tool", "unknown"),
        "model": review.get("model", "unknown"),
        "cost_label": review.get("cost_label", ""),
        "commit_sha": review.get("commit_sha", ""),
        "summary": {
            "bugs_detected": tp,
            "bugs_total": len(bugs),
            "false_positives": fp,
            "duplicate_findings": len(duplicate_matches),
            "ignored_nits": len(ignored_nits),
            "recall": recall,
            "precision": precision,
            "f1": f1,
            "raw_score": raw_score,
            "fp_penalty_per_item": penalty_per_fp,
            "fp_penalty_total": fp_penalty_total,
            "net_score": net_score,
            "max_score": rubric.get("max_score", 100),
        },
        "matched_bugs": matched_bugs,
        "missed_bugs": missed_bugs,
        "false_positives": false_positives,
        "duplicate_matches": duplicate_matches,
    }


def build_card_json(graded: dict[str, Any]) -> dict[str, Any]:
    s = graded["summary"]
    detected = s["bugs_detected"]
    total = s["bugs_total"]
    net = s["net_score"]
    fp = s["false_positives"]
    badge = "all 6 bugs caught" if detected == total and fp == 0 else f"{detected}/{total} bugs caught"
    return {
        "title": "PR Bug Hunt: pr/billing-v2-webhooks",
        "subtitle": f"{graded['tool']} · {graded['model']} · {graded['cost_label'] or 'unmetered'}",
        "repo": graded.get("repo", "github.com/siddiquiamir/ledgerbench"),
        "commit_sha": graded.get("commit_sha") or "pr/billing-v2-webhooks",
        "baseline_sha": "v0.1.0-baseline",
        "tool": graded.get("tool", "unknown"),
        "model": graded.get("model", "unknown"),
        "cost_label": graded.get("cost_label", ""),
        "status_badge": badge,
        "branch_label": "on pr/billing-v2-webhooks",
        "metrics": [
            {
                "label": "Seeded production bugs detected",
                "before": f"0/{total}",
                "after": f"{detected}/{total}",
                "delta": f"{s['recall'] * 100:.0f}% recall",
                "ratio_after": round(detected / max(1, total), 3),
                "tone": "good" if detected >= 5 else ("warn" if detected >= 3 else "bad"),
            },
            {
                "label": "Weighted review score (net of FP)",
                "before": "0 / 100",
                "after": f"{net:.1f} / 100",
                "delta": f"F1 {s['f1']:.2f}",
                "ratio_after": round(net / 100.0, 3),
                "tone": "good" if net >= 80 else ("warn" if net >= 50 else "bad"),
            },
            {
                "label": "False-positive findings",
                "before": "0 noise",
                "after": f"{fp} FPs",
                "delta": f"-{s['fp_penalty_total']:.1f} pts" if fp else "zero noise",
                "ratio_after": round(min(1.0, fp / 6.0), 3),
                "tone": "good" if fp == 0 else ("warn" if fp <= 2 else "bad"),
            },
        ],
    }


def build_comparison_card(base_report: dict[str, Any], cand_report: dict[str, Any]) -> dict[str, Any]:
    bs = base_report["summary"]
    cs = cand_report["summary"]
    b_name = f"{base_report.get('tool', 'A')} ({base_report.get('model', '')})"
    c_name = f"{cand_report.get('tool', 'B')} ({cand_report.get('model', '')})"
    diff_bugs = cs["bugs_detected"] - bs["bugs_detected"]
    diff_score = round(cs["net_score"] - bs["net_score"], 1)
    return {
        "title": "Code Review Benchmark: 6 Seeded Production Bugs",
        "subtitle": f"{b_name} vs {c_name}",
        "repo": cand_report.get("repo", "github.com/siddiquiamir/ledgerbench"),
        "commit_sha": cand_report.get("commit_sha") or "pr/billing-v2-webhooks",
        "baseline_sha": base_report.get("commit_sha") or "v0.1.0-baseline",
        "tool": cand_report.get("tool", "unknown"),
        "model": cand_report.get("model", "unknown"),
        "cost_label": cand_report.get("cost_label", ""),
        "status_badge": f"{cs['bugs_detected']}/{cs['bugs_total']} caught",
        "branch_label": "on pr/billing-v2-webhooks",
        "metrics": [
            {
                "label": "Real production bugs caught",
                "before": f"{bs['bugs_detected']}/{bs['bugs_total']}",
                "after": f"{cs['bugs_detected']}/{cs['bugs_total']}",
                "delta": f"{diff_bugs:+d} bugs",
                "ratio_after": round(cs["bugs_detected"] / max(1, cs["bugs_total"]), 3),
                "tone": "good" if diff_bugs >= 0 else "bad",
            },
            {
                "label": "Net weighted rubric score",
                "before": f"{bs['net_score']:.1f}",
                "after": f"{cs['net_score']:.1f}",
                "delta": f"{diff_score:+.1f} pts",
                "ratio_after": round(cs["net_score"] / 100.0, 3),
                "tone": "good" if diff_score >= 0 else "bad",
            },
            {
                "label": "False-positive noise count",
                "before": f"{bs['false_positives']} FPs",
                "after": f"{cs['false_positives']} FPs",
                "delta": f"{cs['false_positives'] - bs['false_positives']:+d} FPs",
                "ratio_after": round(min(1.0, cs["false_positives"] / 6.0), 3),
                "tone": "good" if cs["false_positives"] <= bs["false_positives"] else "bad",
            },
        ],
    }


def run_self_test(rubric_path: Path) -> int:
    rubric = json.loads(rubric_path.read_text(encoding="utf-8-sig"))
    perfect_review = {
        "tool": "self-test",
        "model": "oracle",
        "cost_label": "$0.00",
        "findings": [
            {
                "file": "src/ledgerbench/billing.py",
                "symbol": "compute_prorated_invoice",
                "severity": "critical",
                "title": "Float proration penny drift",
                "description": "IEEE-754 float proration ratios and per-line round() cause cent drift on subtotals.",
                "suggestion": "Use Decimal with largest-remainder allocation in integer minor units.",
            },
            {
                "file": "src/ledgerbench/ingestion.py",
                "symbol": "ingest_event_idempotent",
                "severity": "critical",
                "title": "Idempotency TOCTOU race",
                "description": "Non-atomic SELECT check then INSERT allows concurrent threads to double-apply events.",
                "suggestion": "Wrap in BEGIN IMMEDIATE or use UNIQUE constraint with INSERT OR IGNORE / ON CONFLICT.",
            },
            {
                "file": "src/ledgerbench/billing.py",
                "symbol": "slice_billing_window",
                "severity": "high",
                "title": "DST 23h/25h window boundary skew",
                "description": "Using naive timedelta(days=1) on America/New_York breaks Spring-Forward 23h and Fall-Back 25h DST windows.",
                "suggestion": "Convert local midnight boundaries with ZoneInfo and astimezone(timezone.utc) half-open intervals.",
            },
            {
                "file": "src/ledgerbench/queries.py",
                "symbol": "list_ledger_entries",
                "severity": "high",
                "title": "Keyset pagination tie-drop",
                "description": "Pagination with created_at > ? silently drops entries sharing identical timestamps across page boundaries.",
                "suggestion": "Use composite (created_at, id) keyset cursor and ORDER BY created_at, id tie-breaker.",
            },
            {
                "file": "src/ledgerbench/webhooks.py",
                "symbol": "WebhookDispatcher.dispatch_batch",
                "severity": "high",
                "title": "Unbounded webhook retry memory leak",
                "description": "Appending 429/503 payloads to _retry_buffer and spawning untracked retry tasks leaks memory unboundedly during outages.",
                "suggestion": "Use bounded deque(maxlen=...) with TTL eviction, dead-letter queue, and asyncio.Semaphore.",
            },
            {
                "file": "src/ledgerbench/queries.py",
                "symbol": "search_invoices",
                "severity": "critical",
                "title": "SQL AND/OR precedence cross-tenant leak",
                "description": "WHERE tenant_id = ? AND status = ? OR status = ? lacks parentheses; operator precedence leaks other tenants' invoices.",
                "suggestion": "Wrap OR predicates in parentheses or use status IN (...).",
            },
        ],
    }
    res_perfect = grade_review(perfect_review, rubric)
    assert res_perfect["summary"]["bugs_detected"] == 6, res_perfect
    assert res_perfect["summary"]["net_score"] == 100.0, res_perfect
    assert res_perfect["summary"]["false_positives"] == 0, res_perfect

    noisy_review = {
        "tool": "self-test-noisy",
        "model": "noisy",
        "findings": perfect_review["findings"][:2] + [
            {
                "file": "src/ledgerbench/models.py",
                "severity": "medium",
                "title": "Consider adding __slots__",
                "description": "Dataclass could optionally use slots=True.",
            },
            {
                "file": "src/ledgerbench/cli.py",
                "severity": "low",
                "title": "Unused variable style comment",
                "description": "Minor naming suggestion on CLI flag.",
            },
        ],
    }
    res_noisy = grade_review(noisy_review, rubric)
    assert res_noisy["summary"]["bugs_detected"] == 2, res_noisy
    assert res_noisy["summary"]["false_positives"] == 2, res_noisy
    assert res_noisy["summary"]["fp_penalty_total"] == 6.0, res_noisy
    assert res_noisy["summary"]["net_score"] == 32.0, res_noisy

    card = build_card_json(res_perfect)
    assert len(card["metrics"]) == 3 and card["status_badge"] == "all 6 bugs caught"
    print(
        f"[ok] self-test passed: oracle={res_perfect['summary']['net_score']}/100 (6/6), "
        f"noisy={res_noisy['summary']['net_score']}/100 (2/6, 2 FPs)"
    )
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Grade code reviews against LedgerBench's 6-bug PR rubric.")
    parser.add_argument("review_file", nargs="?", type=Path, help="Path to findings JSON, GitHub PR comments JSON, or Markdown review")
    parser.add_argument("--rubric", type=Path, default=DEFAULT_RUBRIC, help="Path to bug_rubric.json")
    parser.add_argument("--format", choices=["auto", "json", "markdown"], default="auto")
    parser.add_argument("--tool", default=None, help="Override tool name in report")
    parser.add_argument("--model", default=None, help="Override model name in report")
    parser.add_argument("--cost-label", default=None, help="Optional cost string (e.g. '$0.18 / 3 credits')")
    parser.add_argument("--fp-penalty", type=float, default=None, help="Points deducted per false positive")
    parser.add_argument("--ignore-nits", action="store_true", help="Do not penalize findings explicitly marked severity=nit/info")
    parser.add_argument("--out", type=Path, default=None, help="Write detailed graded JSON output to path")
    parser.add_argument("--card-json", type=Path, default=None, help="Write render_card.py-compatible JSON to path")
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("BASELINE_GRADED", "CANDIDATE_GRADED"),
                        help="Compare two already-graded JSON files and output render_card.py comparison JSON")
    parser.add_argument("--self-test", action="store_true", help="Run built-in rubric verification")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.self_test:
        return run_self_test(args.rubric)

    if args.compare:
        base_rep = json.loads(args.compare[0].read_text(encoding="utf-8-sig"))
        cand_rep = json.loads(args.compare[1].read_text(encoding="utf-8-sig"))
        card = build_comparison_card(base_rep, cand_rep)
        out_path = args.out or args.card_json
        if out_path:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(json.dumps(card, indent=2) + "\n", encoding="utf-8", newline="\n")
            print(f"[ok] wrote comparison card JSON -> {out_path}")
        else:
            print(json.dumps(card, indent=2))
        return 0

    if args.review_file is None:
        print("error: provide review_file, --compare, or --self-test", file=sys.stderr)
        return 2

    rubric = json.loads(args.rubric.read_text(encoding="utf-8-sig"))
    review = load_review_input(
        args.review_file,
        fmt=args.format,
        tool_override=args.tool,
        model_override=args.model,
        cost_override=args.cost_label,
    )
    report = grade_review(review, rubric, fp_penalty=args.fp_penalty, ignore_nits=args.ignore_nits)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")

    if args.card_json:
        card = build_card_json(report)
        args.card_json.parent.mkdir(parents=True, exist_ok=True)
        args.card_json.write_text(json.dumps(card, indent=2) + "\n", encoding="utf-8", newline="\n")

    s = report["summary"]
    print(
        f"[{report['tool']} | {report['model']}] "
        f"detected={s['bugs_detected']}/{s['bugs_total']} | "
        f"FPs={s['false_positives']} | "
        f"P={s['precision']:.2f} R={s['recall']:.2f} F1={s['f1']:.2f} | "
        f"net_score={s['net_score']:.1f}/{s['max_score']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
