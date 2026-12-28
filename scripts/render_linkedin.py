#!/usr/bin/env python3
"""Render edition.json into the #03 Swiss Monolith LinkedIn 4:5 portrait graphic (1080x1350 @ 2x = 2160x2700 PNG).

Design archetype: Asymmetric Swiss editorial poster (#03 Swiss Monolith) — radical negative space,
one monumental vertical SVG Heat Monolith bar + giant Charter hero headline, three "Also Moving" rows
that each carry a full-sentence headline and a full-sentence explanation over a momentum bar, a
high-contrast dark "Stat of the Day" block, and a crisp 30px colophon lemma ("Engineered by JM
Carbo-Arnau, distilled by Neon.").

Committed outputs (editions/YYYY/MM/DD/):
  linkedin.png                 2160x2700 2x retina print-pure PNG
  linkedin-caption.txt         ready-to-post LinkedIn copy + first-comment primary links
  thumbs/linkedin.jpg          lightweight 320x400 JPEG preview for GitHub READMEs

Ephemeral QA outputs (.runs/YYYY/MM/DD/, gitignored):
  edition-linkedin.html        strict static print HTML (0 scripts)
  edition-linkedin-mobile35.png 344x430 compact mobile-feed QA preview
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import html
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from common import (  # noqa: E402
    edition_dir,
    edition_pages_url,
    load_config,
    make_thumbnail,
    run_dir_for_date,
)

E = html.escape
COMPOUND_RE = re.compile(r"([A-Za-z0-9]+(?:-[A-Za-z0-9]+)+)")
SLASH_BREAK_RE = re.compile(r"/(?=\S)")
NB_MAX_CHARS = 16


def keep_compounds(text: str) -> str:
    """Escape text and keep short hyphenated compounds (AI-assisted, LLM-built) on one line.

    Long hyphenated slugs such as 'OpenEvals/local-llm-leaderboard' must stay breakable
    so they cannot overflow the fixed-width 4:5 poster and fail the L1 safe-frame gate.
    Slashes also get a <wbr> break opportunity for path-like names.
    """
    escaped = SLASH_BREAK_RE.sub("/<wbr>", E(text))

    def _wrap(match: re.Match[str]) -> str:
        token = match.group(1)
        if len(token) > NB_MAX_CHARS:
            return token
        return f'<span class="nb">{token}</span>'

    return COMPOUND_RE.sub(_wrap, escaped)


def format_short_date(edition_date: str) -> str:
    try:
        d = dt.date.fromisoformat(edition_date)
        return f"{d.day} {d.strftime('%b %Y')}".upper()
    except Exception:
        return edition_date.upper()


def big_figure_font_px(text: str) -> int:
    """Deterministic size step-down inside the 320px dark Stat of the Day card."""
    n = len((text or "").strip())
    if n <= 4:
        return 110
    if n <= 6:
        return 84
    if n <= 8:
        return 64
    return 50


def hero_headline_font_px(text: str) -> tuple[int, int]:
    """Deterministic Swiss headline sizing inside the right stage (generous Charter line-height prevents clamp-3 clipping)."""
    n = len((text or "").strip())
    if n <= 32:
        return 68, 78
    if n <= 48:
        return 60, 70
    return 54, 64


def row_headline_font_px(text: str) -> tuple[int, int]:
    """Mover headline sizing: two full lines at 34px, stepping down only for the longest ideas."""
    n = len((text or "").strip())
    if n <= 42:
        return 34, 40
    if n <= 52:
        return 32, 38
    if n <= 60:
        return 30, 36
    return 28, 34


def row_why_font_px(text: str) -> tuple[int, int]:
    """Mover sub-sentence sizing: two full lines, never below the 26px mobile floor."""
    n = len((text or "").strip())
    if n <= 64:
        return 30, 36
    if n <= 72:
        return 28, 34
    if n <= 84:
        return 27, 33
    return 26, 32


def render_monolith_bar_svg(heat: int, accent_color: str = "#C62828", height: int = 430) -> str:
    """Monumental Swiss vertical Heat Monolith (210 x height) with 25/50/75/100 tick rules."""
    h_val = max(0, min(100, int(heat)))
    scale = height / 560.0
    track_y = round(160 * scale)
    track_h = round(392 * scale)
    fill_h = round(track_h * (h_val / 100.0), 1)
    fill_y = round(track_y + (track_h - fill_h), 1)
    # 0.5px overlap keeps the fill flush with the axis after rasterisation
    draw_h = round(fill_h + 0.5, 1) if h_val > 0 else 0
    t25 = track_y + round(track_h * 0.75, 1)
    t50 = track_y + round(track_h * 0.50, 1)
    t75 = track_y + round(track_h * 0.25, 1)
    bot_y = track_y + track_h
    num_y = round(102 * scale)
    sub_y = round(138 * scale)
    num_px = max(84, round(112 * scale))

    return (
        f'<svg class="li-monolith-svg" data-heat="{h_val}" width="210" height="{height}" viewBox="0 0 210 {height}" '
        f'style="display:block;flex-shrink:0" aria-label="Lead story heat {h_val} of 100">'
        f'<text x="105" y="{num_y}" text-anchor="middle" font-family="Avenir Next,Helvetica Neue,sans-serif" '
        f'font-size="{num_px}" font-weight="800" fill="{accent_color}">{h_val}</text>'
        f'<text x="105" y="{sub_y}" text-anchor="middle" font-family="Avenir Next,Helvetica Neue,sans-serif" '
        f'font-size="26" font-weight="800" letter-spacing="0.06em" fill="#141413">HEAT / 100</text>'
        f'<rect x="48" y="{track_y}" width="114" height="{track_h}" fill="#8F8878" shape-rendering="crispEdges"/>'
        f'<rect x="48" y="{fill_y}" width="114" height="{draw_h}" fill="{accent_color}" shape-rendering="crispEdges"/>'
        f'<line x1="24" y1="{track_y}" x2="186" y2="{track_y}" stroke="#141413" stroke-width="4.5"/>'
        f'<line x1="30" y1="{t75}" x2="48" y2="{t75}" stroke="#141413" stroke-width="4.5"/>'
        f'<line x1="30" y1="{t50}" x2="48" y2="{t50}" stroke="#141413" stroke-width="4.5"/>'
        f'<line x1="30" y1="{t25}" x2="48" y2="{t25}" stroke="#141413" stroke-width="4.5"/>'
        f"</svg>"
    )


LI_CSS = """
:root {
  --bg-paper: #F7F5F0;
  --bg-track: #8F8878;
  --bg-dark: #141413;

  --rule-heavy: #141413;
  --rule-subtle: #C8C2B6;

  --ink-primary: #141413;
  --ink-secondary: #2B2925;
  --ink-muted: #455363;
  --ink-inverted: #FFFFFF;
  --ink-dark-sub: #F2EFE8;
  --ink-dark-kicker: #F3A89C;

  --accent-vermilion: #C62828;
  --accent-deep: #B02121;
  --accent-oxblood: #9E1B1B;

  --font-serif: "Charter", "Iowan Old Style", "Georgia", serif;
  --font-sans: "Avenir Next", -apple-system, BlinkMacSystemFont, "Helvetica Neue", sans-serif;
}

