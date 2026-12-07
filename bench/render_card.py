"""Render 1600x900 (16:9) dark-mode benchmark receipt cards as PNG and SVG.

Usage:
    python bench/render_card.py results/sample_comparison.json --out results/sample_card.png
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageFont = None  # type: ignore[assignment]


# GitHub-dark / terminal-precision palette
BG_CANVAS = "#0D1117"
BG_CARD = "#161B22"
BG_ROW = "#0F141B"
BG_CHIP = "#0D1117"
BORDER_CARD = "#30363D"
BORDER_ROW = "#262C36"
BORDER_DIVIDER = "#21262D"
TRACK_BG = "#21262D"

TEXT_PRIMARY = "#E6EDF3"
TEXT_SECONDARY = "#C9D1D9"
TEXT_MUTED = "#8B949E"
TEXT_DIM = "#6E7681"
TEXT_ARROW = "#484F58"

ACCENT_CORAL = "#E85D3F"
ACCENT_GREEN = "#3FB950"
ACCENT_RED = "#F85149"
ACCENT_AMBER = "#D29922"
ACCENT_BLUE = "#58A6FF"

TONE_STYLES: dict[str, dict[str, str]] = {
    "good": {
        "fg": "#3FB950",
        "bg": "#12281C",
        "border": "#238636",
        "bar_coral": ACCENT_CORAL,
        "bar_green": ACCENT_GREEN,
    },
    "bad": {
        "fg": "#F85149",
        "bg": "#2D1519",
        "border": "#DA3633",
        "bar_coral": ACCENT_RED,
        "bar_green": ACCENT_RED,
    },
    "warn": {
        "fg": "#D29922",
        "bg": "#2A2110",
        "border": "#9E6A03",
        "bar_coral": ACCENT_AMBER,
        "bar_green": ACCENT_AMBER,
    },
    "neutral": {
        "fg": "#8B949E",
        "bg": "#1B2028",
        "border": "#30363D",
        "bar_coral": ACCENT_BLUE,
        "bar_green": ACCENT_BLUE,
    },
}

FONT_CANDIDATES: dict[str, list[str]] = {
    "sans_bold": [
        r"C:\Windows\Fonts\segoeuib.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    ],
    "sans_semibold": [
        r"C:\Windows\Fonts\seguisb.ttf",
        r"C:\Windows\Fonts\segoeuib.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ],
    "sans_regular": [
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
    ],
    "mono_bold": [
        r"C:\Windows\Fonts\consolab.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
        "/System/Library/Fonts/Menlo.ttc",
    ],
    "mono_regular": [
        r"C:\Windows\Fonts\consola.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
        "/System/Library/Fonts/Menlo.ttc",
    ],
}


@dataclass(frozen=True)
class MetricRow:
    label: str
    before: str
    after: str
    delta: str
    ratio_after: float
    tone: str
    commit_sha: str
    branch_label: str
    bar_color: str | None = None


@dataclass(frozen=True)
class CardPayload:
    title: str
    subtitle: str
    repo: str
    commit_sha: str
    baseline_sha: str
    tool: str
    model: str
    cost_label: str
    status_badge: str
    branch_label: str
    handle: str
    metrics: list[MetricRow]


def _short_sha(sha: str) -> str:
    cleaned = sha.strip().lstrip("#")
    if not cleaned:
        return "unpinned"
    is_hex = all(ch in "0123456789abcdefABCDEF" for ch in cleaned)
    if is_hex and len(cleaned) > 8:
        return cleaned[:8]
    return cleaned[:24]


def _infer_badge_tone(badge_text: str) -> str:
    lowered = badge_text.lower()
    if any(word in lowered for word in ("fail", "error", "regress", "broken", "mismatch")):
        return "bad"
    if any(word in lowered for word in ("warn", "partial", "drift", "cliff")):
        return "warn"
    return "good"


def _normalize_repo_url(repo: str, handle: str) -> str:
    cleaned = repo.strip()
    if cleaned.startswith("https://"):
        cleaned = cleaned[len("https://") :]
    elif cleaned.startswith("http://"):
        cleaned = cleaned[len("http://") :]
    if "github.com/" in cleaned:
        return cleaned
    owner = handle.lstrip("@") or "StatsWire"
    if "/" in cleaned:
        return f"github.com/{cleaned}"
    return f"github.com/{owner}/{cleaned or 'ledgerbench'}"


def parse_payload(
    raw: dict[str, Any],
    *,
    repo_override: str | None = None,
    handle: str = "@StatsWire",
) -> CardPayload:
    commit_sha = str(raw.get("commit_sha", "HEAD")).strip() or "HEAD"
    baseline_sha = str(raw.get("baseline_sha", "")).strip()
    branch_label = str(raw.get("branch_label", "on main")).strip() or "on main"
    repo_value = repo_override or str(raw.get("repo", "ledgerbench"))

    raw_metrics = raw.get("metrics") or []
    metrics: list[MetricRow] = []
    for item in raw_metrics:
        tone = str(item.get("tone", "good")).strip().lower()
        if tone not in TONE_STYLES:
            tone = "neutral"
        try:
            ratio = float(item.get("ratio_after", 0.0))
        except (TypeError, ValueError):
            ratio = 0.0
        row_sha = str(item.get("commit_sha", commit_sha)).strip() or commit_sha
        row_branch = str(item.get("branch_label", branch_label)).strip() or branch_label
        bar_color = item.get("bar_color")
        metrics.append(
            MetricRow(
                label=str(item.get("label", "Metric")).strip(),
                before=str(item.get("before", "-")).strip(),
                after=str(item.get("after", "-")).strip(),
                delta=str(item.get("delta", "")).strip(),
                ratio_after=ratio,
                tone=tone,
                commit_sha=row_sha,
                branch_label=row_branch,
                bar_color=str(bar_color).strip() if bar_color else None,
            )
        )

    if not metrics:
        raise ValueError("Input JSON must contain at least one entry in 'metrics'.")

    return CardPayload(
        title=str(raw.get("title", "ledgerbench benchmark")).strip(),
        subtitle=str(raw.get("subtitle", "")).strip(),
        repo=_normalize_repo_url(repo_value, handle),
        commit_sha=commit_sha,
        baseline_sha=baseline_sha,
        tool=str(raw.get("tool", "")).strip(),
        model=str(raw.get("model", "")).strip(),
        cost_label=str(raw.get("cost_label", "")).strip(),
        status_badge=str(raw.get("status_badge", "all checks green")).strip(),
        branch_label=branch_label,
        handle=handle,
        metrics=metrics,
    )


def _load_font(role: str, size: int) -> Any:
    assert ImageFont is not None
    for candidate in FONT_CANDIDATES.get(role, []):
        path = Path(candidate)
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _text_size(draw: Any, text: str, font: Any) -> tuple[float, float, float, float]:
    bbox = draw.textbbox((0, 0), text, font=font)
    return float(bbox[0]), float(bbox[1]), float(bbox[2] - bbox[0]), float(bbox[3] - bbox[1])


def _draw_centered_text(
    draw: Any,
    x: float,
    cy: float,
    text: str,
    font: Any,
    fill: str,
    *,
    align: str = "left",
) -> float:
    bx0, by0, bw, bh = _text_size(draw, text, font)
    draw_x = x - bw - bx0 if align == "right" else x - bx0
    draw_y = cy - (bh / 2.0) - by0
    draw.text((draw_x, draw_y), text, font=font, fill=fill)
    return bw


def _truncate_text(draw: Any, text: str, font: Any, max_width: float) -> str:
    if max_width <= 0:
        return ""
    _, _, w, _ = _text_size(draw, text, font)
    if w <= max_width:
        return text
    ellipsis = "..."
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        candidate = text[:mid].rstrip() + ellipsis
        _, _, cw, _ = _text_size(draw, candidate, font)
        if cw <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo].rstrip() + ellipsis) if lo > 0 else ellipsis


def _bar_fill_color(metric: MetricRow, bar_theme: str) -> str:
    if metric.bar_color:
        return metric.bar_color
    style = TONE_STYLES.get(metric.tone, TONE_STYLES["neutral"])
    return style["bar_green"] if bar_theme == "green" else style["bar_coral"]


def _format_ratio_caption(ratio: float) -> str:
    pct = ratio * 100.0
    if pct >= 100.0:
        return f"{pct:.0f}% of base"
    return f"{pct:.1f}% of base"


def render_png(
    payload: CardPayload,
    out_path: Path,
    *,
    width: int = 1600,
    height: int = 900,
    bar_theme: str = "coral",
) -> None:
    if Image is None or ImageDraw is None or ImageFont is None:
        raise RuntimeError("Pillow (PIL) is required for PNG rendering.")

    # 2x supersampling for crisp borders, pills, and typography
    scale = 2
    W, H = width * scale, height * scale
    S = lambda v: int(round(v * scale))

    img = Image.new("RGBA", (W, H), BG_CANVAS)
    draw = ImageDraw.Draw(img)

    # Outer card container
    card_x0, card_y0, card_x1, card_y1 = 44, 36, width - 44, height - 36
    draw.rounded_rectangle(
        [S(card_x0), S(card_y0), S(card_x1), S(card_y1)],
        radius=S(16),
        fill=BG_CARD,
        outline=BORDER_CARD,
        width=S(1.5),
    )

    content_x0 = card_x0 + 44
    content_x1 = card_x1 - 44

    # Fonts
    f_title = _load_font("sans_bold", S(33))
    f_subtitle = _load_font("sans_regular", S(18))
    f_badge = _load_font("mono_bold", S(16))
    f_chip_k = _load_font("mono_regular", S(14))
    f_chip_v = _load_font("mono_bold", S(14))
    f_metric_label = _load_font("sans_semibold", S(22))
    f_sha = _load_font("mono_regular", S(15))
    f_pill_sm = _load_font("mono_bold", S(13))
    f_before = _load_font("mono_regular", S(19))
    f_after = _load_font("mono_bold", S(21))
    f_delta = _load_font("mono_bold", S(18))
    f_pct = _load_font("mono_regular", S(14))
    f_footer = _load_font("mono_regular", S(15))
    f_footer_b = _load_font("mono_bold", S(15))

    # --- Header ---
    title_cy = 90
    badge_tone = _infer_badge_tone(payload.status_badge)
    badge_style = TONE_STYLES[badge_tone]
    _, _, badge_tw, _ = _text_size(draw, payload.status_badge, f_badge)
    dot_d = S(9)
    dot_gap = S(10)
    badge_pad_x = S(16)
    badge_h = S(38)
    badge_w = badge_pad_x * 2 + dot_d + dot_gap + badge_tw
    badge_x1 = S(content_x1)
    badge_x0 = badge_x1 - badge_w
    badge_y0 = S(title_cy) - badge_h / 2
    badge_y1 = S(title_cy) + badge_h / 2

    draw.rounded_rectangle(
        [badge_x0, badge_y0, badge_x1, badge_y1],
        radius=badge_h // 2,
        fill=badge_style["bg"],
        outline=badge_style["border"],
        width=S(1.2),
    )
    dot_x0 = badge_x0 + badge_pad_x
    dot_y0 = S(title_cy) - dot_d / 2
    draw.ellipse([dot_x0, dot_y0, dot_x0 + dot_d, dot_y0 + dot_d], fill=badge_style["fg"])
    _draw_centered_text(
        draw,
        dot_x0 + dot_d + dot_gap,
        S(title_cy),
        payload.status_badge,
        f_badge,
        badge_style["fg"],
    )

    max_title_w = (badge_x0 - S(content_x0)) - S(24)
    title_text = _truncate_text(draw, payload.title, f_title, max_title_w)
    _draw_centered_text(draw, S(content_x0), S(title_cy), title_text, f_title, TEXT_PRIMARY)

    # Subtitle
    if payload.subtitle:
        sub_text = _truncate_text(draw, payload.subtitle, f_subtitle, S(content_x1 - content_x0))
        _draw_centered_text(draw, S(content_x0), S(130), sub_text, f_subtitle, TEXT_MUTED)

    # Metadata chips row
    chip_cy = 172
    chip_h = S(30)
    cursor_x = float(S(content_x0))
    chips: list[tuple[str, str]] = []
    if payload.tool:
        chips.append(("tool", payload.tool))
    if payload.model:
        chips.append(("model", payload.model))
    if payload.cost_label:
        chips.append(("cost", payload.cost_label))

    for key, val in chips:
        k_text = f"{key} "
        _, _, kw, _ = _text_size(draw, k_text, f_chip_k)
        _, _, vw, _ = _text_size(draw, val, f_chip_v)
        cw = S(22) + kw + vw
        draw.rounded_rectangle(
            [cursor_x, S(chip_cy) - chip_h / 2, cursor_x + cw, S(chip_cy) + chip_h / 2],
            radius=S(7),
            fill=BG_CHIP,
            outline=BORDER_CARD,
            width=S(1),
        )
        _draw_centered_text(draw, cursor_x + S(11), S(chip_cy), k_text, f_chip_k, TEXT_DIM)
        _draw_centered_text(draw, cursor_x + S(11) + kw, S(chip_cy), val, f_chip_v, TEXT_SECONDARY)
        cursor_x += cw + S(12)

    # Right-side baseline -> commit ref
    if payload.baseline_sha:
        ref_right = _short_sha(payload.commit_sha)
        ref_mid = " \u2192 "
        ref_left = f"base {_short_sha(payload.baseline_sha)}"
        _, _, w_r, _ = _text_size(draw, ref_right, f_chip_v)
        _, _, w_m, _ = _text_size(draw, ref_mid, f_chip_k)
        _draw_centered_text(draw, S(content_x1), S(chip_cy), ref_right, f_chip_v, TEXT_SECONDARY, align="right")
        _draw_centered_text(draw, S(content_x1) - w_r, S(chip_cy), ref_mid, f_chip_k, TEXT_ARROW, align="right")
        _draw_centered_text(draw, S(content_x1) - w_r - w_m, S(chip_cy), ref_left, f_chip_k, TEXT_DIM, align="right")

    # Header divider
    header_div_y = 206
    draw.line(
        [S(content_x0), S(header_div_y), S(content_x1), S(header_div_y)],
        fill=BORDER_DIVIDER,
        width=S(1.2),
    )

    # --- Metrics Area ---
    area_top = 224
    area_bottom = 774
    area_h = area_bottom - area_top
    n_rows = len(payload.metrics)
    row_gap = 16 if n_rows <= 4 else 11
    max_row_h = 152 if n_rows <= 3 else 128
    row_h = min(max_row_h, (area_h - row_gap * (n_rows - 1)) / n_rows)
    total_block_h = n_rows * row_h + (n_rows - 1) * row_gap
    start_y = area_top + (area_h - total_block_h) / 2.0

    # Compute uniform delta-pill width and after-value column width for tabular alignment
    dp_pad = S(14)
    dp_h = S(34)
    max_delta_w = 0.0
    max_after_w = 0.0
    for m in payload.metrics:
        if m.delta:
            _, _, dw, _ = _text_size(draw, m.delta, f_delta)
            max_delta_w = max(max_delta_w, dw + dp_pad * 2)
        _, _, aw, _ = _text_size(draw, m.after, f_after)
        max_after_w = max(max_after_w, aw)

    for idx, metric in enumerate(payload.metrics):
        ry0 = start_y + idx * (row_h + row_gap)
        ry1 = ry0 + row_h
        draw.rounded_rectangle(
            [S(content_x0), S(ry0), S(content_x1), S(ry1)],
            radius=S(12),
            fill=BG_ROW,
            outline=BORDER_ROW,
            width=S(1.2),
        )

        inner_x0 = S(content_x0 + 26)
        inner_x1 = S(content_x1 - 26)
        top_cy = S(ry0 + row_h * 0.35)
        bar_cy = S(ry0 + row_h * 0.74)

        tone_style = TONE_STYLES.get(metric.tone, TONE_STYLES["neutral"])

        # Right side of top line: before -> after [uniform delta pill]
        rx = float(inner_x1)
        if max_delta_w > 0:
            if metric.delta:
                dp_x0 = rx - max_delta_w
                draw.rounded_rectangle(
                    [dp_x0, top_cy - dp_h / 2, rx, top_cy + dp_h / 2],
                    radius=S(8),
                    fill=tone_style["bg"],
                    outline=tone_style["border"],
                    width=S(1.2),
                )
                _, _, dw, _ = _text_size(draw, metric.delta, f_delta)
                _draw_centered_text(
                    draw,
                    dp_x0 + (max_delta_w - dw) / 2.0,
                    top_cy,
                    metric.delta,
                    f_delta,
                    tone_style["fg"],
                )
            rx -= max_delta_w + S(20)

        _draw_centered_text(draw, rx, top_cy, metric.after, f_after, TEXT_PRIMARY, align="right")
        rx -= max_after_w + S(14)

        arrow_str = "\u2192"
        arrow_w = _draw_centered_text(draw, rx, top_cy, arrow_str, f_before, TEXT_ARROW, align="right")
        rx -= arrow_w + S(14)

        before_w = _draw_centered_text(draw, rx, top_cy, metric.before, f_before, TEXT_MUTED, align="right")
        rx -= before_w + S(24)

        # Left side of top line: label + #sha + on main pill
        sha_str = f"#{_short_sha(metric.commit_sha)}"
        _, _, sha_w, _ = _text_size(draw, sha_str, f_sha)
        _, _, br_tw, _ = _text_size(draw, metric.branch_label, f_pill_sm)
        br_pad = S(10)
        br_h = S(24)
        br_w = br_tw + br_pad * 2
        meta_extras_w = S(14) + sha_w + S(10) + br_w

        avail_left = rx - inner_x0
        show_extras = avail_left > meta_extras_w + S(180)
        max_label_w = (avail_left - meta_extras_w) if show_extras else avail_left
        label_text = _truncate_text(draw, metric.label, f_metric_label, max_label_w)
        label_w = _draw_centered_text(draw, inner_x0, top_cy, label_text, f_metric_label, TEXT_PRIMARY)

        if show_extras:
            lx = inner_x0 + label_w + S(14)
            _draw_centered_text(draw, lx, top_cy + S(1), sha_str, f_sha, TEXT_DIM)
            lx += sha_w + S(10)
            draw.rounded_rectangle(
                [lx, top_cy - br_h / 2, lx + br_w, top_cy + br_h / 2],
                radius=br_h // 2,
                fill=TONE_STYLES["good"]["bg"],
                outline=TONE_STYLES["good"]["border"],
                width=S(1),
            )
            _draw_centered_text(draw, lx + br_pad, top_cy, metric.branch_label, f_pill_sm, ACCENT_GREEN)

        # Bottom line: comparison bar + right-aligned ratio label
        pct_text = _format_ratio_caption(metric.ratio_after)
        _draw_centered_text(draw, inner_x1, bar_cy, pct_text, f_pct, TEXT_MUTED, align="right")

        track_x0 = inner_x0
        track_x1 = inner_x1 - S(128)
        track_w = track_x1 - track_x0
        bar_h = S(14)
        bar_y0 = bar_cy - bar_h / 2
        bar_y1 = bar_cy + bar_h / 2

        draw.rounded_rectangle(
            [track_x0, bar_y0, track_x1, bar_y1],
            radius=bar_h // 2,
            fill=TRACK_BG,
        )

        clamped_ratio = max(0.0, min(1.0, metric.ratio_after))
        fill_color = _bar_fill_color(metric, bar_theme)
        if clamped_ratio <= 0.0:
            # Eliminated metric (e.g. 0 subprocess spawns): crisp green zero marker
            marker_w = bar_h
            draw.rounded_rectangle(
                [track_x0, bar_y0, track_x0 + marker_w, bar_y1],
                radius=bar_h // 2,
                fill=ACCENT_GREEN if metric.tone == "good" else fill_color,
            )
        else:
            fill_w = max(bar_h, int(round(track_w * clamped_ratio)))
            draw.rounded_rectangle(
                [track_x0, bar_y0, track_x0 + fill_w, bar_y1],
                radius=bar_h // 2,
                fill=fill_color,
            )

    # --- Footer ---
    footer_div_y = 792
    draw.line(
        [S(content_x0), S(footer_div_y), S(content_x1), S(footer_div_y)],
        fill=BORDER_DIVIDER,
        width=S(1.2),
    )

    footer_cy = 826
    repo_part = f"{payload.repo}  |  "
    repo_w = _draw_centered_text(draw, S(content_x0), S(footer_cy), repo_part, f_footer, TEXT_MUTED)
    _draw_centered_text(draw, S(content_x0) + repo_w, S(footer_cy), payload.handle, f_footer_b, TEXT_PRIMARY)

    sha_val = _short_sha(payload.commit_sha)
    sha_prefix = "pinned commit "
    sha_val_w = _draw_centered_text(draw, S(content_x1), S(footer_cy), sha_val, f_footer_b, TEXT_SECONDARY, align="right")
    _draw_centered_text(draw, S(content_x1) - sha_val_w, S(footer_cy), sha_prefix, f_footer, TEXT_MUTED, align="right")

    final_img = img.resize((width, height), Image.Resampling.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    final_img.save(out_path, format="PNG", optimize=True)


def render_svg(
    payload: CardPayload,
    out_path: Path,
    *,
    width: int = 1600,
    height: int = 900,
    bar_theme: str = "coral",
) -> None:
    esc = html.escape
    sans = "'Segoe UI', -apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif"
    mono = "'Consolas', 'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace"

    card_x0, card_y0, card_w, card_h = 44, 36, width - 88, height - 72
    cx0, cx1 = card_x0 + 44, card_x0 + card_w - 44

    badge_tone = _infer_badge_tone(payload.status_badge)
    bstyle = TONE_STYLES[badge_tone]
    badge_w = max(140, int(len(payload.status_badge) * 9.8) + 46)
    badge_x0 = cx1 - badge_w
    badge_y0 = 71

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
        f'  <rect width="{width}" height="{height}" fill="{BG_CANVAS}"/>',
        f'  <rect x="{card_x0}" y="{card_y0}" width="{card_w}" height="{card_h}" rx="16" fill="{BG_CARD}" stroke="{BORDER_CARD}" stroke-width="1.5"/>',
        # Header title & status badge
        f'  <text x="{cx0}" y="100" fill="{TEXT_PRIMARY}" font-family="{sans}" font-size="33" font-weight="700">{esc(payload.title)}</text>',
        f'  <rect x="{badge_x0}" y="{badge_y0}" width="{badge_w}" height="38" rx="19" fill="{bstyle["bg"]}" stroke="{bstyle["border"]}" stroke-width="1.2"/>',
        f'  <circle cx="{badge_x0 + 20}" cy="90" r="4.5" fill="{bstyle["fg"]}"/>',
        f'  <text x="{badge_x0 + 34}" y="96" fill="{bstyle["fg"]}" font-family="{mono}" font-size="16" font-weight="700">{esc(payload.status_badge)}</text>',
    ]

    if payload.subtitle:
        parts.append(
            f'  <text x="{cx0}" y="136" fill="{TEXT_MUTED}" font-family="{sans}" font-size="18">{esc(payload.subtitle)}</text>'
        )

    # Metadata chips
    chip_x = cx0
    for key, val in [
        item for item in [("tool", payload.tool), ("model", payload.model), ("cost", payload.cost_label)] if item[1]
    ]:
        cw = int((len(key) + 1 + len(val)) * 8.6) + 24
        parts.append(
            f'  <rect x="{chip_x}" y="157" width="{cw}" height="30" rx="7" fill="{BG_CHIP}" stroke="{BORDER_CARD}" stroke-width="1"/>'
        )
        parts.append(
            f'  <text x="{chip_x + 11}" y="177" font-family="{mono}" font-size="14">'
            f'<tspan fill="{TEXT_DIM}">{esc(key)} </tspan>'
            f'<tspan fill="{TEXT_SECONDARY}" font-weight="700">{esc(val)}</tspan></text>'
        )
        chip_x += cw + 12

    if payload.baseline_sha:
        parts.append(
            f'  <text x="{cx1}" y="177" text-anchor="end" font-family="{mono}" font-size="14">'
            f'<tspan fill="{TEXT_DIM}">base {esc(_short_sha(payload.baseline_sha))}</tspan>'
            f'<tspan fill="{TEXT_ARROW}"> &#x2192; </tspan>'
            f'<tspan fill="{TEXT_SECONDARY}" font-weight="700">{esc(_short_sha(payload.commit_sha))}</tspan></text>'
        )

    parts.append(f'  <line x1="{cx0}" y1="206" x2="{cx1}" y2="206" stroke="{BORDER_DIVIDER}" stroke-width="1.2"/>')

    # Metric rows
    area_top, area_bottom = 224, 774
    area_h = area_bottom - area_top
    n_rows = len(payload.metrics)
    row_gap = 16 if n_rows <= 4 else 11
    max_row_h = 152 if n_rows <= 3 else 128
    row_h = min(max_row_h, (area_h - row_gap * (n_rows - 1)) / n_rows)
    total_block_h = n_rows * row_h + (n_rows - 1) * row_gap
    start_y = area_top + (area_h - total_block_h) / 2.0

    svg_max_delta_w = max(
        ((int(len(m.delta) * 10.6) + 28) if m.delta else 0) for m in payload.metrics
    )

    for idx, metric in enumerate(payload.metrics):
        ry0 = start_y + idx * (row_h + row_gap)
        ix0, ix1 = cx0 + 26, cx1 - 26
        top_y = ry0 + row_h * 0.35 + 7
        bar_cy = ry0 + row_h * 0.74
        tstyle = TONE_STYLES.get(metric.tone, TONE_STYLES["neutral"])

        parts.append(
            f'  <rect x="{cx0}" y="{ry0:.1f}" width="{cx1 - cx0}" height="{row_h:.1f}" rx="12" '
            f'fill="{BG_ROW}" stroke="{BORDER_ROW}" stroke-width="1.2"/>'
        )

        # Left label + sha + branch badge
        sha_str = f"#{_short_sha(metric.commit_sha)}"
        parts.append(
            f'  <text x="{ix0}" y="{top_y:.1f}" fill="{TEXT_PRIMARY}" font-family="{sans}" font-size="22" font-weight="600">'
            f'{esc(metric.label)} '
            f'<tspan dx="8" fill="{TEXT_DIM}" font-family="{mono}" font-size="15" font-weight="400">{esc(sha_str)}</tspan>'
            f'<tspan dx="10" fill="{ACCENT_GREEN}" font-family="{mono}" font-size="13" font-weight="700">[{esc(metric.branch_label)}]</tspan>'
            f'</text>'
        )

        # Right before -> after + uniform delta pill
        vals_x = ix1 - (svg_max_delta_w + 20 if svg_max_delta_w else 0)
        parts.append(
            f'  <text x="{vals_x}" y="{top_y:.1f}" text-anchor="end" font-family="{mono}">'
            f'<tspan fill="{TEXT_MUTED}" font-size="19">{esc(metric.before)}</tspan>'
            f'<tspan fill="{TEXT_ARROW}" font-size="19"> &#x2192; </tspan>'
            f'<tspan fill="{TEXT_PRIMARY}" font-size="21" font-weight="700">{esc(metric.after)}</tspan></text>'
        )
        if metric.delta and svg_max_delta_w:
            dx0 = ix1 - svg_max_delta_w
            dy0 = (ry0 + row_h * 0.35) - 17
            parts.append(
                f'  <rect x="{dx0}" y="{dy0:.1f}" width="{svg_max_delta_w}" height="34" rx="8" '
                f'fill="{tstyle["bg"]}" stroke="{tstyle["border"]}" stroke-width="1.2"/>'
            )
            parts.append(
                f'  <text x="{dx0 + svg_max_delta_w / 2:.1f}" y="{top_y:.1f}" text-anchor="middle" '
                f'fill="{tstyle["fg"]}" font-family="{mono}" font-size="18" font-weight="700">{esc(metric.delta)}</text>'
            )

        # Progress bar
        track_w = (ix1 - 128) - ix0
        bar_y0 = bar_cy - 7
        clamped = max(0.0, min(1.0, metric.ratio_after))
        fill_color = _bar_fill_color(metric, bar_theme)
        fill_w = 14 if clamped <= 0.0 else max(14, track_w * clamped)
        actual_fill = (ACCENT_GREEN if metric.tone == "good" else fill_color) if clamped <= 0.0 else fill_color

        parts.append(f'  <rect x="{ix0}" y="{bar_y0:.1f}" width="{track_w}" height="14" rx="7" fill="{TRACK_BG}"/>')
        parts.append(f'  <rect x="{ix0}" y="{bar_y0:.1f}" width="{fill_w:.1f}" height="14" rx="7" fill="{actual_fill}"/>')
        parts.append(
            f'  <text x="{ix1}" y="{bar_cy + 5:.1f}" text-anchor="end" fill="{TEXT_MUTED}" '
            f'font-family="{mono}" font-size="14">{esc(_format_ratio_caption(metric.ratio_after))}</text>'
        )

    # Footer
    parts.append(f'  <line x1="{cx0}" y1="792" x2="{cx1}" y2="792" stroke="{BORDER_DIVIDER}" stroke-width="1.2"/>')
    parts.append(
        f'  <text x="{cx0}" y="831" font-family="{mono}" font-size="15">'
        f'<tspan fill="{TEXT_MUTED}">{esc(payload.repo)}  |  </tspan>'
        f'<tspan fill="{TEXT_PRIMARY}" font-weight="700">{esc(payload.handle)}</tspan></text>'
    )
    parts.append(
        f'  <text x="{cx1}" y="831" text-anchor="end" font-family="{mono}" font-size="15">'
        f'<tspan fill="{TEXT_MUTED}">pinned commit </tspan>'
        f'<tspan fill="{TEXT_SECONDARY}" font-weight="700">{esc(_short_sha(payload.commit_sha))}</tspan></text>'
    )
    parts.append("</svg>\n")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(parts), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render a 1600x900 (16:9) dark-mode benchmark receipt card (PNG + SVG)."
    )
    parser.add_argument("input_json", type=Path, help="Path to benchmark comparison JSON file.")
    parser.add_argument("--out", type=Path, default=None, help="Output PNG path (defaults to <input>.png).")
    parser.add_argument("--svg", type=Path, default=None, help="Optional explicit SVG output path.")
    parser.add_argument("--no-svg", action="store_true", help="Skip generating the companion SVG file.")
    parser.add_argument("--width", type=int, default=1600, help="Output width in pixels (default: 1600).")
    parser.add_argument("--height", type=int, default=900, help="Output height in pixels (default: 900).")
    parser.add_argument("--repo-url", type=str, default=None, help="Override footer repository path.")
    parser.add_argument("--handle", type=str, default="@StatsWire", help="Footer author handle.")
    parser.add_argument(
        "--bar-theme",
        choices=("coral", "green"),
        default="coral",
        help="Accent color for positive progress bars: coral (#E85D3F) or green (#3FB950).",
    )
    args = parser.parse_args(argv)

    raw = json.loads(args.input_json.read_text(encoding="utf-8"))
    payload = parse_payload(raw, repo_override=args.repo_url, handle=args.handle)

    png_path = args.out or args.input_json.with_suffix(".png")
    svg_path = args.svg or png_path.with_suffix(".svg")

    if not args.no_svg:
        render_svg(payload, svg_path, width=args.width, height=args.height, bar_theme=args.bar_theme)

    render_png(payload, png_path, width=args.width, height=args.height, bar_theme=args.bar_theme)

    print(f"Rendered {args.width}x{args.height} PNG: {png_path}")
    if not args.no_svg:
        print(f"Rendered {args.width}x{args.height} SVG: {svg_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
