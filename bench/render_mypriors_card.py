#!/usr/bin/env python3
"""Render a tight, bold warm-paper 16:9 benchmark chart (mypriors.com aesthetic).

Exact X optimal uncropped landscape ratio: 1200x675 logical px at 2x Retina (2400x1350 PNG).
- Zero dead bottom whitespace: bold 34px bars fill the frame cleanly
- Darker signature lab color on the left (6 planted bugs) -> lighter tint on the right (+extra bugs)
- Single compact bottom line combining repo/PR, planted/extra cue, and @StatsWire
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path

HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=1200, initial-scale=1" />
<title>Blind PR Bug-Hunt — LedgerBench</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body {
    width: 1200px;
    height: 675px;
    overflow: hidden;
    background: #FAF9F5;
    color: #18181B;
    font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, "Helvetica Neue", Arial, sans-serif;
    -webkit-font-smoothing: antialiased;
    text-rendering: geometricPrecision;
  }

  .page {
    width: 1200px;
    height: 675px;
    padding: 32px 54px 26px 54px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    background: #FAF9F5;
  }

  /* Tight Editorial Header */
  .header {
    margin-bottom: 4px;
  }
  h1 {
    font-family: Georgia, "Times New Roman", serif;
    font-size: 40px;
    font-weight: 400;
    letter-spacing: -0.02em;
    color: #141413;
    line-height: 1.06;
  }
  .subtitle {
    margin-top: 6px;
    font-size: 16px;
    font-weight: 400;
    color: #6E6D67;
  }

  /* Bold 5 ranked rows filling the frame evenly with zero wasted gap */
  .rows {
    display: flex;
    flex-direction: column;
    gap: 22px;
    margin: 14px 0 8px 0;
  }

  .row {
    display: flex;
    align-items: flex-start;
    gap: 15px;
  }

  .rank {
    width: 18px;
    padding-top: 3px;
    text-align: right;
    font-family: "Consolas", ui-monospace, monospace;
    font-size: 18px;
    color: #9C9B94;
    flex-shrink: 0;
  }

  .row-body {
    flex: 1;
    min-width: 0;
  }

  .row-top {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    margin-bottom: 8px;
  }

  .model-id {
    display: flex;
    align-items: center;
    gap: 11px;
  }

  .logo {
    width: 26px;
    height: 26px;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }

  .model-name {
    font-size: 24px;
    font-weight: 600;
    color: #18181B;
    letter-spacing: -0.015em;
  }

  .metrics-right {
    display: flex;
    align-items: baseline;
    gap: 18px;
    font-family: "Consolas", ui-monospace, monospace;
  }

  .cost-tag {
    font-size: 16px;
    color: #787770;
    font-weight: 400;
  }
  .cost-tag.good {
    color: #1A7A53;
    font-weight: 600;
  }
  .cost-tag.warn {
    color: #B45309;
    font-weight: 600;
  }

  .score-val {
    font-size: 27px;
    font-weight: 700;
    color: #141413;
    min-width: 104px;
    text-align: right;
  }
  .score-unit {
    font-size: 15.5px;
    font-weight: 400;
    color: #787770;
    margin-left: 2px;
  }

  /* Larger bold 34px bar: DARKER left (6 planted) -> LIGHTER right (+extra) */
  .track {
    position: relative;
    width: 100%;
    height: 34px;
    background: #ECEBE5;
    border-radius: 6px;
    display: flex;
    overflow: hidden;
  }

  .seg-planted {
    height: 100%;
    width: 54.545%;
    flex-shrink: 0;
  }
  .seg-divider {
    width: 2.5px;
    height: 100%;
    background: #FAF9F5;
    flex-shrink: 0;
  }
  .seg-extra {
    height: 100%;
    border-radius: 0 6px 6px 0;
    flex-shrink: 0;
  }

  /* Darker left (6 planted) -> Lighter right (+extra) */
  .openai-planted    { background: #262629; }
  .openai-extra      { background: #6B6B73; }

  .google-planted    { background: #2E6FE3; }
  .google-extra      { background: #7EAFF8; }

  .anthropic-planted { background: #BE5B39; }
  .anthropic-extra   { background: #E09A80; }

  /* ONE single unified bottom line directly under the 5th bar (zero empty gap) */
  .bottom-bar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding-left: 33px;
    padding-top: 2px;
    font-family: "Consolas", ui-monospace, monospace;
    font-size: 13.5px;
    color: #7E7D76;
  }
  .bottom-center {
    color: #4A4943;
    font-weight: 600;
  }
  .bottom-center .muted {
    color: #8A8982;
    font-weight: 400;
  }
  .bottom-handle {
    color: #18181B;
    font-weight: 700;
    font-size: 14.5px;
  }
</style>
</head>
<body>
<div class="page">

  <div class="header">
    <h1>Blind PR Bug-Hunt: 5 Frontier Models</h1>
    <div class="subtitle">6 planted production bugs (13/13 unit tests green) · all 5 caught 6/6 + unintended real bugs · 0 false positives</div>
  </div>

  <div class="rows">

    <!-- 1. GPT-6.2 Sol -->
    <div class="row">
      <div class="rank">1</div>
      <div class="row-body">
        <div class="row-top">
          <div class="model-id">
            <div class="logo">
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none">
                <path d="M22.28 9.82a5.98 5.98 0 0 0-.52-4.91 6.05 6.05 0 0 0-6.51-2.9A6.07 6.07 0 0 0 4.98 4.18a5.98 5.98 0 0 0-4 2.9 6.05 6.05 0 0 0 .74 7.1 5.98 5.98 0 0 0 .51 4.91 6.05 6.05 0 0 0 6.51 2.9 5.98 5.98 0 0 0 4.5 2.01 6.06 6.06 0 0 0 5.77-4.21 5.99 5.99 0 0 0 4-2.9 6.06 6.06 0 0 0-.73-7.07zm-9.02 12.6a4.48 4.48 0 0 1-2.88-1.04l.14-.08 4.78-2.76a.8.8 0 0 0 .39-.68v-6.74l2.02 1.17a.07.07 0 0 1 .04.05v5.58a4.5 4.5 0 0 1-4.49 4.5zm-9.66-4.13a4.47 4.47 0 0 1-.54-3.01l.14.08 4.78 2.76a.77.77 0 0 0 .78 0l5.84-3.37v2.33a.08.08 0 0 1-.03.06L9.74 19.95a4.5 4.5 0 0 1-6.14-1.66zM2.34 7.9a4.49 4.49 0 0 1 2.37-1.97V11.6a.77.77 0 0 0 .39.68l5.81 3.35-2.02 1.17a.08.08 0 0 1-.07 0l-4.83-2.79A4.5 4.5 0 0 1 2.34 7.9zm16.6 3.86-5.84-3.37 2.02-1.16a.08.08 0 0 1 .07 0l4.83 2.79a4.49 4.49 0 0 1-.68 8.1v-5.68a.79.79 0 0 0-.4-.68zm2.01-3.02-.14-.09-4.77-2.78a.78.78 0 0 0-.79 0L9.41 9.23V6.9a.07.07 0 0 1 .03-.06l4.83-2.79a4.5 4.5 0 0 1 6.68 4.66zM8.31 12.86 6.29 11.7a.08.08 0 0 1-.04-.06V6.07a4.5 4.5 0 0 1 7.38-3.45l-.14.08-4.78 2.76a.8.8 0 0 0-.39.68l-.01 6.72zm1.1-2.37 2.6-1.5 2.6 1.5v3l-2.6 1.5-2.6-1.5v-3z" fill="#18181B"/>
              </svg>
            </div>
            <span class="model-name">GPT-6.2 Sol</span>
          </div>
          <div class="metrics-right">
            <span class="cost-tag good">$0.30 · $0.027/bug</span>
            <span class="score-val">11<span class="score-unit">bugs</span></span>
          </div>
        </div>
        <div class="track">
          <div class="seg-planted openai-planted"></div>
          <div class="seg-divider"></div>
          <div class="seg-extra openai-extra" style="width: calc(45.455% - 2.5px);"></div>
        </div>
      </div>
    </div>

    <!-- 2. Gemini 4 Hydrogen -->
    <div class="row">
      <div class="rank">2</div>
      <div class="row-body">
        <div class="row-top">
          <div class="model-id">
            <div class="logo">
              <svg width="23" height="23" viewBox="0 0 24 24">
                <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"/>
                <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"/>
                <path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"/>
                <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"/>
              </svg>
            </div>
            <span class="model-name">Gemini 4 Hydrogen</span>
          </div>
          <div class="metrics-right">
            <span class="cost-tag good">$0.28 · cheapest</span>
            <span class="score-val">9<span class="score-unit">bugs</span></span>
          </div>
        </div>
        <div class="track">
          <div class="seg-planted google-planted"></div>
          <div class="seg-divider"></div>
          <div class="seg-extra google-extra" style="width: calc(27.273% - 2.5px);"></div>
        </div>
      </div>
    </div>

    <!-- 3. Gemini 4 Neon -->
    <div class="row">
      <div class="rank">3</div>
      <div class="row-body">
        <div class="row-top">
          <div class="model-id">
            <div class="logo">
              <svg width="23" height="23" viewBox="0 0 24 24">
                <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"/>
                <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"/>
                <path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"/>
                <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"/>
              </svg>
            </div>
            <span class="model-name">Gemini 4 Neon</span>
          </div>
          <div class="metrics-right">
            <span class="cost-tag">$0.35 · $0.039/bug</span>
            <span class="score-val">9<span class="score-unit">bugs</span></span>
          </div>
        </div>
        <div class="track">
          <div class="seg-planted google-planted"></div>
          <div class="seg-divider"></div>
          <div class="seg-extra google-extra" style="width: calc(27.273% - 2.5px);"></div>
        </div>
      </div>
    </div>

    <!-- 4. Claude Opus 5.5 -->
    <div class="row">
      <div class="rank">4</div>
      <div class="row-body">
        <div class="row-top">
          <div class="model-id">
            <div class="logo">
              <svg width="24" height="20" viewBox="0 0 28 20" fill="none">
                <path d="M16.8 1H20.3L27 19H23.4L16.8 1Z" fill="#18181B"/>
                <path d="M7.6 1H11.4L18.1 19H14.5L13.1 15.1H5.9L4.5 19H1L7.6 1ZM7.0 12.1H12.0L9.5 5.1L7.0 12.1Z" fill="#18181B"/>
              </svg>
            </div>
            <span class="model-name">Claude Opus 5.5</span>
          </div>
          <div class="metrics-right">
            <span class="cost-tag">$0.47 · $0.052/bug</span>
            <span class="score-val">9<span class="score-unit">bugs</span></span>
          </div>
        </div>
        <div class="track">
          <div class="seg-planted anthropic-planted"></div>
          <div class="seg-divider"></div>
          <div class="seg-extra anthropic-extra" style="width: calc(27.273% - 2.5px);"></div>
        </div>
      </div>
    </div>

    <!-- 5. Gemini 4 Carbon -->
    <div class="row">
      <div class="rank">5</div>
      <div class="row-body">
        <div class="row-top">
          <div class="model-id">
            <div class="logo">
              <svg width="23" height="23" viewBox="0 0 24 24">
                <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z"/>
                <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z"/>
                <path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.07H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.93l2.85-2.22.81-.62z"/>
                <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.07l3.66 2.84c.87-2.6 3.3-4.53 6.16-4.53z"/>
              </svg>
            </div>
            <span class="model-name">Gemini 4 Carbon</span>
          </div>
          <div class="metrics-right">
            <span class="cost-tag warn">$0.85 · 3.1x Hydrogen</span>
            <span class="score-val">8<span class="score-unit">bugs</span></span>
          </div>
        </div>
        <div class="track">
          <div class="seg-planted google-planted"></div>
          <div class="seg-divider"></div>
          <div class="seg-extra google-extra" style="width: calc(18.182% - 2.5px);"></div>
        </div>
      </div>
    </div>

  </div>

  <!-- Everything cleanly merged into ONE compact bottom line -->
  <div class="bottom-bar">
    <div>github.com/statswire/ledgerbench · PR #1 · blind eval</div>
    <div class="bottom-center"><span class="muted">← 6 planted (100%)</span> &nbsp;|&nbsp; +5 extra real bugs →</div>
    <div class="bottom-handle">@StatsWire</div>
  </div>

</div>
</body>
</html>
"""