*, *::before, *::after { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  background: var(--bg-paper);
  color: var(--ink-primary);
  font-family: var(--font-sans);
  overflow: hidden;
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}

/* Exact Vertical Budget inside 1080x1350 (Safe Frame [56, 52, 1024, 1304] inside [44, 36, 1036, 1310]):
   52 top + 72 masthead + 430 monolith stage + 647 lower split + 62 footer + 46 bottom + flex gaps = 1350px */
.li-poster {
  width: 1080px;
  height: 1350px;
  background: var(--bg-paper);
  padding: 52px 56px 46px 56px;
  overflow: hidden;
  position: relative;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  font-variant-numeric: tabular-nums lining-nums;
}

.clamp-2 {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.clamp-3 {
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.clamp-4 {
  display: -webkit-box;
  -webkit-line-clamp: 4;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.nb { white-space: nowrap; }
.li-hero-headline, .li-hero-why, .li-row-headline, .li-row-why, .li-stat-note {
  overflow-wrap: anywhere;
}

/* BAND 1: Swiss Top Rule & Masthead */
.li-masthead {
  display: flex;
  justify-content: space-between;
  align-items: center;
  border-bottom: 3px solid var(--rule-heavy);
  padding-bottom: 18px;
  flex-shrink: 0;
  gap: 16px;
}
.li-mast-title {
  margin: 0;
  font-family: var(--font-sans);
  font-size: 30px;
  line-height: 36px;
  font-weight: 800;
  letter-spacing: 0.055em;
  color: var(--ink-primary);
  white-space: nowrap;
}
.li-pulse-pill {
  background: var(--bg-dark);
  color: var(--ink-inverted);
  padding: 8px 18px;
  font-family: var(--font-sans);
  font-size: 26px;
  line-height: 30px;
  font-weight: 800;
  letter-spacing: 0.05em;
  white-space: nowrap;
  flex-shrink: 0;
}

/* BAND 2: Asymmetric Swiss Monolith Hero Stage (Left 210px Vertical Bar | Right Editorial Copy) */
.li-stage {
  display: grid;
  grid-template-columns: 210px 1fr;
  gap: 40px;
  align-items: center;
  min-height: 430px;
  flex-shrink: 0;
}
.li-hero-copy {
  display: flex;
  flex-direction: column;
  gap: 18px;
  min-width: 0;
}
.li-hero-kicker {
  font-family: var(--font-sans);
  font-size: 30px;
  line-height: 34px;
  font-weight: 800;
  letter-spacing: 0.07em;
  color: var(--accent-vermilion);
  text-transform: uppercase;
}
.li-hero-headline {
  margin: 0;
  font-family: var(--font-serif);
  font-weight: 700;
  letter-spacing: -0.025em;
  color: var(--ink-primary);
  text-wrap: balance;
}
.li-hero-why {
  margin: 0;
  font-family: var(--font-sans);
  font-size: 34px;
  line-height: 43px;
  font-weight: 600;
  color: var(--ink-secondary);
  text-wrap: balance;
}

/* BAND 3: Lower 2-Zone Editorial Split (Left Also Moving #2-#4 | Right Dark Stat Anchor) */
.li-lower {
  border-top: 3px solid var(--rule-heavy);
  padding-top: 24px;
  display: grid;
  grid-template-columns: 1fr 300px;
  gap: 34px;
  align-items: stretch;
  flex-shrink: 0;
}
.li-also {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 18px;
  min-width: 0;
}
.li-also-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 16px;
}
.li-also-kicker {
  font-family: var(--font-sans);
  font-size: 28px;
  line-height: 32px;
  font-weight: 800;
  letter-spacing: 0.08em;
  color: var(--ink-secondary);
  text-transform: uppercase;
}
.li-also-scale {
  font-family: var(--font-sans);
  font-size: 26px;
  line-height: 30px;
  font-weight: 700;
  letter-spacing: 0.06em;
  color: var(--ink-secondary);
  text-transform: uppercase;
}
.li-row {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}
.li-row-head {
  display: grid;
  grid-template-columns: 44px 1fr 40px;
  gap: 10px;
  align-items: start;
  min-width: 0;
}
.li-row-num {
  font-family: var(--font-sans);
  font-size: 32px;
  line-height: 40px;
  font-weight: 800;
  color: var(--accent-deep);
  text-align: right;
  font-variant-numeric: tabular-nums lining-nums;
}
.li-row-text {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}
.li-row-headline {
  font-family: var(--font-sans);
  font-size: 34px;
  line-height: 40px;
  font-weight: 700;
  letter-spacing: -0.015em;
  color: var(--ink-primary);
}
.li-row-why {
  font-family: var(--font-sans);
  font-size: 30px;
  line-height: 36px;
  font-weight: 500;
  color: var(--ink-muted);
  text-wrap: balance;
}
.li-row-score {
  font-family: var(--font-sans);
  font-size: 30px;
  line-height: 38px;
  font-weight: 800;
  color: var(--ink-primary);
  text-align: right;
  font-variant-numeric: tabular-nums lining-nums;
}
.li-row-bar-wrap {
  display: flex;
  align-items: center;
  padding-right: 5px;
}
.li-row-track {
  flex: 1;
  height: 8px;
  background: var(--bg-track);
}
.li-row-fill {
  height: 100%;
  background: var(--ink-primary);
}

.li-stat-card {
  background: var(--bg-dark);
  margin: 22px 0;
  color: var(--ink-inverted);
  padding: 30px 18px 26px 18px;
  display: flex;
  flex-direction: column;
  justify-content: flex-start;
  gap: 18px;
  min-width: 0;
}
.li-stat-kicker {
  font-family: var(--font-sans);
  font-size: 26px;
  line-height: 30px;
  font-weight: 800;
  letter-spacing: 0.035em;
  color: var(--ink-dark-kicker);
  text-transform: uppercase;
  white-space: nowrap;
}
.li-radar-big {
  font-family: var(--font-sans);
  line-height: 0.95;
  font-weight: 800;
  letter-spacing: -0.03em;
  color: var(--ink-inverted);
  white-space: nowrap;
  margin-left: -9px;
}
.li-stat-source {
  margin-top: auto;
  padding-top: 16px;
  border-top: 1.5px solid #3A3833;
  font-family: var(--font-sans);
  font-size: 26px;
  line-height: 30px;
  font-weight: 700;
  letter-spacing: 0.07em;
  color: #C8C2B6;
  text-transform: uppercase;
}
.li-stat-note {
  font-family: var(--font-sans);
  font-size: 28px;
  line-height: 34px;
  font-weight: 600;
  color: var(--ink-dark-sub);
  text-wrap: balance;
}
.li-stat-body {
  flex: 1;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 18px;
  min-height: 0;
}

/* BAND 4: Hardened 30px Upright Bold Colophon Lemma */
.li-footer {
  border-top: 2.5px solid var(--rule-subtle);
  padding-top: 18px;
  text-align: center;
  font-family: var(--font-sans);
  font-size: 30px;
  line-height: 34px;
  font-weight: 700;
  letter-spacing: 0.012em;
  color: var(--ink-primary);
  white-space: nowrap;
  flex-shrink: 0;
}
"""


def render_linkedin_html(edition: dict[str, Any]) -> str:
    mh = edition["masthead"]
    trends = sorted(edition["trends"], key=lambda t: int(t["rank"]))
    radar = edition["radar"]

    hero = trends[0]
    secondary = trends[1:4]
    fig = next((r for r in radar if r.get("slot") == "figure"), None)

    pulse_idx = int(mh["pulse_index"])
    pulse_band = str(mh["pulse_band"])
    short_date = format_short_date(edition["edition_date"])
    is_hot = pulse_band in ("SEISMIC", "HEATED")
    accent_col = "#C62828" if is_hot else "#1D5687"

    hero_hl = str(hero.get("plain_headline") or hero["headline"]).strip()
    hero_why = str(hero.get("plain_summary") or hero["why_it_matters"]).strip()
    h_fs, h_lh = hero_headline_font_px(hero_hl)

    rows_html: list[str] = []
    for t in secondary:
        heat = max(0, min(100, int(t["heat"])))
        label = str(t.get("plain_headline") or t.get("headline") or "").strip()
        why = str(t.get("plain_summary") or t.get("why_it_matters") or "").strip()
        hl_fs, hl_lh = row_headline_font_px(label)
        why_fs, why_lh = row_why_font_px(why)
        rows_html.append(
            f"""
            <article class="li-row">
              <div class="li-row-head">
                <span class="li-row-num">{int(t['rank']):02d}</span>
                <div class="li-row-text">
                  <div class="li-row-headline clamp-2" style="font-size:{hl_fs}px;line-height:{hl_lh}px">{keep_compounds(label)}</div>
                  <div class="li-row-why clamp-2" style="font-size:{why_fs}px;line-height:{why_lh}px">{keep_compounds(why)}</div>
                </div>
                <span class="li-row-score">{heat}</span>
              </div>
              <div class="li-row-bar-wrap">
                <div class="li-row-track"><div class="li-row-fill" style="width:{heat}%"></div></div>
              </div>
            </article>
            """
        )

    if fig:
        bf = str(fig.get("big_figure", "")).strip()
        bf_px = big_figure_font_px(bf)
        stat_note = str(fig.get("plain_note") or fig.get("note") or "").strip()
        stat_source = str(fig.get("source_label", "")).strip()
    else:
        bf = f"{pulse_idx}"
        bf_px = 110
        stat_note = str(mh.get("tagline") or "Daily AI signal intensity index.")
        stat_source = "AI TRENDS DAILY" 

    lemma_txt = str(load_config().get("lemma") or "Engineered by JM Carbo-Arnau, distilled by Neon.").strip()

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=1080,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:;">
<title>{E(mh['title'])} — LinkedIn Swiss Monolith ({E(edition['edition_date'])})</title>
<style>{LI_CSS}</style>
</head>
<body>
<main class="li-poster" id="li-poster">
  <header class="li-masthead">
    <h1 class="li-mast-title">{E(mh['title'])} · {E(short_date)}</h1>
    <span class="li-pulse-pill">PULSE {pulse_idx}/100 · {E(pulse_band)}</span>
  </header>

  <section class="li-stage" aria-label="Lead AI Story">
    {render_monolith_bar_svg(int(hero['heat']), accent_color=accent_col)}
    <div class="li-hero-copy">
      <div class="li-hero-kicker" style="color:{accent_col}">#1 STORY TODAY</div>
      <h2 class="li-hero-headline clamp-3" style="font-size:{h_fs}px;line-height:{h_lh}px">{keep_compounds(hero_hl)}</h2>
      <p class="li-hero-why clamp-4">{keep_compounds(hero_why)}</p>
    </div>
  </section>

  <section class="li-lower" aria-label="Also Moving and Stat of the Day">
    <div class="li-also">
      <div class="li-also-head">
        <span class="li-also-kicker">ALSO MOVING</span>
        <span class="li-also-scale">HEAT / 100</span>
      </div>
      {"".join(rows_html)}
    </div>
    <aside class="li-stat-card" aria-label="Stat of the Day">
      <div class="li-stat-kicker">STAT OF THE DAY</div>
      <div class="li-stat-body">
        <div class="li-radar-big" style="font-size:{bf_px}px">{E(bf)}</div>
        <div class="li-stat-note clamp-3">{keep_compounds(stat_note)}</div>
      </div>
      <div class="li-stat-source">{E(stat_source)}</div>
    </aside>
  </section>

  <footer class="li-footer">{E(lemma_txt)}</footer>
</main>
</body>
</html>
"""


def build_linkedin_caption(edition: dict[str, Any]) -> str:
    """Deterministically build a crisp LinkedIn post caption covering all trends + radar + first-comment primary links."""
    mh = edition["masthead"]
    sh = edition["source_health"]
    trends = sorted(edition["trends"], key=lambda t: int(t["rank"]))
    radar = edition["radar"]
    short_date = format_short_date(edition["edition_date"])

    pages_url = edition_pages_url(edition["edition_date"])
    lines = [
        f"What's cooking in AI today ({short_date}) — Pulse {mh['pulse_index']}/100 ({mh['pulse_band']}) · {mh['mood_label']}.",
        "",
        f"Full briefing & broadsheet: {pages_url}",
        "",
        mh["tagline"],
        "",
        f"Top {len(trends)} signals from the last {int(edition.get('window_hours', 48))} hours:",
    ]
    for t in trends:
        lines.append(f"#{t['rank']} {t['headline']} — {t['why_it_matters']}")
    lines.append("")
    lines.append("Builder Radar:")
    for r in radar:
        if r["slot"] == "figure":
            lines.append(f"• {r['kicker']}: {r['big_figure']} — {r['note']} ({r['source_label']})")
        else:
            lines.append(f"• {r['kicker']}: {r['title']} ({r['metric']}) — {r['note']}")
    lemma_txt = str(load_config().get("lemma") or "").strip()
    total_sources = int(sh["ok"]) + int(sh["degraded"]) + int(sh["unavailable"])
    feed_desc = "historical public archives" if sh.get("mode") == "historical_backfill" else "live public feeds"
    lines.extend(
        [
            "",
            f"Compiled from {sh['ok']}/{total_sources} {feed_desc} "
            f"({sh['total_raw_signals']} signals -> {sh['total_clusters']} clusters).",
            "Primary links in the first comment below.",
        ]
    )
    if lemma_txt:
        lines.extend(["", lemma_txt])
    lines.extend(
        [
            "",
            "#AI #MachineLearning #OpenSourceAI #AIAgents #TechLeadership",
            "",
            "--- FIRST COMMENT (PRIMARY SOURCES) ---",
        ]
    )
    for t in trends:
        src = (t.get("sources") or [{}])[0]
        if src.get("url"):
            lines.append(f"#{t['rank']} {t['headline']}: {src['url']}")
    for r in radar:
        if r.get("url"):
            label = r.get("title") or f"{r.get('big_figure')} ({r.get('source_label')})"
            lines.append(f"[{r['kicker']}] {label}: {r['url']}")
    return "\n".join(lines) + "\n"


def export_linkedin_png(
    html_path: Path,
    png_path: Path,
    mobile_preview_path: Path | None = None,
    browser: Any | None = None,
) -> None:
    if browser is not None:
        page = browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=2)
        page.goto(html_path.resolve().as_uri(), wait_until="load")
        page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
        page.screenshot(path=str(png_path), full_page=False, clip={"x": 0, "y": 0, "width": 1080, "height": 1350})
        page.close()
        if mobile_preview_path is not None:
            b64 = base64.b64encode(png_path.read_bytes()).decode("ascii")
            m_page = browser.new_page(viewport={"width": 344, "height": 430}, device_scale_factor=1)
            m_page.set_content(
                f"<!DOCTYPE html><html><body style='margin:0;background:#F3F2EF'>"
                f"<img src='data:image/png;base64,{b64}' style='width:344px;height:430px;display:block'/></body></html>",
                wait_until="load",
            )
            m_page.screenshot(path=str(mobile_preview_path), full_page=False)
            m_page.close()
        return

    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        br = p.chromium.launch()
        try:
            export_linkedin_png(html_path, png_path, mobile_preview_path=mobile_preview_path, browser=br)
        finally:
            br.close()


def render_linkedin_day(
    edition: dict[str, Any],
    run_dir: Path | None = None,
    force: bool = False,
    skip_png: bool = False,
    browser: Any | None = None,
) -> tuple[Path, Path, Path]:
    """Render LinkedIn #03 PNG + caption + thumbnail into editions/YYYY/MM/DD/ (and HTML into .runs/YYYY/MM/DD/)."""
    day = edition["edition_date"]
    day_dir = edition_dir(day)
    day_dir.mkdir(parents=True, exist_ok=True)
    rdir = run_dir or run_dir_for_date(day)
    rdir.mkdir(parents=True, exist_ok=True)

    html_text = render_linkedin_html(edition)
    caption_text = build_linkedin_caption(edition)

    html_run = rdir / "edition-linkedin.html"
    mobile_run = rdir / "edition-linkedin-mobile35.png"
    png_arch = day_dir / "linkedin.png"
    caption_arch = day_dir / "linkedin-caption.txt"
    thumb_arch = day_dir / "thumbs" / "linkedin.jpg"

    if png_arch.exists() and not force and not skip_png:
        raise FileExistsError(f"LinkedIn archive already exists: {png_arch} (pass --force to re-render)")

    html_run.write_text(html_text, encoding="utf-8")
    caption_arch.write_text(caption_text, encoding="utf-8")

    if not skip_png:
        export_linkedin_png(html_run, png_arch, mobile_preview_path=mobile_run, browser=browser)
        make_thumbnail(png_arch, thumb_arch, width=320, height=400, quality=82, browser=browser)

    return html_run, png_arch, caption_arch


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render 4:5 LinkedIn Swiss Monolith PNG (2160x2700) from edition.json.")
    parser.add_argument("input_path", help="Directory containing edition.json, or path to edition.json")
    parser.add_argument("--force", action="store_true", help="Overwrite existing LinkedIn PNG for that date")
    parser.add_argument("--no-png", action="store_true", help="Skip Playwright PNG export (HTML + caption only)")
    args = parser.parse_args(argv)

    inp = Path(args.input_path).expanduser().resolve()
    ed_path = inp if inp.is_file() else (inp / "edition.json")
    if not ed_path.is_file():
        print(f"ERROR: missing {ed_path}", file=sys.stderr)
        return 1

    edition = json.loads(ed_path.read_text(encoding="utf-8"))
    html_run, png_arch, caption_arch = render_linkedin_day(
        edition, force=args.force, skip_png=args.no_png
    )
    print(f"LINKEDIN_HTML={html_run}")
    if not args.no_png:
        print(f"LINKEDIN_PNG={png_arch}")
    print(f"LINKEDIN_CAPTION={caption_arch}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
