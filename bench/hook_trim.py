"""Cross-platform Antigravity lifecycle hook helper for ledgerbench.

Supports two events configured in `.agents/hooks.json`:
1. `post-tool-use`: Reads camelCase PostToolUse payload on stdin and trims
   verbose command output (>200 lines) via `overwriteResult` when the matching
   tool output is present in the transcript log.
2. `stop`: Reads camelCase Stop payload on stdin, respects `continuationActive`
   to prevent infinite loops, and verifies `pytest tests/` passes when `src/`
   or `tests/` has uncommitted modifications.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

MAX_LINES_DEFAULT = 200
HEAD_LINES = 40
TAIL_LINES = 120


def trim_log_text(text: str, *, max_lines: int = MAX_LINES_DEFAULT) -> str | None:
    """Return condensed text if `text` exceeds `max_lines`, else None."""
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return None
    keep_head = min(HEAD_LINES, max_lines // 3)
    keep_tail = min(TAIL_LINES, max_lines - keep_head - 1)
    omitted = len(lines) - keep_head - keep_tail
    marker = f"\n... [{omitted} lines trimmed by ledgerbench PostToolUse hook; {len(lines)} total lines] ...\n"
    return "\n".join(lines[:keep_head]) + marker + "\n".join(lines[-keep_tail:])


def _extract_tool_output_from_transcript(
    transcript_path: Path,
    tool_call_id: str,
) -> str | None:
    if not tool_call_id or not transcript_path.is_file():
        return None
    try:
        # Read only the tail (up to 512 KB) to keep hook latency sub-50ms.
        size = transcript_path.stat().st_size
        with transcript_path.open("rb") as fh:
            if size > 524_288:
                fh.seek(size - 524_288)
            raw_chunk = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return None

    for line in reversed(raw_chunk.splitlines()):
        if tool_call_id not in line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        for key in ("output", "result", "commandOutput", "stdout"):
            value = record.get(key)
            if isinstance(value, str) and value:
                return value
        nested = record.get("toolResult") or record.get("step") or {}
        if isinstance(nested, dict):
            for key in ("output", "result", "content", "stdout"):
                value = nested.get(key)
                if isinstance(value, str) and value:
                    return value
    return None


def handle_post_tool_use(payload: dict[str, Any], *, max_lines: int = MAX_LINES_DEFAULT) -> dict[str, Any]:
    tool_call = payload.get("toolCall") or {}
    tool_id = str(tool_call.get("id", ""))

    # Support either direct transcript inspection or inline result field if supplied.
    candidate_text: str | None = None
    for key in ("toolResult", "result", "output"):
        if isinstance(payload.get(key), str):
            candidate_text = payload[key]
            break

    if candidate_text is None:
        transcript = payload.get("transcriptPath")
        if isinstance(transcript, str) and transcript:
            candidate_text = _extract_tool_output_from_transcript(Path(transcript), tool_id)

    if not candidate_text:
        return {}

    trimmed = trim_log_text(candidate_text, max_lines=max_lines)
    if trimmed is None:
        return {}
    return {"overwriteResult": trimmed}


def _has_dirty_code_files(cwd: Path) -> bool:
    if not (cwd / ".git").exists():
        return False
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain", "--", "src", "tests"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0 and bool(proc.stdout.strip())


def handle_stop(payload: dict[str, Any]) -> dict[str, Any]:
    # Guard against infinite continuation loops.
    if payload.get("continuationActive"):
        return {}

    if payload.get("terminationReason") not in (None, "", "NO_TOOL_CALL"):
        return {}

    cwd_raw = payload.get("cwd")
    if not isinstance(cwd_raw, str) or not cwd_raw:
        workspaces = payload.get("workspacePaths") or []
        cwd_raw = str(workspaces[0]) if workspaces else ""
    if not cwd_raw:
        return {}

    cwd = Path(cwd_raw)
    if not (cwd / "tests").is_dir() or not _has_dirty_code_files(cwd):
        return {}

    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/", "-q", "--tb=short"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {}

    if proc.returncode == 0:
        return {}

    combined = (proc.stdout + "\n" + proc.stderr).strip().splitlines()
    tail = "\n".join(combined[-20:])
    return {
        "decision": "continue",
        "reason": (
            "Public test suite (`pytest tests/`) failed while uncommitted edits exist "
            "under `src/` or `tests/`. Resolve failures before finishing:\n"
            f"{tail}"
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Antigravity hook helper for ledgerbench.")
    parser.add_argument(
        "--event",
        choices=("post-tool-use", "stop"),
        required=True,
        help="Lifecycle hook event to handle.",
    )
    parser.add_argument(
        "--max-lines",
        type=int,
        default=MAX_LINES_DEFAULT,
        help="Line threshold for PostToolUse log trimming (default: 200).",
    )
    args = parser.parse_args(argv)

    raw_stdin = sys.stdin.read().strip()
    try:
        payload = json.loads(raw_stdin) if raw_stdin else {}
    except json.JSONDecodeError:
        payload = {}

    if args.event == "post-tool-use":
        response = handle_post_tool_use(payload, max_lines=args.max_lines)
    else:
        response = handle_stop(payload)

    sys.stdout.write(json.dumps(response))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