def find_browser() -> str:
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ]
    for path in candidates:
        if Path(path).exists():
            return path
    for cmd in ("chrome", "msedge", "chromium"):
        found = shutil.which(cmd)
        if found:
            return found
    raise RuntimeError("No headless Chrome/Edge browser found.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Render tight warm-paper 16:9 X benchmark PNG.")
    parser.add_argument("--out", type=Path, default=Path("results/exp01_pr1_clean_card.png"))
    parser.add_argument("--html", type=Path, default=Path("results/exp01_pr1_clean_card.html"))
    args = parser.parse_args()

    args.html.parent.mkdir(parents=True, exist_ok=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.html.write_text(HTML_TEMPLATE, encoding="utf-8", newline="\n")

    browser = find_browser()
    cmd = [
        browser,
        "--headless=new",
        "--disable-gpu",
        "--hide-scrollbars",
        "--force-device-scale-factor=2",
        "--window-size=1200,675",
        f"--screenshot={args.out.resolve()}",
        args.html.resolve().as_uri(),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if res.returncode != 0 or not args.out.exists():
        raise RuntimeError(f"Browser screenshot failed (rc={res.returncode}): {res.stderr}")
    print(f"Rendered 2400x1350 (16:9 2x Retina) PNG ({args.out.stat().st_size:,} bytes): {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
