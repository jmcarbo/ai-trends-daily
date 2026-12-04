#!/usr/bin/env python3
"""Deterministic static site generator for ai-trends-daily (_site/).

Builds an accessible, responsive, zero-CDN publication site from committed
editions/YYYY/MM/DD/ artifacts without mutating the committed git tree.

Outputs under _site/ (configurable via --output):
  .nojekyll
  index.html                        Front page with latest edition, ledger, Pulse sparkline & archive
  404.html                          Self-contained fallback page resolving /ai-trends-daily/ vs /
  privacy.html                      Privacy policy for the site and LinkedIn integration
  feed.xml                          RSS 2.0 feed (latest 30 editions newest-first)
  sitemap.xml                       XML sitemap covering all static site pages
  robots.txt                        Robots directive + Sitemap pointer
  assets/site.css                   FT/Swiss warm-paper stylesheet (zero external fonts/CDNs)
  assets/site.js                    Lightbox, clipboard copy, keyboard pager, Pulse readout, archive search
  archive/index.html                Progressive-enhancement searchable archive
  archive/search-index.json         Compact JSON index for instant client-side filtering
  editions/YYYY/index.html          Year archive with Pulse trajectory & month cards
  editions/YYYY/MM/index.html       Month visual gallery grouped by ISO week
  editions/YYYY/MM/DD/index.html    Day briefing with graphics, copyable LinkedIn caption & provenance
  editions/YYYY/MM/DD/edition.html  Interactive broadsheet with Archive link rewritten for Pages
  editions/YYYY/MM/DD/...           Copied PNGs, JPEGs, edition.json, and linkedin-caption.txt
"""
from __future__ import annotations

import argparse
import calendar
import datetime as dt
import email.utils
import html
import json
import os
import re
import shutil
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from xml.sax.saxutils import escape as xml_escape

sys.path.insert(0, str(Path(__file__).parent))
from common import (  # noqa: E402
    FAMILY_CODES,
    PILLAR_LABELS,
    PILLAR_ORDER,
    PULSE_BANDS,
    editions_root,
    is_safe_https_url,
    list_committed_editions,
    load_config,
    pages_base_url,
    repo_root,
    site_root,
)
from render import (  # noqa: E402
    CAT_COLORS,
    STAGE_META,
    cat_glyph_svg,
    render_heat_bar_svg,
    render_mood_gauge_svg,
    stage_glyph_svg,
)

E = html.escape
REPO_GITHUB_URL = "https://github.com/jmcarbo/ai-trends-daily"

FAVICON_DATA_URI = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
    "%3Crect width='32' height='32' fill='%23FAF7F2'/%3E"
    "%3Crect x='2' y='2' width='28' height='4' fill='%23B8292F'/%3E"
    "%3Crect x='2' y='26' width='28' height='2' fill='%23181715'/%3E"
    "%3Ctext x='16' y='22' text-anchor='middle' font-family='Georgia,serif' "
    "font-size='15' font-weight='700' fill='%23181715'%3EAI%3C/text%3E%3C/svg%3E"
)

ARCHIVE_LINK_SPAN_RE = re.compile(r'(?:<span>\s*)?<a\s+href="[^"]*README\.md"[^>]*>Archive</a>(?:\s*</span>)?')

SITE_CSS = """\
:root {
  --bg-paper: #FAF7F2;
  --bg-canvas-frame: #EDE6DA;
  --bg-surface: #F2ECE0;
  --bg-surface-elevated: #F5EFE4;
  --bg-surface-hover: #ECE4D6;
  --bar-track: #E3DACB;

  --rule-heavy: #181715;
  --rule-medium: #BFB4A1;
  --rule-subtle: #DFD6C5;

  --ink-primary: #181715;
  --ink-secondary: #3D3832;
  --ink-muted: #585148;
  --ink-inverted: #FFFDF9;

  --accent-hero-ink: #9E1F28;
  --accent-hero-bar: #B8292F;
  --accent-hero-wash: #F5E2E4;

  --pillar-models-ink: #143F66;
  --pillar-models-bar: #226296;
  --pillar-models-wash: #CFE1F0;
  --pillar-agents-ink: #733D05;
  --pillar-agents-bar: #A35A0D;
  --pillar-agents-wash: #F0DEC4;
  --pillar-opensource-ink: #144B37;
  --pillar-opensource-bar: #237356;
  --pillar-opensource-wash: #CBE4D9;
  --pillar-research-ink: #4C2766;
  --pillar-research-bar: #6F4091;
  --pillar-research-wash: #E0D3EB;
  --pillar-industry-ink: #313B46;
  --pillar-industry-bar: #526070;
  --pillar-industry-wash: #D5DCE3;

  --font-serif: "Charter", "Iowan Old Style", "Georgia", serif;
  --font-sans: -apple-system, BlinkMacSystemFont, "Avenir Next", "Helvetica Neue", sans-serif;
  --font-kicker: "Avenir Next", -apple-system, "Helvetica Neue", sans-serif;
  --font-mono: "SF Mono", ui-monospace, "Menlo", monospace;
}

*, *::before, *::after {
  box-sizing: border-box;
}

html, body {
  margin: 0;
  padding: 0;
  background: var(--bg-paper);
  color: var(--ink-primary);
  font-family: var(--font-sans);
  line-height: 1.55;
  overflow-x: clip;
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
  font-variant-numeric: tabular-nums lining-nums;
}

img, svg {
  max-width: 100%;
  height: auto;
}

a {
  color: var(--ink-primary);
  text-underline-offset: 3px;
  text-decoration-thickness: 1.5px;
}

a:hover {
  color: var(--accent-hero-ink);
}

:focus-visible {
  outline: 2.5px solid var(--accent-hero-ink);
  outline-offset: 2px;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

.skip-link {
  position: absolute;
  left: -9999px;
  top: 8px;
  z-index: 200;
  background: var(--ink-primary);
  color: var(--ink-inverted);
  padding: 10px 16px;
  min-height: 44px;
  display: inline-flex;
  align-items: center;
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 700;
  text-decoration: none;
}

.skip-link:focus {
  left: 12px;
}

.site-container {
  max-width: 1200px;
  margin: 0 auto;
  padding: 0 clamp(16px, 3vw, 32px);
}

/* Header & Masthead */
.site-header {
  padding-top: 14px;
  background: var(--bg-paper);
}

.masthead-frame {
  position: relative;
  border-top: 2px solid var(--rule-heavy);
  border-bottom: 2px solid var(--rule-heavy);
  padding: 16px 0 12px 0;
}

.masthead-frame::after {
  content: "";
  position: absolute;
  left: 0;
  right: 0;
  bottom: -5px;
  height: 1px;
  background: var(--rule-heavy);
}

.top-notch {
  position: absolute;
  top: -5px;
  left: 0;
  width: 64px;
  height: 5px;
  background: var(--accent-hero-bar);
}

.masthead-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 16px 24px;
  align-items: center;
}

.masthead-brand-col,
.masthead-pulse-col {
  min-width: 0;
}

.kicker-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  margin-bottom: 4px;
}

.kicker {
  font-family: var(--font-kicker);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--accent-hero-ink);
}

.mono-meta {
  font-family: var(--font-mono);
  font-size: 11.5px;
  font-weight: 600;
  color: var(--ink-muted);
}

.brand-wordmark {
  display: inline-flex;
  align-items: center;
  min-height: 44px;
  padding: 4px 0;
  font-family: var(--font-serif);
  font-size: clamp(24px, 3.2vw, 34px);
  line-height: 1.1;
  font-weight: 700;
  letter-spacing: -0.025em;
  color: var(--ink-primary);
  text-decoration: none;
}

.brand-wordmark:hover {
  color: var(--accent-hero-ink);
}

.brand-subtitle {
  margin: 4px 0 0 0;
  font-family: var(--font-serif);
  font-style: italic;
  font-size: 14px;
  color: var(--ink-secondary);
}

.masthead-pulse-box {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 5px;
  background: var(--bg-surface);
  border: 1px solid var(--rule-medium);
  padding: 10px 14px;
}

.pulse-readout-inline {
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 700;
  color: var(--ink-primary);
}

.pulse-mood-inline {
  font-family: var(--font-kicker);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: var(--accent-hero-ink);
}

/* Primary Nav */
.site-nav {
  margin-top: 10px;
  border-bottom: 1px solid var(--rule-medium);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px 12px;
  padding: 4px 0;
}

.nav-links {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 8px;
}

.nav-link {
  display: inline-flex;
  align-items: center;
  min-height: 44px;
  padding: 6px 12px;
  font-family: var(--font-kicker);
  font-size: 12.5px;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  text-decoration: none;
  color: var(--ink-secondary);
  border-bottom: 2px solid transparent;
}

.nav-link:hover {
  background: var(--bg-surface);
  color: var(--ink-primary);
}

.nav-link[aria-current="page"] {
  color: var(--accent-hero-ink);
  border-bottom-color: var(--accent-hero-bar);
  background: var(--bg-surface-elevated);
}

/* Main */
.site-main {
  padding: 20px 0 48px 0;
}

.page-title {
  margin: 6px 0 8px 0;
  font-family: var(--font-serif);
  font-size: clamp(28px, 4vw, 42px);
  line-height: 1.15;
  font-weight: 700;
  letter-spacing: -0.025em;
  color: var(--ink-primary);
  overflow-wrap: anywhere;
}

.page-deck {
  margin: 0;
  font-size: 16.5px;
  line-height: 1.5;
  color: var(--ink-secondary);
  max-width: 78ch;
}

.section-block {
  margin-top: 28px;
  padding-top: 20px;
  border-top: 2px solid var(--rule-heavy);
}

.section-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px 16px;
  margin-bottom: 14px;
}

.section-title {
  margin: 0;
  font-family: var(--font-serif);
  font-size: clamp(21px, 2.5vw, 26px);
  line-height: 1.2;
  font-weight: 700;
  letter-spacing: -0.015em;
}

/* Breadcrumb & Pagers */
.breadcrumb {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 2px 6px;
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--ink-muted);
  margin-bottom: 8px;
}

.breadcrumb a {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 44px;
  min-width: 44px;
  padding: 0 8px;
  color: var(--ink-secondary);
  text-decoration: none;
}

.breadcrumb a:hover {
  text-decoration: underline;
  color: var(--accent-hero-ink);
}

.pager-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
  background: var(--bg-surface);
  border: 1px solid var(--rule-medium);
  padding: 6px 10px;
  margin: 14px 0;
}

.pager-link,
.pager-muted {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 44px;
  padding: 6px 12px;
  font-family: var(--font-mono);
  font-size: 12.5px;
  font-weight: 700;
  text-decoration: none;
  border: 1px solid transparent;
}

.pager-link {
  color: var(--ink-primary);
  background: var(--bg-paper);
  border-color: var(--rule-medium);
}

.pager-link:hover {
  background: var(--bg-surface-hover);
  border-color: var(--rule-heavy);
  color: var(--accent-hero-ink);
}

.pager-muted {
  color: var(--ink-muted);
}

.pager-center {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

/* Buttons & Badges */
.btn-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-top: 16px;
}

.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-height: 44px;
  padding: 9px 16px;
  font-family: var(--font-kicker);
  font-size: 12.5px;
  font-weight: 700;
  letter-spacing: 0.05em;
  text-transform: uppercase;
  text-decoration: none;
  border: 1px solid var(--rule-heavy);
  background: var(--bg-paper);
  color: var(--ink-primary);
  cursor: pointer;
}

.btn:hover {
  background: var(--bg-surface-hover);
  color: var(--accent-hero-ink);
}

.btn-primary {
  background: var(--ink-primary);
  color: var(--ink-inverted);
  border-color: var(--ink-primary);
}

.btn-primary:hover {
  background: var(--accent-hero-ink);
  border-color: var(--accent-hero-ink);
  color: var(--ink-inverted);
}

.btn-accent {
  background: var(--accent-hero-wash);
  color: var(--accent-hero-ink);
  border-color: var(--accent-hero-bar);
}

.btn-accent:hover {
  background: var(--accent-hero-bar);
  color: var(--ink-inverted);
}

.pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  font-family: var(--font-kicker);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  border-radius: 2px;
  white-space: nowrap;
}

.rank-badge {
  background: var(--ink-primary);
  color: var(--ink-inverted);
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 700;
  padding: 3px 8px;
}

.rank-badge.is-rank-1 {
  background: var(--accent-hero-bar);
}

/* Hero Card */
.hero-panel {
  position: relative;
  background: var(--bg-surface-elevated);
  border: 1px solid var(--rule-medium);
  border-top: 4px solid var(--accent-hero-bar);
  padding: clamp(16px, 2.5vw, 26px);
}

.hero-lead-title {
  margin: 8px 0 8px 0;
  font-family: var(--font-serif);
  font-size: clamp(24px, 3vw, 34px);
  line-height: 1.18;
  font-weight: 700;
  letter-spacing: -0.02em;
}

.hero-lead-title a {
  text-decoration: none;
}

.hero-lead-title a:hover {
  text-decoration: underline;
}

.pulse-bar-wrap {
  margin-top: 16px;
}

.pillar-bar {
  display: flex;
  width: 100%;
  height: 22px;
  border: 1px solid var(--rule-heavy);
  background: var(--bg-paper);
  gap: 2px;
  padding: 2px;
}

.pillar-bar-seg {
  min-width: 6px;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  padding: 0 4px;
}

.pillar-bar-lbl {
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 700;
  color: var(--ink-inverted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.pillar-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}

.pillar-legend .pill {
  font-size: 12px;
}

/* Dual Graphics Showcase */
.graphics-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.45fr) minmax(0, 1fr);
  gap: 18px;
  margin-top: 20px;
  align-items: stretch;
}

.graphic-card {
  min-width: 0;
  background: var(--bg-paper);
  border: 1px solid var(--rule-medium);
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.graphic-card-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.thumb-trigger,
.graphic-frame {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  min-height: 44px;
  padding: 6px;
  margin: 0;
  background: var(--bg-surface);
  border: 1px solid var(--rule-medium);
  cursor: pointer;
  text-align: center;
}

.thumb-trigger:hover,
.graphic-frame:hover {
  border-color: var(--accent-hero-ink);
  background: var(--bg-surface-hover);
}

.thumb-trigger img,
.graphic-frame img {
  display: block;
  margin: 0 auto;
  width: 100%;
  height: auto;
  object-fit: contain;
}

@media (min-width: 860px) {
  .graphic-frame {
    height: 330px;
  }
  .graphic-frame img {
    max-height: 100%;
    max-width: 100%;
    width: auto;
    height: auto;
  }
}

.graphic-card-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.inline-action-link {
  display: inline-flex;
  align-items: center;
  min-height: 44px;
  padding: 4px 10px;
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 700;
  text-decoration: none;
  background: var(--bg-surface);
  border: 1px solid var(--rule-medium);
}

.inline-action-link:hover {
  background: var(--bg-surface-hover);
  border-color: var(--rule-heavy);
}

/* Filter Pills */
.filter-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin: 12px 0;
}

.filter-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 44px;
  padding: 7px 13px;
  font-family: var(--font-kicker);
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.05em;
  text-transform: uppercase;
  border: 1px solid var(--rule-medium);
  background: var(--bg-surface);
  color: var(--ink-primary);
  cursor: pointer;
}

.filter-pill:hover {
  background: var(--bg-surface-hover);
  border-color: var(--rule-heavy);
}

.filter-pill[aria-pressed="true"] {
  background: var(--ink-primary);
  color: var(--ink-inverted);
  border-color: var(--ink-primary);
}

/* Signal Cards & Ledger */
.signals-list {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.signal-card {
  min-width: 0;
  background: var(--bg-surface-elevated);
  border: 1px solid var(--rule-medium);
  border-left: 4px solid var(--signal-accent, var(--rule-heavy));
  padding: 16px 18px;
}

.signal-card.is-hero {
  background: var(--bg-paper);
  border-color: var(--rule-heavy);
  border-left-width: 5px;
}

.signal-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 16px;
  margin-bottom: 10px;
}

.signal-badges {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.signal-metrics {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  font-family: var(--font-mono);
  font-size: 12.5px;
  color: var(--ink-secondary);
}

.heat-readout {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  font-weight: 700;
  color: var(--ink-primary);
}

.signal-headline {
  margin: 0 0 6px 0;
  font-family: var(--font-serif);
  font-size: clamp(19px, 2.2vw, 23px);
  line-height: 1.24;
  font-weight: 700;
  overflow-wrap: anywhere;
}

.signal-why {
  margin: 0 0 8px 0;
  font-size: 15.5px;
  font-weight: 600;
  color: var(--ink-primary);
}

.signal-detail {
  margin: 0 0 10px 0;
  font-size: 14.5px;
  color: var(--ink-secondary);
}

.consensus-pips {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 3px 8px;
  background: var(--bg-paper);
  border: 1px solid var(--rule-subtle);
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 700;
  color: var(--ink-secondary);
}

.pip {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--bar-track);
  display: inline-block;
}

.pip.is-on {
  background: var(--ink-primary);
}

.signal-sources {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}

.source-link {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 44px;
  padding: 6px 12px;
  background: var(--bg-paper);
  border: 1px solid var(--rule-medium);
  font-size: 13px;
  text-decoration: none;
  max-width: 100%;
  overflow-wrap: anywhere;
}

.source-link:hover {
  background: var(--bg-surface-hover);
  border-color: var(--rule-heavy);
}

.source-fam {
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 700;
  padding: 2px 5px;
  background: var(--bg-surface);
  border: 1px solid var(--rule-medium);
  color: var(--ink-secondary);
}

/* Collapsible Details */
details.editorial-details {
  margin-top: 12px;
  background: var(--bg-paper);
  border: 1px solid var(--rule-medium);
  padding: 10px 14px;
}

details.editorial-details > summary {
  cursor: pointer;
  min-height: 44px;
  display: flex;
  align-items: center;
  font-family: var(--font-kicker);
  font-size: 13px;
  font-weight: 700;
  letter-spacing: 0.05em;
  text-transform: uppercase;
  color: var(--ink-primary);
}

.details-body {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px solid var(--rule-subtle);
}

.caption-pre {
  background: var(--bg-surface);
  border: 1px solid var(--rule-medium);
  padding: 12px 14px;
  font-family: var(--font-mono);
  font-size: 12.5px;
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  margin: 8px 0;
}

/* Radar Grid */
.radar-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.radar-card {
  min-width: 0;
  background: var(--bg-surface);
  border: 1px solid var(--rule-medium);
  border-top: 3px solid var(--slot-accent, var(--rule-heavy));
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.radar-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}

.radar-title {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 18px;
  line-height: 1.25;
  font-weight: 700;
  overflow-wrap: anywhere;
}

.radar-big-figure {
  font-family: var(--font-serif);
  font-size: 28px;
  line-height: 1.1;
  font-weight: 700;
  color: var(--ink-primary);
}

.radar-note {
  margin: 0;
  font-size: 14px;
  color: var(--ink-secondary);
}

.radar-detail {
  margin: 0;
  font-size: 13px;
  color: var(--ink-muted);
}

.radar-footer {
  margin-top: auto;
  padding-top: 6px;
}

.radar-footer .inline-action-link {
  width: 100%;
  justify-content: center;
}

/* Pulse Sparkline */
.pulse-chart-card {
  background: var(--bg-surface-elevated);
  border: 1px solid var(--rule-medium);
  padding: 16px;
}

.pulse-readout-bar {
  background: var(--bg-paper);
  border: 1px solid var(--rule-medium);
  border-left: 4px solid var(--accent-hero-bar);
  padding: 10px 14px;
  font-family: var(--font-mono);
  font-size: 13px;
  color: var(--ink-primary);
  margin-bottom: 12px;
  overflow-wrap: anywhere;
}

.chart-scroll {
  overflow-x: auto;
  max-width: 100%;
  -webkit-overflow-scrolling: touch;
  border: 1px solid var(--rule-subtle);
  background: var(--bg-paper);
  padding: 6px;
}

.pulse-chart-svg {
  min-width: 640px;
  width: 100%;
  height: auto;
  display: block;
}

.pulse-point-link:focus .pulse-dot,
.pulse-point-link:hover .pulse-dot {
  r: 6.5;
  fill: var(--accent-hero-bar);
  stroke: var(--ink-primary);
  stroke-width: 2;
}

/* Archive & Gallery Grids */
.card-grid-3 {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}

.card-grid-2 {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.archive-auto-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 16px;
}

.year-banner {
  background: var(--bg-surface-elevated);
  border: 1px solid var(--rule-medium);
  padding: 16px 18px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px 20px;
}

.archive-card {
  min-width: 0;
  background: var(--bg-surface-elevated);
  border: 1px solid var(--rule-medium);
  padding: 14px 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  justify-content: space-between;
}

.archive-card-head {
  flex: 1 1 auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.archive-card-title {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 19px;
  line-height: 1.25;
  font-weight: 700;
  overflow-wrap: anywhere;
}

.archive-card-title a,
.card-date-link {
  display: inline-flex;
  align-items: center;
  min-height: 44px;
}

.gallery-thumbs {
  display: grid;
  grid-template-columns: minmax(0, 1.55fr) minmax(0, 1fr);
  gap: 8px;
}

.stats-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin: 14px 0;
}

.stat-box {
  min-width: 0;
  background: var(--bg-surface);
  border: 1px solid var(--rule-medium);
  padding: 12px 14px;
}

.stat-label {
  font-family: var(--font-kicker);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--ink-muted);
}

.stat-value {
  margin-top: 4px;
  font-family: var(--font-serif);
  font-size: 24px;
  font-weight: 700;
  color: var(--ink-primary);
}

/* Archive Search Controls */
.search-controls {
  background: var(--bg-surface-elevated);
  border: 1px solid var(--rule-medium);
  padding: 16px;
  margin-bottom: 18px;
}

.search-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  gap: 10px;
  align-items: end;
}

.field-group {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.field-label {
  font-family: var(--font-kicker);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--ink-secondary);
}

.text-input,
.select-input {
  width: 100%;
  min-height: 44px;
  padding: 8px 12px;
  font-family: var(--font-sans);
  font-size: 15px;
  color: var(--ink-primary);
  background: var(--bg-paper);
  border: 1px solid var(--rule-heavy);
}

/* Ambient List */
.ambient-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 16px;
}

.ambient-item {
  min-width: 0;
  padding: 8px 10px;
  background: var(--bg-surface);
  border: 1px solid var(--rule-subtle);
  display: flex;
  flex-direction: column;
  gap: 4px;
}

/* Lightbox Dialog */
dialog.lightbox-dialog {
  width: min(94vw, 1140px);
  max-height: 92vh;
  padding: 0;
  border: 2px solid var(--rule-heavy);
  background: var(--bg-paper);
  color: var(--ink-primary);
  margin: auto;
}

dialog.lightbox-dialog::backdrop {
  background: rgba(24, 23, 21, 0.82);
}

.lightbox-panel {
  display: flex;
  flex-direction: column;
  max-height: 90vh;
}

.lightbox-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 12px 16px;
  background: var(--bg-surface);
  border-bottom: 1px solid var(--rule-medium);
}

.lightbox-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.lightbox-stage {
  padding: 14px;
  background: var(--bg-canvas-frame);
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: auto;
  min-height: 240px;
}

.lightbox-stage img {
  max-width: 100%;
  max-height: 68vh;
  width: auto;
  height: auto;
  display: block;
  border: 1px solid var(--rule-medium);
  background: var(--bg-paper);
}

.lightbox-footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 12px 16px;
  border-top: 1px solid var(--rule-medium);
  background: var(--bg-paper);
}

/* Footer */
.site-footer {
  border-top: 2px solid var(--rule-heavy);
  background: var(--bg-surface);
  padding: 20px 0 28px 0;
  font-size: 13px;
  color: var(--ink-secondary);
}

.footer-grid {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px 24px;
}

.footer-lemma {
  font-family: var(--font-serif);
  font-style: italic;
  font-size: 14.5px;
  color: var(--ink-primary);
}

.footer-links {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 14px;
}

.footer-links a {
  display: inline-flex;
  align-items: center;
  min-height: 44px;
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 600;
}

/* Responsive Breakpoints */
@media (max-width: 960px) {
  .radar-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .card-grid-3 {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .stats-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 859px) {
  .graphics-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .graphic-frame {
    height: auto;
  }
  .graphic-frame img {
    width: 100%;
    height: auto;
  }
}

@media (max-width: 680px) {
  .masthead-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .masthead-pulse-box {
    align-items: flex-start;
  }
  .radar-grid,
  .card-grid-3,
  .card-grid-2,
  .ambient-list,
  .search-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .stats-strip {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 640px) {
  .pillar-bar-lbl {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after {
    animation-duration: 0.01ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.01ms !important;
    scroll-behavior: auto !important;
  }
}
"""

SITE_JS = """\
(function () {
  "use strict";

  var rootPrefix = document.documentElement.getAttribute("data-root") || ".";
  var announcer = document.getElementById("live-announcer");

  function announce(msg) {
    if (!announcer) return;
    announcer.textContent = "";
    window.setTimeout(function () {
      announcer.textContent = msg;
    }, 20);
  }

  function safeHref(relPath) {
    var s = String(relPath || "").trim();
    if (!s || /[\\u0000-\\u001f\\u007f]/.test(s)) return "#";
    if (s.indexOf(":") !== -1 || s.indexOf("//") !== -1) return "#";
    var clean = s.replace(/^\\/+/, "");
    if (!clean) return "#";
    var parts = clean.split("/");
    for (var i = 0; i < parts.length; i++) {
      if (parts[i] === "..") return "#";
    }
    if (!rootPrefix || rootPrefix === ".") return "./" + clean;
    return rootPrefix.replace(/\\/+$/, "") + "/" + clean;
  }

  function fallbackCopy(text) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (_err) {
      ok = false;
    }
    document.body.removeChild(ta);
    return ok;
  }

  function copyString(text, btn) {
    if (!text) return;
    var original = btn.getAttribute("data-orig-label") || btn.textContent;
    btn.setAttribute("data-orig-label", original);

    function markCopied() {
      btn.textContent = "Copied!";
      announce("Copied to clipboard.");
      window.setTimeout(function () {
        btn.textContent = original;
      }, 1800);
    }

    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(markCopied, function () {
        if (fallbackCopy(text)) markCopied();
      });
    } else if (fallbackCopy(text)) {
      markCopied();
    }
  }

  function initCopyButtons() {
    document.addEventListener("click", function (ev) {
      var btn = ev.target.closest("[data-copy-target], [data-copy-url], [data-copy-text]");
      if (!btn) return;
      var targetSel = btn.getAttribute("data-copy-target");
      var text = "";
      if (targetSel) {
        var el = document.querySelector(targetSel);
        if (el) text = el.textContent || "";
      } else if (btn.hasAttribute("data-copy-url")) {
        text = btn.getAttribute("data-copy-url") || window.location.href;
      } else {
        text = btn.getAttribute("data-copy-text") || "";
      }
      copyString(text.trim(), btn);
    });
  }

  function initLightbox() {
    var dialog = document.getElementById("graphic-lightbox");
    if (!dialog) return;

    var titleEl = document.getElementById("lightbox-title");
    var metaEl = document.getElementById("lightbox-meta");
    var imgEl = document.getElementById("lightbox-img");
    var downloadLink = document.getElementById("lightbox-download");
    var briefingLink = document.getElementById("lightbox-briefing");
    var interactiveLink = document.getElementById("lightbox-interactive");
    var btn16x9 = document.getElementById("lightbox-tab-edition");
    var btn4x5 = document.getElementById("lightbox-tab-linkedin");
    var closeBtn = document.getElementById("lightbox-close");

    var state = {
      date: "",
      edNum: "",
      headline: "",
      imgEdition: "",
      imgLinkedin: "",
      briefingUrl: "",
      interactiveUrl: "",
      variant: "edition"
    };
    var lastFocused = null;

    function renderVariant() {
      var isLi = state.variant === "linkedin";
      var rawSrc = isLi ? state.imgLinkedin : state.imgEdition;
      var src = rawSrc ? safeHref(rawSrc) : "";
      if (imgEl && src && src !== "#") {
        imgEl.src = src;
        imgEl.alt = (isLi ? "LinkedIn 4:5 poster for " : "Daily Broadsheet 16:9 graphic for ") + state.date;
      }
      if (downloadLink && src && src !== "#") {
        downloadLink.href = src;
        downloadLink.textContent = isLi ? "Open 4:5 PNG" : "Open 16:9 PNG";
      }
      if (btn16x9) {
        btn16x9.setAttribute("aria-pressed", isLi ? "false" : "true");
        btn16x9.disabled = !state.imgEdition;
      }
      if (btn4x5) {
        btn4x5.setAttribute("aria-pressed", isLi ? "true" : "false");
        btn4x5.disabled = !state.imgLinkedin;
      }
    }

    function openLightbox(trigger) {
      lastFocused = document.activeElement;
      state.date = trigger.getAttribute("data-edition-date") || "";
      state.edNum = trigger.getAttribute("data-ed-num") || "";
      state.headline = trigger.getAttribute("data-headline") || "AI Trends Daily";
      state.imgEdition = trigger.getAttribute("data-img-edition") || trigger.getAttribute("data-lightbox-src") || "";
      state.imgLinkedin = trigger.getAttribute("data-img-linkedin") || trigger.getAttribute("data-lightbox-pair") || "";
      state.briefingUrl = trigger.getAttribute("data-briefing-url") || "";
      state.interactiveUrl = trigger.getAttribute("data-interactive-url") || "";
      state.variant = trigger.getAttribute("data-variant") === "linkedin" ? "linkedin" : "edition";

      if (titleEl) titleEl.textContent = state.headline;
      if (metaEl) metaEl.textContent = (state.edNum ? "Ed. #" + state.edNum + " · " : "") + state.date;

      if (briefingLink) {
        var bHref = state.briefingUrl ? safeHref(state.briefingUrl) : "#";
        if (state.briefingUrl && bHref !== "#") {
          briefingLink.href = bHref;
          briefingLink.hidden = false;
        } else {
          briefingLink.hidden = true;
        }
      }
      if (interactiveLink) {
        var iHref = state.interactiveUrl ? safeHref(state.interactiveUrl) : "#";
        if (state.interactiveUrl && iHref !== "#") {
          interactiveLink.href = iHref;
          interactiveLink.hidden = false;
        } else {
          interactiveLink.hidden = true;
        }
      }

      renderVariant();
      if (typeof dialog.showModal === "function") {
        dialog.showModal();
      } else {
        dialog.setAttribute("open", "");
      }
    }

    function closeLightbox() {
      if (typeof dialog.close === "function") {
        if (dialog.open) dialog.close();
      } else {
        dialog.removeAttribute("open");
      }
    }

    document.addEventListener("click", function (ev) {
      var trigger = ev.target.closest("[data-lightbox]");
      if (!trigger) return;
      ev.preventDefault();
      openLightbox(trigger);
    });

    if (btn16x9) {
      btn16x9.addEventListener("click", function () {
        state.variant = "edition";
        renderVariant();
      });
    }
    if (btn4x5) {
      btn4x5.addEventListener("click", function () {
        state.variant = "linkedin";
        renderVariant();
      });
    }
    if (closeBtn) {
      closeBtn.addEventListener("click", closeLightbox);
    }

    dialog.addEventListener("click", function (ev) {
      if (ev.target === dialog) closeLightbox();
    });

    dialog.addEventListener("close", function () {
      if (lastFocused && typeof lastFocused.focus === "function") {
        lastFocused.focus();
      }
      lastFocused = null;
    });
  }

  function initKeyboardPager() {
    var prevEl = document.querySelector('link[rel="prev"], a[data-pager="prev"]');
    var nextEl = document.querySelector('link[rel="next"], a[data-pager="next"]');
    if (!prevEl && !nextEl) return;

    document.addEventListener("keydown", function (ev) {
      if (ev.metaKey || ev.ctrlKey || ev.altKey || ev.shiftKey) return;
      if (document.querySelector("dialog[open]")) return;
      var active = document.activeElement;
      if (active) {
        var tag = active.tagName;
        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || active.isContentEditable) return;
      }
      if (ev.key === "ArrowLeft" && prevEl && prevEl.href) {
        window.location.href = prevEl.href;
      } else if (ev.key === "ArrowRight" && nextEl && nextEl.href) {
        window.location.href = nextEl.href;
      }
    });
  }

  function initPulseChart() {
    document.querySelectorAll("[data-pulse-chart]").forEach(function (chart) {
      var readout = chart.querySelector("[data-pulse-readout]");
      if (!readout) return;

      function updateReadout(pt) {
        var ed = pt.getAttribute("data-ed") || "";
        var date = pt.getAttribute("data-date") || "";
        var pulse = pt.getAttribute("data-pulse") || "";
        var band = pt.getAttribute("data-band") || "";
        var mood = pt.getAttribute("data-mood") || "";
        var hl = pt.getAttribute("data-headline") || "";

        var strong = document.createElement("strong");
        strong.textContent = "Ed. #" + ed + " · " + date + " · Pulse " + pulse + "/100 (" + band + ")";
        var span = document.createElement("span");
        span.textContent = " · " + mood + " — " + hl;
        readout.replaceChildren(strong, span);
      }

      chart.querySelectorAll("[data-pulse-point]").forEach(function (pt) {
        pt.addEventListener("mouseenter", function () { updateReadout(pt); });
        pt.addEventListener("focus", function () { updateReadout(pt); });
      });
    });
  }

  function initPillarFilter() {
    var filterBar = document.querySelector("[data-day-filter]");
    if (!filterBar) return;

    var cards = Array.prototype.slice.call(document.querySelectorAll("[data-signal-card]"));
    var ambItems = Array.prototype.slice.call(document.querySelectorAll("[data-amb-item]"));
    var statusEl = document.getElementById("day-filter-status");
    var emptyEl = document.getElementById("day-filter-empty");
    var buttons = Array.prototype.slice.call(filterBar.querySelectorAll("[data-pillar-filter]"));

    function applyFilter(cat) {
      buttons.forEach(function (btn) {
        btn.setAttribute("aria-pressed", btn.getAttribute("data-pillar-filter") === cat ? "true" : "false");
      });
      var shown = 0;
      cards.forEach(function (card) {
        var match = cat === "all" || card.getAttribute("data-category") === cat;
        card.hidden = !match;
        if (match) shown += 1;
      });
      ambItems.forEach(function (item) {
        var match = cat === "all" || item.getAttribute("data-category") === cat;
        item.hidden = !match;
      });
      if (emptyEl) emptyEl.hidden = shown > 0;
      if (statusEl) {
        statusEl.textContent = cat === "all"
          ? "Showing all " + cards.length + " ranked signals."
          : "Showing " + shown + " of " + cards.length + " ranked signals in selected pillar.";
      }
    }

    buttons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        applyFilter(btn.getAttribute("data-pillar-filter") || "all");
      });
    });
  }

  function initArchiveApp() {
    var app = document.querySelector("[data-archive-app]");
    if (!app) return;

    var searchInput = document.getElementById("archive-search");
    var sortSelect = document.getElementById("archive-sort");
    var resetBtn = document.getElementById("archive-reset");
    var resultsEl = document.getElementById("archive-results");
    var statusEl = document.getElementById("archive-status");
    var pillarBtns = Array.prototype.slice.call(app.querySelectorAll("[data-archive-pillar]"));
    var bandBtns = Array.prototype.slice.call(app.querySelectorAll("[data-archive-band]"));
    var indexUrl = app.getAttribute("data-index-url") || "search-index.json";

    var state = { q: "", pillar: "all", band: "all", sort: "newest" };
    var params = new URLSearchParams(window.location.search);
    if (params.get("q")) state.q = params.get("q");
    if (params.get("pillar")) state.pillar = params.get("pillar");
    if (params.get("band")) state.band = params.get("band");
    if (params.get("sort")) state.sort = params.get("sort");

    if (searchInput) searchInput.value = state.q;
    if (sortSelect) sortSelect.value = state.sort;

    var editionsData = null;

    function syncUrl() {
      var nextParams = new URLSearchParams();
      if (state.q) nextParams.set("q", state.q);
      if (state.pillar !== "all") nextParams.set("pillar", state.pillar);
      if (state.band !== "all") nextParams.set("band", state.band);
      if (state.sort !== "newest") nextParams.set("sort", state.sort);
      var qs = nextParams.toString();
      var newUrl = window.location.pathname + (qs ? "?" + qs : "");
      try {
        window.history.replaceState(null, "", newUrl);
      } catch (_err) {
        // Ignore history restriction on file://
      }
    }

    function syncControls() {
      pillarBtns.forEach(function (b) {
        b.setAttribute("aria-pressed", b.getAttribute("data-archive-pillar") === state.pillar ? "true" : "false");
      });
      bandBtns.forEach(function (b) {
        b.setAttribute("aria-pressed", b.getAttribute("data-archive-band") === state.band ? "true" : "false");
      });
    }

    function matchesQuery(item, q) {
      if (!q) return true;
      var hay = [
        item.date,
        "ed " + item.edition_number,
        item.headline,
        item.why_it_matters,
        item.tagline,
        item.mood_label,
        item.pulse_band
      ];
      (item.trends || []).forEach(function (t) {
        hay.push(t.headline, t.why_it_matters, t.kicker, t.key_metric);
      });
      (item.radar_titles || []).forEach(function (rt) {
        hay.push(rt);
      });
      return hay.join(" ").toLowerCase().indexOf(q) !== -1;
    }

    function makeCard(item) {
      var card = document.createElement("article");
      card.className = "archive-card";

      var head = document.createElement("div");
      head.className = "archive-card-head";

      var top = document.createElement("div");
      top.className = "kicker-row";
      var edSpan = document.createElement("span");
      edSpan.className = "mono-meta";
      edSpan.textContent = item.date + " · Ed. #" + String(item.edition_number).padStart(3, "0");
      var pulsePill = document.createElement("span");
      pulsePill.className = "pill";
      pulsePill.style.background = item.pulse_band === "SEISMIC" ? "#F5E2E4" : "#F2ECE0";
      pulsePill.style.color = item.pulse_band === "SEISMIC" ? "#9E1F28" : "#181715";
      pulsePill.textContent = "Pulse " + item.pulse_index + " · " + item.pulse_band;
      top.append(edSpan, pulsePill);

      var title = document.createElement("h2");
      title.className = "archive-card-title";
      var titleLink = document.createElement("a");
      titleLink.href = safeHref(item.path);
      titleLink.textContent = item.headline || item.date;
      title.appendChild(titleLink);

      var why = document.createElement("p");
      why.className = "radar-note card-tagline";
      why.textContent = item.why_it_matters || item.tagline || "";

      head.append(top, title, why);

      var thumbBtn = document.createElement("button");
      thumbBtn.type = "button";
      thumbBtn.className = "thumb-trigger";
      thumbBtn.setAttribute("data-lightbox", "");
      thumbBtn.setAttribute("data-variant", "edition");
      thumbBtn.setAttribute("data-edition-date", item.date);
      thumbBtn.setAttribute("data-ed-num", String(item.edition_number).padStart(3, "0"));
      thumbBtn.setAttribute("data-headline", item.headline || item.date);
      thumbBtn.setAttribute("data-img-edition", item.edition_png);
      thumbBtn.setAttribute("data-img-linkedin", item.linkedin_png);
      thumbBtn.setAttribute("data-briefing-url", item.path);
      thumbBtn.setAttribute("data-interactive-url", item.interactive_path);
      var img = document.createElement("img");
      img.src = safeHref(item.thumb_edition);
      img.alt = "Broadsheet preview for " + item.date;
      img.loading = "lazy";
      img.width = 480;
      img.height = 270;
      thumbBtn.appendChild(img);

      var actions = document.createElement("div");
      actions.className = "graphic-card-actions";
      var readLink = document.createElement("a");
      readLink.className = "inline-action-link";
      readLink.href = safeHref(item.path);
      readLink.textContent = "Read Briefing →";
      var interLink = document.createElement("a");
      interLink.className = "inline-action-link";
      interLink.href = safeHref(item.interactive_path);
      interLink.textContent = "Interactive ↗";
      actions.append(readLink, interLink);

      card.append(head, thumbBtn, actions);
      return card;
    }

    function renderList() {
      syncControls();
      syncUrl();
      if (!editionsData) return;

      var q = state.q.trim().toLowerCase();
      var filtered = editionsData.filter(function (item) {
        if (state.pillar !== "all" && (item.pillars || []).indexOf(state.pillar) === -1) return false;
        if (state.band !== "all" && item.pulse_band !== state.band) return false;
        return matchesQuery(item, q);
      });

      filtered.sort(function (a, b) {
        if (state.sort === "oldest") return a.date.localeCompare(b.date);
        if (state.sort === "pulse-desc") return (b.pulse_index - a.pulse_index) || b.date.localeCompare(a.date);
        if (state.sort === "pulse-asc") return (a.pulse_index - b.pulse_index) || b.date.localeCompare(a.date);
        return b.date.localeCompare(a.date);
      });

      if (resultsEl) {
        if (filtered.length === 0) {
          var empty = document.createElement("p");
          empty.className = "page-deck";
          empty.textContent = "No archived editions match the selected filters.";
          resultsEl.replaceChildren(empty);
        } else {
          var frag = document.createDocumentFragment();
          filtered.forEach(function (item) {
            frag.appendChild(makeCard(item));
          });
          resultsEl.replaceChildren(frag);
        }
      }
      if (statusEl) {
        statusEl.textContent = "Showing " + filtered.length + " of " + editionsData.length + " editions";
      }
    }

    if (searchInput) {
      searchInput.addEventListener("input", function () {
        state.q = searchInput.value;
        renderList();
      });
    }
    if (sortSelect) {
      sortSelect.addEventListener("change", function () {
        state.sort = sortSelect.value;
        renderList();
      });
    }
    pillarBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.pillar = btn.getAttribute("data-archive-pillar") || "all";
        renderList();
      });
    });
    bandBtns.forEach(function (btn) {
      btn.addEventListener("click", function () {
        state.band = btn.getAttribute("data-archive-band") || "all";
        renderList();
      });
    });
    if (resetBtn) {
      resetBtn.addEventListener("click", function () {
        state = { q: "", pillar: "all", band: "all", sort: "newest" };
        if (searchInput) searchInput.value = "";
        if (sortSelect) sortSelect.value = "newest";
        renderList();
      });
    }

    fetch(indexUrl)
      .then(function (res) {
        if (!res.ok) throw new Error("HTTP " + res.status);
        return res.json();
      })
      .then(function (payload) {
        editionsData = payload.editions || [];
        renderList();
      })
      .catch(function () {
        // Keep progressive-enhancement baseline list intact on file:// or fetch errors.
        syncControls();
      });
  }

  initCopyButtons();
  initLightbox();
  initKeyboardPager();
  initPulseChart();
  initPillarFilter();
  initArchiveApp();
})();
"""


def _rel(from_dir: Path, target: Path) -> str:
    return Path(os.path.relpath(target, from_dir)).as_posix()


def _safe_inline_json(payload: Any) -> str:
    """Serialize JSON safely for inline <script> blocks by escaping <, >, and &."""
    return (
        json.dumps(payload, ensure_ascii=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )


def _clean_detail_snippet(detail: str | None, note: str | None = "") -> str:
    """Trim ellipsis-clipped descriptions back to a clean sentence or clause boundary."""
    s = str(detail or "").strip()
    if not s:
        return ""
    if not s.endswith(("…", "...")):
        return s
    body = s.rstrip("….").rstrip()
    for sep in (". ", "! ", "? "):
        pos = body.rfind(sep)
        if pos >= 59:
            return body[: pos + 1].strip()
    for sep in (", ", "; ", " — "):
        pos = body.rfind(sep)
        if pos >= 60:
            return body[:pos].strip() + "."
    if " " in body:
        trimmed = body.rsplit(" ", 1)[0].rstrip(",;:-")
        if len(trimmed) >= 40:
            return trimmed + "."
    return str(note or "").strip() or s


def _plural(n: int, singular: str, plural: str | None = None) -> str:
    return f"{n} {singular if n == 1 else (plural or singular + 's')}"


def _fmt_long_date(d: dt.date) -> str:
    return f"{d.strftime('%A')}, {d.day} {d.strftime('%B %Y')}"


def _fmt_short_date(d: dt.date) -> str:
    return f"{d.day} {d.strftime('%b %Y')}"


def _fmt_month_day(d: dt.date) -> str:
    return f"{d.strftime('%b')} {d.day}"


def _load_records() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for day, json_path in list_committed_editions():
        doc = json.loads(json_path.read_text(encoding="utf-8"))
        d = dt.date.fromisoformat(day)
        iso_year, iso_week, _ = d.isocalendar()
        records.append(
            {
                "date": day,
                "date_obj": d,
                "year": d.year,
                "month": d.month,
                "day": d.day,
                "iso_year": iso_year,
                "iso_week": iso_week,
                "src_dir": json_path.parent,
                "doc": doc,
            }
        )
    records.sort(key=lambda r: r["date"])
    return records


def _edition_site_dir(out_dir: Path, item: dict[str, Any]) -> Path:
    return out_dir / "editions" / f"{item['year']:04d}" / f"{item['month']:02d}" / f"{item['day']:02d}"


def _preview_img_path(out_dir: Path, from_dir: Path, item: dict[str, Any], variant: str) -> str:
    ed_dir = _edition_site_dir(out_dir, item)
    thumb = ed_dir / "thumbs" / f"{variant}.jpg"
    full = ed_dir / f"{variant}.png"
    return _rel(from_dir, thumb if thumb.is_file() else full)


def _render_pillar_bar_html(pillars: list[dict[str, Any]]) -> str:
    """Render a responsive HTML/CSS 5-pillar proportion bar matching CAT_COLORS."""
    active = [p for p in pillars if int(p.get("share_pct", 0)) > 0]
    if not active:
        return ""
    segs: list[str] = []
    aria_parts: list[str] = []
    for p in active:
        pct = int(p["share_pct"])
        cnt = int(p.get("trend_count", 0))
        pid = str(p.get("id") or "industry")
        col = CAT_COLORS.get(pid, CAT_COLORS["industry"])["bar"]
        lbl_full = PILLAR_LABELS.get(pid, str(p.get("label", pid)))
        short_lbl = f"{lbl_full.split()[0].upper()} · {pct}%" if pct >= 18 else (f"{pct}%" if pct >= 12 else "")
        aria_parts.append(f"{lbl_full} {pct}% ({cnt})")
        lbl_span = f'<span class="pillar-bar-lbl">{E(short_lbl)}</span>' if short_lbl else ""
        segs.append(
            f'<div class="pillar-bar-seg" style="flex:{pct} 0 0%;background:{col}" '
            f'title="{E(lbl_full)} · {pct}% ({cnt})">{lbl_span}</div>'
        )
    aria = "Pillar distribution: " + ", ".join(aria_parts)
    return f'<div class="pillar-bar" role="img" aria-label="{E(aria)}">{"".join(segs)}</div>'


def _render_pillar_legend(pillars: list[dict[str, Any]]) -> str:
    chips: list[str] = []
    for p in pillars:
        pid = p.get("id", "industry")
        pct = int(p.get("share_pct", 0))
        cnt = int(p.get("trend_count", 0))
        c = CAT_COLORS.get(pid, CAT_COLORS["industry"])
        label = PILLAR_LABELS.get(pid, str(p.get("label", pid)))
        glyph = cat_glyph_svg(pid, size=12, color=c["ink"])
        chips.append(
            f'<span class="pill" style="background:{c["wash"]};color:{c["ink"]}">'
            f"{glyph} {E(label)} · {pct}% ({cnt})</span>"
        )
    return f'<div class="pillar-legend">{"".join(chips)}</div>'


def _render_pulse_trajectory(
    items: list[dict[str, Any]],
    from_dir: Path,
    out_dir: Path,
    title: str,
    subtitle: str,
) -> str:
    """Render an interactive inline SVG Pulse Trajectory sparkline with live readout bar."""
    if not items:
        return ""
    ordered = sorted(items, key=lambda r: r["date"])
    pulses = [int(r["doc"]["masthead"]["pulse_index"]) for r in ordered]
    min_p, max_p = min(pulses), max(pulses)
    avg_p = round(sum(pulses) / len(pulses))

    y_min = 0 if min_p < 40 else (40 if min_p < 55 else 55)
    y_max = 100
    w, h = 760.0, 220.0
    left, right, top, bottom = 46.0, 22.0, 18.0, 34.0
    plot_w = w - left - right
    plot_h = h - top - bottom

    def to_y(val: float) -> float:
        frac = (val - y_min) / max(1.0, float(y_max - y_min))
        return round(top + (1.0 - frac) * plot_h, 1)

    grid_svg: list[str] = []
    thresholds = [(40, "40 STEADY"), (55, "55 ACTIVE"), (70, "70 HEATED"), (85, "85 SEISMIC"), (100, "100")]
    for val, lbl in thresholds:
        if val < y_min:
            continue
        gy = to_y(val)
        stroke = "#9E1F28" if val == 85 else "#DFD6C5"
        dash = ' stroke-dasharray="4 4"' if val < 100 else ""
        grid_svg.append(
            f'<line x1="{left}" y1="{gy}" x2="{w - right}" y2="{gy}" stroke="{stroke}" stroke-width="1"{dash}/>'
        )
        grid_svg.append(
            f'<text x="{left - 6}" y="{gy + 4.5}" text-anchor="end" '
            f'font-family="SF Mono,ui-monospace,Menlo,monospace" font-size="13" fill="#585148">{val}</text>'
        )
    if y_min == 0:
        gy0 = to_y(0)
        grid_svg.append(
            f'<line x1="{left}" y1="{gy0}" x2="{w - right}" y2="{gy0}" stroke="#BFB4A1" stroke-width="1"/>'
        )
        grid_svg.append(
            f'<text x="{left - 6}" y="{gy0 + 4.5}" text-anchor="end" '
            f'font-family="SF Mono,ui-monospace,Menlo,monospace" font-size="13" fill="#585148">0</text>'
        )

    coords: list[tuple[float, float, dict[str, Any]]] = []
    n = len(ordered)
    for idx, item in enumerate(ordered):
        px = round(left + (plot_w / 2.0 if n == 1 else (idx / (n - 1)) * plot_w), 1)
        py = to_y(int(item["doc"]["masthead"]["pulse_index"]))
        coords.append((px, py, item))

    poly_pts = " ".join(f"{px},{py}" for px, py, _ in coords)
    base_y = to_y(y_min)
    area_pts = f"{coords[0][0]},{base_y} {poly_pts} {coords[-1][0]},{base_y}"

    path_svg = ""
    if n >= 2:
        path_svg = (
            f'<polygon points="{area_pts}" fill="#F5E2E4" opacity="0.55"/>'
            f'<polyline points="{poly_pts}" fill="none" stroke="#9E1F28" stroke-width="2.4" '
            f'stroke-linejoin="round" stroke-linecap="round"/>'
        )

    # X-axis ticks (up to 5 evenly spaced dates so 13px labels never collide)
    tick_count = min(4, n - 1) if n > 1 else 0
    tick_indices = [0] if n == 1 else sorted({0, n - 1} | {round(k * (n - 1) / tick_count) for k in range(tick_count + 1)})
    x_ticks_svg: list[str] = []
    for ti in tick_indices:
        tx, _, t_item = coords[ti]
        anchor = "start" if ti == 0 and n > 1 else ("end" if ti == n - 1 and n > 1 else "middle")
        x_ticks_svg.append(
            f'<text x="{tx}" y="{h - 10}" text-anchor="{anchor}" '
            f'font-family="SF Mono,ui-monospace,Menlo,monospace" font-size="13" fill="#585148">'
            f'{E(t_item["date"])}</text>'
        )

    pts_svg: list[str] = []
    for px, py, item in coords:
        doc = item["doc"]
        mh = doc["masthead"]
        hero = sorted(doc["trends"], key=lambda t: int(t["rank"]))[0]
        ed_num = int(doc.get("edition_number", 1))
        href = _rel(from_dir, _edition_site_dir(out_dir, item) / "index.html")
        is_seismic = mh["pulse_band"] == "SEISMIC"
        dot_fill = "#B8292F" if is_seismic else "#181715"
        aria = f"Ed. #{ed_num:03d} {item['date']} Pulse {mh['pulse_index']} {mh['pulse_band']}: {hero['headline']}"
        pts_svg.append(
            f'<a class="pulse-point-link" href="{E(href)}" data-pulse-point '
            f'data-date="{E(item["date"])}" data-ed="{ed_num:03d}" '
            f'data-pulse="{int(mh["pulse_index"])}" data-band="{E(mh["pulse_band"])}" '
            f'data-mood="{E(mh["mood_label"])}" data-headline="{E(hero["headline"])}" '
            f'aria-label="{E(aria)}">'
            f'<title>{E(aria)}</title>'
            f'<circle cx="{px}" cy="{py}" r="18" fill="transparent"/>'
            f'<circle class="pulse-dot" cx="{px}" cy="{py}" r="4.5" fill="{dot_fill}" stroke="#FAF7F2" stroke-width="1.5"/>'
            f"</a>"
        )

    latest = ordered[-1]
    lat_doc = latest["doc"]
    lat_mh = lat_doc["masthead"]
    lat_hero = sorted(lat_doc["trends"], key=lambda t: int(t["rank"]))[0]
    lat_ed = int(lat_doc.get("edition_number", 1))

    return (
        f'<section class="section-block" aria-labelledby="pulse-traj-heading">'
        f'  <div class="section-head">'
        f'    <h2 class="section-title" id="pulse-traj-heading">{E(title)}</h2>'
        f'    <span class="mono-meta">{E(subtitle)} · Min {min_p} · Avg {avg_p} · Peak {max_p}</span>'
        f'  </div>'
        f'  <div class="pulse-chart-card" data-pulse-chart>'
        f'    <div class="pulse-readout-bar" data-pulse-readout>'
        f'      <strong>Ed. #{lat_ed:03d} · {E(latest["date"])} · Pulse {int(lat_mh["pulse_index"])}/100 ({E(lat_mh["pulse_band"])})</strong>'
        f'      <span> · {E(lat_mh["mood_label"])} — {E(lat_hero["headline"])}</span>'
        f'    </div>'
        f'    <div class="chart-scroll">'
        f'      <svg class="pulse-chart-svg" viewBox="0 0 {int(w)} {int(h)}" role="img" aria-label="{E(title)}">'
        f'        {"".join(grid_svg)}{path_svg}{"".join(x_ticks_svg)}{"".join(pts_svg)}'
        f'      </svg>'
        f'    </div>'
        f'  </div>'
        f'</section>'
    )


def _render_lightbox_dialog() -> str:
    return (
        '<dialog id="graphic-lightbox" class="lightbox-dialog" aria-labelledby="lightbox-title">'
        '  <div class="lightbox-panel">'
        '    <div class="lightbox-header">'
        '      <div>'
        '        <div class="mono-meta" id="lightbox-meta">Edition</div>'
        '        <strong id="lightbox-title">Graphic Preview</strong>'
        '      </div>'
        '      <div class="lightbox-controls">'
        '        <button type="button" id="lightbox-tab-edition" class="filter-pill" aria-pressed="true">16:9 Broadsheet</button>'
        '        <button type="button" id="lightbox-tab-linkedin" class="filter-pill" aria-pressed="false">4:5 LinkedIn</button>'
        '        <button type="button" id="lightbox-close" class="btn">Close</button>'
        '      </div>'
        '    </div>'
        '    <div class="lightbox-stage">'
        '      <img id="lightbox-img" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==" alt="Edition graphic preview">'
        '    </div>'
        '    <div class="lightbox-footer">'
        '      <div class="graphic-card-actions">'
        '        <a id="lightbox-download" class="inline-action-link" href="#">Open Full PNG</a>'
        '        <a id="lightbox-briefing" class="inline-action-link" href="#" hidden>Read Briefing →</a>'
        '        <a id="lightbox-interactive" class="inline-action-link" href="#" hidden>Interactive ↗</a>'
        '      </div>'
        '      <span class="mono-meta">Press Esc to close</span>'
        '    </div>'
        '  </div>'
        '</dialog>'
    )


def _render_page_shell(
    *,
    page_dir: Path,
    out_dir: Path,
    base_url: str,
    title: str,
    description: str,
    canonical_url: str,
    og_type: str,
    og_image_url: str,
    og_image_alt: str,
    json_ld: dict[str, Any],
    latest_item: dict[str, Any],
    active_nav: str,
    body_html: str,
    extra_head: str = "",
    inline_only: bool = False,
    inline_css: str = "",
    inline_js: str = "",
    robots_meta: str = "",
) -> str:
    data_root = _rel(page_dir, out_dir)
    lat_rel_dir = f"editions/{latest_item['year']:04d}/{latest_item['month']:02d}/{latest_item['day']:02d}"
    home_href = _rel(page_dir, out_dir / "index.html")
    archive_href = _rel(page_dir, out_dir / "archive" / "index.html")
    year_href = _rel(page_dir, out_dir / "editions" / f"{latest_item['year']:04d}" / "index.html")
    feed_href = _rel(page_dir, out_dir / "feed.xml")
    sitemap_href = _rel(page_dir, out_dir / "sitemap.xml")
    latest_href = _rel(page_dir, _edition_site_dir(out_dir, latest_item) / "index.html")

    lat_doc = latest_item["doc"]
    lat_mh = lat_doc["masthead"]
    lat_ed = int(lat_doc.get("edition_number", 1))
    lemma = str(load_config().get("lemma") or "Engineered by JM Carbo-Arnau, distilled by Neon.").strip()
    gauge_svg = render_mood_gauge_svg(int(lat_mh["pulse_index"]))

    def nav_attr(key: str) -> str:
        return ' aria-current="page"' if active_nav == key else ""

    def shell_link(rel_target: str, rel_href: str, extra_attr: str = "") -> str:
        if inline_only:
            return f'href="{E(base_url + "/" + rel_target)}" data-404-target="{E(rel_target)}"{extra_attr}'
        return f'href="{E(rel_href)}"{extra_attr}'

    if inline_only:
        style_block = f"<style>{inline_css}</style>"
        script_block = f"<script>{inline_js}</script>" if inline_js else ""
    else:
        css_href = _rel(page_dir, out_dir / "assets" / "site.css")
        js_href = _rel(page_dir, out_dir / "assets" / "site.js")
        style_block = f'<link rel="stylesheet" href="{E(css_href)}">'
        script_block = f'<script defer src="{E(js_href)}"></script>'

    lat_year = int(latest_item["year"])
    lat_year_rel = f"editions/{lat_year:04d}/index.html"
    year_nav_item = (
        f'    <a class="nav-link" {shell_link(lat_year_rel, year_href)}>{lat_year} Archive</a>'
        if inline_only
        else ""
    )

    nav_block = (
        f'<nav class="site-nav" aria-label="Primary">'
        f'  <div class="nav-links">'
        f'    <a class="nav-link" {shell_link("index.html", home_href, nav_attr("home"))}>Front Page</a>'
        f'    <a class="nav-link" {shell_link(f"{lat_rel_dir}/index.html", latest_href, nav_attr("latest"))}>Latest Briefing</a>'
        f'    <a class="nav-link" {shell_link("archive/index.html", archive_href, nav_attr("archive"))}>Archive &amp; Search</a>'
        f'{year_nav_item}'
        f'    <a class="nav-link" {shell_link("feed.xml", feed_href)}>RSS Feed</a>'
        f'  </div>'
        f'  <div class="nav-links">'
        f'    <a class="nav-link" href="{E(REPO_GITHUB_URL)}" target="_blank" rel="noopener noreferrer">GitHub ↗</a>'
        f'  </div>'
        f'</nav>'
    )

    robots_tag = f'<meta name="robots" content="{E(robots_meta)}">\n' if robots_meta else ""
    alt_feed = "" if inline_only else f'<link rel="alternate" type="application/rss+xml" title="AI Trends Daily RSS" href="{E(feed_href)}">\n'

    footer_links = (
        f'      <div class="footer-links">'
        f'        <a {shell_link("index.html", home_href)}>Front Page</a>'
        f'        <a {shell_link("archive/index.html", archive_href)}>Archive</a>'
        f'        <a {shell_link("feed.xml", feed_href)}>RSS Feed</a>'
        f'        <a {shell_link("privacy.html", _rel(page_dir, out_dir / "privacy.html"))}>Privacy</a>'
        f'        <a {shell_link("sitemap.xml", sitemap_href)}>Sitemap</a>'
        f'        <a href="{E(REPO_GITHUB_URL)}" target="_blank" rel="noopener noreferrer">GitHub ↗</a>'
        f'      </div>'
    )

    return (
        "<!DOCTYPE html>\n"
        f'<html lang="en" data-root="{E(data_root)}">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"{robots_tag}"
        f"<title>{E(title)}</title>\n"
        f'<meta name="description" content="{E(description)}">\n'
        f'<link rel="icon" type="image/svg+xml" href="{FAVICON_DATA_URI}">\n'
        f'<link rel="canonical" href="{E(canonical_url)}">\n'
        f"{alt_feed}"
        f"{extra_head}"
        f'<meta property="og:type" content="{E(og_type)}">\n'
        '<meta property="og:site_name" content="AI Trends Daily">\n'
        f'<meta property="og:title" content="{E(title)}">\n'
        f'<meta property="og:description" content="{E(description)}">\n'
        f'<meta property="og:url" content="{E(canonical_url)}">\n'
        f'<meta property="og:image" content="{E(og_image_url)}">\n'
        f'<meta property="og:image:alt" content="{E(og_image_alt)}">\n'
        '<meta name="twitter:card" content="summary_large_image">\n'
        f'<meta name="twitter:title" content="{E(title)}">\n'
        f'<meta name="twitter:description" content="{E(description)}">\n'
        f'<meta name="twitter:image" content="{E(og_image_url)}">\n'
        f'<script type="application/ld+json">{_safe_inline_json(json_ld)}</script>\n'
        f"{style_block}\n"
        "</head>\n"
        "<body>\n"
        '<a class="skip-link" href="#main-content">Skip to main content</a>\n'
        '<div id="live-announcer" class="sr-only" aria-live="polite" aria-atomic="true"></div>\n'
        '<header class="site-header">\n'
        '  <div class="site-container">\n'
        '    <div class="masthead-frame">\n'
        '      <div class="top-notch" aria-hidden="true"></div>\n'
        '      <div class="masthead-grid">\n'
        '        <div class="masthead-brand-col">\n'
        '          <div class="kicker-row">\n'
        '            <span class="kicker">DAILY AI INTELLIGENCE BRIEFING</span>\n'
        f'            <span class="mono-meta">LATEST: {E(latest_item["date"])} · ED. #{lat_ed:03d}</span>\n'
        '          </div>\n'
        f'          <a class="brand-wordmark" {shell_link("index.html", home_href)}>AI TRENDS DAILY</a>\n'
        f'          <p class="brand-subtitle">{E(lemma)}</p>\n'
        '        </div>\n'
        '        <div class="masthead-pulse-col">\n'
        '          <div class="masthead-pulse-box">\n'
        f'            <span class="pulse-readout-inline">PULSE {int(lat_mh["pulse_index"])}/100 · {E(lat_mh["pulse_band"])}</span>\n'
        f'            {gauge_svg}\n'
        f'            <span class="pulse-mood-inline">{E(lat_mh["mood_label"])}</span>\n'
        '          </div>\n'
        '        </div>\n'
        '      </div>\n'
        '    </div>\n'
        f'    {nav_block}\n'
        '  </div>\n'
        '</header>\n'
        '<main id="main-content" class="site-main" tabindex="-1">\n'
        '  <div class="site-container">\n'
        f'    {body_html}\n'
        '  </div>\n'
        '</main>\n'
        '<footer class="site-footer">\n'
        '  <div class="site-container">\n'
        '    <div class="footer-grid">\n'
        '      <div>\n'
        f'        <div class="footer-lemma">{E(lemma)}</div>\n'
        '        <div class="mono-meta">Automated 5-pillar AI signal intelligence · Zero external assets</div>\n'
        '      </div>\n'
        f'      {footer_links}\n'
        '    </div>\n'
        '  </div>\n'
        '</footer>\n'
        f"{'' if inline_only else _render_lightbox_dialog()}\n"
        f"{script_block}\n"
        "</body>\n"
        "</html>\n"
    )


def _render_delta_pill(delta: dict[str, Any]) -> str:
    direction = str(delta.get("direction") or "new")
    hd = delta.get("heat_delta")
    days_active = int(delta.get("days_active") or 1)
    if direction == "new":
        text = "NEW"
        bg, fg = "#F5E2E4", "#9E1F28"
    elif direction == "up":
        diff = f"+{hd}" if hd is not None else "UP"
        text = f"▲ {diff} · {days_active}d"
        bg, fg = "#CBE4D9", "#144B37"
    elif direction == "down":
        diff = f"{hd}" if hd is not None else "DOWN"
        text = f"▼ {diff} · {days_active}d"
        bg, fg = "#F0DEC4", "#733D05"
    else:
        text = f"— · {days_active}d"
        bg, fg = "#EAE4DA", "#4E4840"
    return f'<span class="pill" style="background:{bg};color:{fg}">{E(text)}</span>'


def _render_consensus_pips(cross: dict[str, Any]) -> str:
    fc = int(cross.get("family_count") or 1)
    fams = [FAMILY_CODES.get(f, str(f)[:2].upper()) for f in (cross.get("families") or [])]
    pips = "".join(f'<span class="pip{" is-on" if i < fc else ""}" aria-hidden="true"></span>' for i in range(5))
    fam_str = " ".join(fams) if fams else "1"
    return f'<span class="consensus-pips" title="Cross-source consensus across {fc}/5 source families">{pips} {fc}/5 ({E(fam_str)})</span>'


def _render_signal_card(t: dict[str, Any]) -> str:
    rank = int(t["rank"])
    pid = str(t.get("category") or "industry")
    c = CAT_COLORS.get(pid, CAT_COLORS["industry"])
    pillar_label = PILLAR_LABELS.get(pid, pid)
    stage = str(t.get("stage") or "emerging")
    st_label, st_ink, st_bg = STAGE_META.get(stage, STAGE_META["emerging"])
    heat = int(t.get("heat", 50))
    vel = int(t.get("velocity", 50))
    sources = t.get("sources") or []
    src0_url = str((sources[0] or {}).get("url") or "") if sources else ""

    if is_safe_https_url(src0_url):
        hl_html = f'<a href="{E(src0_url)}" target="_blank" rel="noopener noreferrer">{E(t["headline"])} ↗</a>'
    else:
        hl_html = E(t["headline"])

    src_links: list[str] = []
    for s in sources:
        surl = str(s.get("url") or "")
        if not is_safe_https_url(surl):
            continue
        fam_code = FAMILY_CODES.get(str(s.get("family") or ""), "SRC")
        pub = str(s.get("publisher") or s.get("label") or "Source")
        lbl = str(s.get("label") or pub)
        ml = str(s.get("metric_label") or "")
        meta = f" ({ml})" if ml else ""
        src_links.append(
            f'<a class="source-link" href="{E(surl)}" target="_blank" rel="noopener noreferrer">'
            f'<span class="source-fam">{E(fam_code)}</span> '
            f'<span><strong>{E(pub)}</strong>: {E(lbl)}{E(meta)} ↗</span></a>'
        )

    prov = t.get("provenance") or {}
    cids = ", ".join(str(x) for x in (prov.get("cluster_ids") or [])) or "—"
    fams = ", ".join(str(x) for x in ((t.get("cross_source") or {}).get("families") or [])) or "—"
    plain_hl = str(t.get("plain_headline") or "")
    plain_sum = str(t.get("plain_summary") or "")

    clean_detail = _clean_detail_snippet(t.get("detail"), t.get("why_it_matters"))

    return (
        f'<article class="signal-card{" is-hero" if rank == 1 else ""}" '
        f'style="--signal-accent:{c["bar"]}" data-signal-card data-category="{E(pid)}">\n'
        f'  <div class="signal-top">\n'
        f'    <div class="signal-badges">\n'
        f'      <span class="rank-badge{" is-rank-1" if rank == 1 else ""}">#{rank}</span>\n'
        f'      <span class="pill" style="background:{c["wash"]};color:{c["ink"]}">'
        f'{cat_glyph_svg(pid, size=12, color=c["ink"])} {E(pillar_label)}</span>\n'
        f'      <span class="pill" style="background:{st_bg};color:{st_ink}">'
        f'{stage_glyph_svg(stage, st_ink)} {E(st_label)}</span>\n'
        f'      {_render_delta_pill(t.get("delta") or {})}\n'
        f'      {_render_consensus_pips(t.get("cross_source") or {})}\n'
        f'    </div>\n'
        f'    <div class="signal-metrics">\n'
        f'      <span class="heat-readout">{render_heat_bar_svg(heat, c["bar"], width=86, height=10)} Heat {heat}</span>\n'
        f'      <span>Vel {vel}</span>\n'
        f'      <span>{E(str(t.get("key_metric") or ""))}</span>\n'
        f'    </div>\n'
        f'  </div>\n'
        f'  <h3 class="signal-headline">{hl_html}</h3>\n'
        f'  <p class="signal-why">{E(str(t.get("why_it_matters") or ""))}</p>\n'
        f'  <p class="signal-detail">{E(clean_detail)}</p>\n'
        f'  <div class="signal-sources">{"".join(src_links)}</div>\n'
        f'  <details class="editorial-details">\n'
        f'    <summary>Signal Provenance &amp; Cluster Metadata</summary>\n'
        f'    <div class="details-body mono-meta">\n'
        f'      <div>ID: <strong>{E(str(t.get("id") or ""))}</strong> · Origin: <strong>{E(str(prov.get("origin") or "feeds"))}</strong> · Raw Heat: <strong>{int(t.get("raw_heat", heat))}</strong></div>\n'
        f'      <div>Clusters: {E(cids)} · Families: {E(fams)}</div>\n'
        f'      {f"<div>Plain Headline: {E(plain_hl)}</div>" if plain_hl else ""}\n'
        f'      {f"<div>Plain Summary: {E(plain_sum)}</div>" if plain_sum else ""}\n'
        f'    </div>\n'
        f'  </details>\n'
        f'</article>'
    )


def _render_radar_card(r: dict[str, Any]) -> str:
    slot = str(r.get("slot") or "")
    pid = str(r.get("category") or "industry")
    c = CAT_COLORS.get(pid, CAT_COLORS["industry"])
    url = str(r.get("url") or "")
    kicker = str(r.get("kicker") or slot.upper())
    metric = str(r.get("metric") or r.get("source_label") or "")
    note = str(r.get("note") or "")
    detail = _clean_detail_snippet(r.get("detail"), note)

    if slot == "figure":
        fig = str(r.get("big_figure") or "")
        head_html = f'<div class="radar-big-figure">{E(fig)}</div>'
        link_lbl = f"Open Source ({r.get('source_label') or 'Primary'}) ↗"
    else:
        ttl = str(r.get("title") or "")
        head_html = f'<h3 class="radar-title">{E(ttl)}</h3>'
        link_lbl = "Open Primary Source ↗"

    footer_html = (
        f'<div class="radar-footer"><a class="inline-action-link" href="{E(url)}" target="_blank" rel="noopener noreferrer">{E(link_lbl)}</a></div>'
        if is_safe_https_url(url)
        else ""
    )

    return (
        f'<article class="radar-card" style="--slot-accent:{c["bar"]}">\n'
        f'  <div class="radar-top">\n'
        f'    <span class="kicker" style="color:{c["ink"]}">{E(kicker)}</span>\n'
        f'    <span class="mono-meta">{E(metric)}</span>\n'
        f'  </div>\n'
        f'  {head_html}\n'
        f'  <p class="radar-note">{E(note)}</p>\n'
        f'  <p class="radar-detail">{E(detail)}</p>\n'
        f'  {footer_html}\n'
        f'</article>'
    )


def _render_front_page(
    records: list[dict[str, Any]],
    out_dir: Path,
    base_url: str,
) -> str:
    latest = records[-1]
    earliest = records[0]
    lat_doc = latest["doc"]
    lat_mh = lat_doc["masthead"]
    lat_ed = int(lat_doc.get("edition_number", len(records)))
    lat_trends = sorted(lat_doc["trends"], key=lambda t: int(t["rank"]))
    lat_hero = lat_trends[0]
    lat_d = latest["date_obj"]

    lat_page = _rel(out_dir, _edition_site_dir(out_dir, latest) / "index.html")
    lat_inter = _rel(out_dir, _edition_site_dir(out_dir, latest) / "edition.html")
    lat_ed_png = _rel(out_dir, _edition_site_dir(out_dir, latest) / "edition.png")
    lat_li_png = _rel(out_dir, _edition_site_dir(out_dir, latest) / "linkedin.png")
    lat_ed_thumb = _preview_img_path(out_dir, out_dir, latest, "edition")
    lat_li_thumb = _preview_img_path(out_dir, out_dir, latest, "linkedin")
    lat_canonical = f"{base_url}/editions/{latest['year']:04d}/{latest['month']:02d}/{latest['day']:02d}/"
    archive_href = _rel(out_dir, out_dir / "archive" / "index.html")

    # Latest #1..#N summary ledger rows
    ledger_items: list[str] = []
    for t in lat_trends:
        pid = str(t.get("category") or "industry")
        c = CAT_COLORS.get(pid, CAT_COLORS["industry"])
        stage = str(t.get("stage") or "emerging")
        st_lbl, st_ink, st_bg = STAGE_META.get(stage, STAGE_META["emerging"])
        sources = t.get("sources") or []
        src0 = sources[0] if sources else {}
        src_url = str(src0.get("url") or "")
        pub = str(src0.get("publisher") or src0.get("label") or "Source")
        hl_html = (
            f'<a href="{E(src_url)}" target="_blank" rel="noopener noreferrer">{E(t["headline"])} ↗</a>'
            if is_safe_https_url(src_url)
            else E(t["headline"])
        )
        ledger_items.append(
            f'<article class="signal-card{" is-hero" if int(t["rank"]) == 1 else ""}" style="--signal-accent:{c["bar"]}">'
            f'  <div class="signal-top">'
            f'    <div class="signal-badges">'
            f'      <span class="rank-badge{" is-rank-1" if int(t["rank"]) == 1 else ""}">#{int(t["rank"])}</span>'
            f'      <span class="pill" style="background:{c["wash"]};color:{c["ink"]}">'
            f'{cat_glyph_svg(pid, size=12, color=c["ink"])} {E(PILLAR_LABELS.get(pid, pid))}</span>'
            f'      <span class="pill" style="background:{st_bg};color:{st_ink}">'
            f'{stage_glyph_svg(stage, st_ink)} {E(st_lbl)}</span>'
            f'    </div>'
            f'    <div class="signal-metrics">'
            f'      <span class="heat-readout">{render_heat_bar_svg(int(t["heat"]), c["bar"], width=80, height=10)} Heat {int(t["heat"])}</span>'
            f'      <span>Vel {int(t["velocity"])}</span>'
            f'      <span>{E(pub)} · {E(str(t.get("key_metric") or ""))}</span>'
            f'    </div>'
            f'  </div>'
            f'  <h3 class="signal-headline">{hl_html}</h3>'
            f'  <p class="signal-why">{E(str(t.get("why_it_matters") or ""))}</p>'
            f'</article>'
        )

    # Pulse trajectory
    pulse_section = _render_pulse_trajectory(
        records,
        from_dir=out_dir,
        out_dir=out_dir,
        title="Pulse Index Trajectory",
        subtitle=f"{_plural(len(records), 'edition')} ({earliest['date']} → {latest['date']})",
    )

    # Year & Month Archive Cards
    by_year: dict[int, list[dict[str, Any]]] = defaultdict(list)
    by_ym: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        by_year[r["year"]].append(r)
        by_ym[(r["year"], r["month"])].append(r)

    year_cards: list[str] = []
    sorted_years = sorted(by_year.keys(), reverse=True)
    for y in sorted_years:
        y_items = by_year[y]
        avg_p = round(sum(int(r["doc"]["masthead"]["pulse_index"]) for r in y_items) / len(y_items))
        y_href = _rel(out_dir, out_dir / "editions" / f"{y:04d}" / "index.html")
        if len(sorted_years) == 1:
            year_cards.append(
                f'<article class="year-banner">'
                f'  <div class="archive-card-head">'
                f'    <div class="kicker">YEAR ARCHIVE</div>'
                f'    <h3 class="archive-card-title"><a href="{E(y_href)}">{y} Overview</a></h3>'
                f'    <p class="radar-note card-tagline">{_plural(len(y_items), "edition")} · {E(y_items[0]["date"])} → {E(y_items[-1]["date"])} · Avg Pulse {avg_p}/100</p>'
                f'  </div>'
                f'  <div class="graphic-card-actions">'
                f'    <a class="btn btn-primary" href="{E(y_href)}">Open {y} Archive →</a>'
                f'  </div>'
                f'</article>'
            )
        else:
            year_cards.append(
                f'<article class="archive-card">'
                f'  <div class="archive-card-head">'
                f'    <div class="kicker">YEAR ARCHIVE</div>'
                f'    <h3 class="archive-card-title"><a href="{E(y_href)}">{y} Overview</a></h3>'
                f'    <p class="radar-note card-tagline">{_plural(len(y_items), "edition")} · {E(y_items[0]["date"])} → {E(y_items[-1]["date"])} · Avg Pulse {avg_p}/100</p>'
                f'  </div>'
                f'  <div class="graphic-card-actions">'
                f'    <a class="inline-action-link" href="{E(y_href)}">Open {y} Archive →</a>'
                f'  </div>'
                f'</article>'
            )
    years_container_html = (
        year_cards[0]
        if len(sorted_years) == 1
        else f'<div class="archive-auto-grid">{"".join(year_cards)}</div>'
    )

    month_cards: list[str] = []
    for y, m in sorted(by_ym.keys(), reverse=True):
        m_items = by_ym[(y, m)]
        m_name = calendar.month_name[m]
        avg_p = round(sum(int(r["doc"]["masthead"]["pulse_index"]) for r in m_items) / len(m_items))
        peak_item = max(m_items, key=lambda r: (int(r["doc"]["masthead"]["pulse_index"]), r["date"]))
        m_href = _rel(out_dir, out_dir / "editions" / f"{y:04d}" / f"{m:02d}" / "index.html")
        m_thumb = _preview_img_path(out_dir, out_dir, m_items[-1], "edition")
        month_cards.append(
            f'<article class="archive-card">'
            f'  <div class="archive-card-head">'
            f'    <div class="kicker-row"><span class="kicker">{E(m_name)} {y}</span><span class="mono-meta">{_plural(len(m_items), "edition")}</span></div>'
            f'    <h3 class="archive-card-title"><a href="{E(m_href)}">{E(m_name)} {y} Visual Gallery</a></h3>'
            f'    <p class="radar-note card-tagline">{E(m_items[0]["date"])} → {E(m_items[-1]["date"])} · Avg Pulse {avg_p}/100 · Peak {int(peak_item["doc"]["masthead"]["pulse_index"])}</p>'
            f'  </div>'
            f'  <a href="{E(m_href)}" class="thumb-trigger"><img src="{E(m_thumb)}" alt="{E(m_name)} {y} latest broadsheet thumbnail" loading="lazy" width="480" height="270"></a>'
            f'  <div class="graphic-card-actions">'
            f'    <a class="inline-action-link" href="{E(m_href)}">Open {E(m_name)} Gallery →</a>'
            f'  </div>'
            f'</article>'
        )

    body_html = (
        '<section class="hero-panel" aria-labelledby="front-hero-heading">\n'
        '  <div class="kicker-row">\n'
        f'    <span class="kicker">LATEST EDITION · {E(_fmt_long_date(lat_d)).upper()} · ED. #{lat_ed:03d}</span>\n'
        f'    <span class="mono-meta">Pulse {int(lat_mh["pulse_index"])}/100 ({E(lat_mh["pulse_band"])}) · {E(lat_mh["mood_label"])}</span>\n'
        '  </div>\n'
        f'  <h1 class="page-title" id="front-hero-heading">{E(lat_hero["headline"])}</h1>\n'
        f'  <p class="page-deck">{E(str(lat_hero.get("why_it_matters") or ""))} — {E(str(lat_mh.get("tagline") or ""))}</p>\n'
        '  <div class="btn-row">\n'
        f'    <a class="btn btn-primary" href="{E(lat_page)}">Read Today\'s Briefing →</a>\n'
        f'    <a class="btn" href="{E(lat_inter)}">Open Interactive Broadsheet ↗</a>\n'
        f'    <button type="button" class="btn btn-accent" data-copy-url="{E(lat_canonical)}">Copy Briefing Link</button>\n'
        '  </div>\n'
        '  <div class="pulse-bar-wrap">\n'
        f'    {_render_pillar_bar_html(lat_doc["pillars"])}\n'
        f'    {_render_pillar_legend(lat_doc["pillars"])}\n'
        '  </div>\n'
        '  <div class="graphics-grid">\n'
        '    <div class="graphic-card">\n'
        '      <div class="graphic-card-head">\n'
        '        <span class="kicker">DAILY BROADSHEET · 16:9</span>\n'
        '        <span class="mono-meta">3840×2160 PNG</span>\n'
        '      </div>\n'
        f'      <button type="button" class="thumb-trigger graphic-frame" data-lightbox data-variant="edition" '
        f'data-edition-date="{E(latest["date"])}" data-ed-num="{lat_ed:03d}" '
        f'data-headline="{E(lat_hero["headline"])}" '
        f'data-img-edition="{E(lat_ed_png)}" data-img-linkedin="{E(lat_li_png)}" '
        f'data-briefing-url="{E(lat_page)}" data-interactive-url="{E(lat_inter)}">\n'
        f'        <img src="{E(lat_ed_thumb)}" alt="Latest 16:9 broadsheet for {E(latest["date"])}" width="480" height="270">\n'
        '      </button>\n'
        '      <div class="graphic-card-actions">\n'
        f'        <a class="inline-action-link" href="{E(lat_ed_png)}">Full 16:9 PNG</a>\n'
        f'        <a class="inline-action-link" href="{E(lat_inter)}">Interactive Broadsheet ↗</a>\n'
        '      </div>\n'
        '    </div>\n'
        '    <div class="graphic-card">\n'
        '      <div class="graphic-card-head">\n'
        '        <span class="kicker">LINKEDIN POSTER · 4:5</span>\n'
        '        <span class="mono-meta">2160×2700 #03 SWISS MONOLITH</span>\n'
        '      </div>\n'
        f'      <button type="button" class="thumb-trigger graphic-frame" data-lightbox data-variant="linkedin" '
        f'data-edition-date="{E(latest["date"])}" data-ed-num="{lat_ed:03d}" '
        f'data-headline="{E(lat_hero["headline"])}" '
        f'data-img-edition="{E(lat_ed_png)}" data-img-linkedin="{E(lat_li_png)}" '
        f'data-briefing-url="{E(lat_page)}" data-interactive-url="{E(lat_inter)}">\n'
        f'        <img src="{E(lat_li_thumb)}" alt="Latest 4:5 LinkedIn poster for {E(latest["date"])}" width="320" height="400">\n'
        '      </button>\n'
        '      <div class="graphic-card-actions">\n'
        f'        <a class="inline-action-link" href="{E(lat_li_png)}">Full 4:5 PNG</a>\n'
        f'        <a class="inline-action-link" href="{E(lat_page)}">Day Briefing &amp; Caption →</a>\n'
        '      </div>\n'
        '    </div>\n'
        '  </div>\n'
        '</section>\n'
        '<section class="section-block" aria-labelledby="latest-ledger-heading">\n'
        '  <div class="section-head">\n'
        f'    <h2 class="section-title" id="latest-ledger-heading">Latest Signals (#1–#{len(lat_trends)}) — {E(latest["date"])}</h2>\n'
        f'    <a class="inline-action-link" href="{E(lat_page)}">Full Provenance &amp; Builder Radar →</a>\n'
        '  </div>\n'
        f'  <div class="signals-list">{"".join(ledger_items)}</div>\n'
        '</section>\n'
        f'{pulse_section}\n'
        '<section class="section-block" aria-labelledby="archive-browse-heading">\n'
        '  <div class="section-head">\n'
        '    <h2 class="section-title" id="archive-browse-heading">Archive by Year &amp; Month</h2>\n'
        f'    <a class="inline-action-link" href="{E(archive_href)}">Search &amp; Filter All {_plural(len(records), "Edition")} →</a>\n'
        '  </div>\n'
        f'  {years_container_html}\n'
        f'  <div class="archive-auto-grid" style="margin-top:16px">{"".join(month_cards)}</div>\n'
        '</section>\n'
    )

    og_img = f"{base_url}/editions/{latest['year']:04d}/{latest['month']:02d}/{latest['day']:02d}/edition.png"
    json_ld = {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": "AI Trends Daily",
        "url": f"{base_url}/",
        "description": "Automated daily visual intelligence briefings for the AI ecosystem.",
        "dateModified": lat_doc.get("generated_at") or f"{latest['date']}T08:00:00Z",
    }

    return _render_page_shell(
        page_dir=out_dir,
        out_dir=out_dir,
        base_url=base_url,
        title=f"AI Trends Daily — {lat_hero['headline']} ({latest['date']})",
        description=f"Ed. #{lat_ed:03d} ({latest['date']}): {lat_mh['tagline']} Pulse {lat_mh['pulse_index']}/100 ({lat_mh['pulse_band']}).",
        canonical_url=f"{base_url}/",
        og_type="website",
        og_image_url=og_img,
        og_image_alt=f"AI Trends Daily broadsheet for {latest['date']}",
        json_ld=json_ld,
        latest_item=latest,
        active_nav="home",
        body_html=body_html,
    )


def _render_day_page(
    item: dict[str, Any],
    prev_item: dict[str, Any] | None,
    next_item: dict[str, Any] | None,
    latest_item: dict[str, Any],
    out_dir: Path,
    base_url: str,
) -> str:
    doc = item["doc"]
    mh = doc["masthead"]
    sh = doc["source_health"]
    d = item["date_obj"]
    cur_dir = _edition_site_dir(out_dir, item)
    ed_num = int(doc.get("edition_number", 1))
    win_h = int(doc.get("window_hours", 48))
    month_name = calendar.month_name[d.month]
    trends = sorted(doc["trends"], key=lambda t: int(t["rank"]))
    hero = trends[0]
    radar = doc.get("radar") or []
    ambient = doc.get("ambient_signals") or []
    lemma = str(load_config().get("lemma") or "Engineered by JM Carbo-Arnau, distilled by Neon.").strip()

    home_href = _rel(cur_dir, out_dir / "index.html")
    year_href = _rel(cur_dir, out_dir / "editions" / f"{d.year:04d}" / "index.html")
    month_href = _rel(cur_dir, out_dir / "editions" / f"{d.year:04d}" / f"{d.month:02d}" / "index.html")
    archive_href = _rel(cur_dir, out_dir / "archive" / "index.html")

    prev_href = _rel(cur_dir, _edition_site_dir(out_dir, prev_item) / "index.html") if prev_item else ""
    next_href = _rel(cur_dir, _edition_site_dir(out_dir, next_item) / "index.html") if next_item else ""

    extra_head = ""
    if prev_href:
        extra_head += f'<link rel="prev" href="{E(prev_href)}">\n'
    if next_href:
        extra_head += f'<link rel="next" href="{E(next_href)}">\n'

    def pager_html() -> str:
        prev_el = (
            f'<a class="pager-link" href="{E(prev_href)}" data-pager="prev">← Prev Day ({E(prev_item["date"])})</a>'
            if prev_item
            else '<span class="pager-muted">← First Edition</span>'
        )
        next_el = (
            f'<a class="pager-link" href="{E(next_href)}" data-pager="next">Next Day ({E(next_item["date"])}) →</a>'
            if next_item
            else '<span class="pager-muted">Latest Edition →</span>'
        )
        return (
            '<nav class="pager-bar" aria-label="Day navigation">'
            f"  {prev_el}"
            '  <div class="pager-center">'
            f'    <a class="pager-link" href="{E(month_href)}">{E(month_name)} {d.year}</a>'
            f'    <a class="pager-link" href="{E(archive_href)}">Archive</a>'
            '  </div>'
            f"  {next_el}"
            '</nav>'
        )

    ed_thumb = _preview_img_path(out_dir, cur_dir, item, "edition")
    li_thumb = _preview_img_path(out_dir, cur_dir, item, "linkedin")
    site_ed_prefix = f"editions/{d.year:04d}/{d.month:02d}/{d.day:02d}"
    canonical = f"{base_url}/{site_ed_prefix}/"
    gh_tree = f"{REPO_GITHUB_URL}/tree/main/{site_ed_prefix}"

    # Caption splitting
    cap_path = cur_dir / "linkedin-caption.txt"
    cap_raw = cap_path.read_text(encoding="utf-8").strip() if cap_path.is_file() else ""
    marker = "--- FIRST COMMENT (PRIMARY SOURCES) ---"
    post_body, first_comment = cap_raw, ""
    if marker in cap_raw:
        parts = cap_raw.split(marker, 1)
        post_body = parts[0].strip()
        first_comment = parts[1].strip()

    caption_html = ""
    if cap_raw:
        first_comment_block = (
            '      <div style="margin-top:14px">'
            '        <div class="section-head"><strong class="kicker">First Comment — Primary Sources</strong>'
            '        <button type="button" class="btn" data-copy-target="#linkedin-first-comment">Copy First Comment</button></div>'
            f'        <pre class="caption-pre" id="linkedin-first-comment">{E(first_comment)}</pre>'
            '      </div>'
            if first_comment
            else ""
        )
        caption_html = (
            '<section class="section-block" aria-labelledby="caption-heading">\n'
            '  <h2 class="section-title" id="caption-heading">LinkedIn Copy &amp; Primary Links</h2>\n'
            '  <details class="editorial-details">\n'
            '    <summary>Show LinkedIn Post Caption &amp; First Comment</summary>\n'
            '    <div class="details-body">\n'
            '      <div class="section-head">\n'
            '        <strong class="kicker">Post Body</strong>\n'
            '        <div class="graphic-card-actions">\n'
            '          <button type="button" class="btn" data-copy-target="#linkedin-post-body">Copy Post Body</button>\n'
            '          <a class="inline-action-link" href="linkedin-caption.txt">Download .txt</a>\n'
            '        </div>\n'
            '      </div>\n'
            f'      <pre class="caption-pre" id="linkedin-post-body">{E(post_body)}</pre>\n'
            f'      {first_comment_block}\n'
            '    </div>\n'
            '  </details>\n'
            '</section>\n'
        )

    # Pillar filter pills
    counts_by_cat: dict[str, int] = defaultdict(int)
    for t in trends:
        counts_by_cat[str(t.get("category") or "industry")] += 1

    filter_pills = [
        f'<button type="button" class="filter-pill" data-pillar-filter="all" aria-pressed="true">All ({len(trends)})</button>'
    ]
    for pid in PILLAR_ORDER:
        cnt = counts_by_cat.get(pid, 0)
        c = CAT_COLORS[pid]
        glyph = cat_glyph_svg(pid, size=12, color=c["ink"])
        filter_pills.append(
            f'<button type="button" class="filter-pill" data-pillar-filter="{E(pid)}" aria-pressed="false">'
            f'{glyph} {E(PILLAR_LABELS[pid])} ({cnt})</button>'
        )

    signal_cards_html = "".join(_render_signal_card(t) for t in trends)
    radar_cards_html = "".join(_render_radar_card(r) for r in radar)

    # Ambient signals
    ambient_html = ""
    if ambient:
        amb_items: list[str] = []
        for a in ambient:
            apid = str(a.get("category") or "industry")
            ac = CAT_COLORS.get(apid, CAT_COLORS["industry"])
            aurl = str(a.get("url") or "")
            hl = (
                f'<a href="{E(aurl)}" target="_blank" rel="noopener noreferrer">{E(str(a.get("headline") or ""))} ↗</a>'
                if is_safe_https_url(aurl)
                else E(str(a.get("headline") or ""))
            )
            amb_items.append(
                f'<li class="ambient-item" data-amb-item data-category="{E(apid)}">'
                f'  <div class="kicker-row">'
                f'    <span class="pill" style="background:{ac["wash"]};color:{ac["ink"]}">{E(PILLAR_LABELS.get(apid, apid))}</span>'
                f'    <span class="mono-meta">Heat {int(a.get("heat", 0))} · Vel {int(a.get("velocity", 0))} · {E(str(a.get("metric_label") or ""))}</span>'
                f'  </div>'
                f'  <div>{hl}</div>'
                f'</li>'
            )
        ambient_html = (
            '<section class="section-block" aria-labelledby="ambient-heading">\n'
            '  <h2 class="section-title" id="ambient-heading">Also Tracked Today</h2>\n'
            '  <details class="editorial-details">\n'
            f'    <summary>Ambient Background Signals ({len(ambient)} tracked below primary cutoff)</summary>\n'
            '    <div class="details-body">\n'
            f'      <ul class="ambient-list">{"".join(amb_items)}</ul>\n'
            '    </div>\n'
            '  </details>\n'
            '</section>\n'
        )

    total_feeds = int(sh.get("ok", 0)) + int(sh.get("degraded", 0)) + int(sh.get("unavailable", 0))
    mode_label = "historical archive sources" if sh.get("mode") == "historical_backfill" else "live public feeds"
    unavail = ", ".join(str(x) for x in (sh.get("unavailable_names") or []))
    unavail_note = f" · Unavailable: {unavail}" if unavail else ""

    body_html = (
        f'<nav class="breadcrumb" aria-label="Breadcrumb">\n'
        f'  <a href="{E(home_href)}">Home</a> / '
        f'  <a href="{E(year_href)}">{d.year}</a> / '
        f'  <a href="{E(month_href)}">{E(month_name)} {d.year}</a> / '
        f'  <span aria-current="page">{E(item["date"])}</span>\n'
        f'</nav>\n'
        f'{pager_html()}\n'
        '<section class="hero-panel" aria-labelledby="day-hero-heading">\n'
        '  <div class="kicker-row">\n'
        f'    <span class="kicker">ED. #{ed_num:03d} · {E(_fmt_long_date(d)).upper()} · {win_h}H WINDOW</span>\n'
        f'    <span class="mono-meta">{E(str(mh.get("pulse_delta_label") or ""))}</span>\n'
        '  </div>\n'
        f'  <h1 class="page-title" id="day-hero-heading">{E(hero["headline"])}</h1>\n'
        f'  <p class="page-deck">{E(str(mh.get("tagline") or ""))}</p>\n'
        '  <div class="kicker-row" style="margin-top:12px">\n'
        f'    {render_mood_gauge_svg(int(mh["pulse_index"]))}\n'
        f'    <span class="pill" style="background:#F5E2E4;color:#9E1F28">Pulse {int(mh["pulse_index"])}/100 · {E(mh["pulse_band"])}</span>\n'
        f'    <span class="pill" style="background:#F2ECE0;color:#181715">{E(mh["mood_label"])}</span>\n'
        '  </div>\n'
        '  <div class="pulse-bar-wrap">\n'
        f'    {_render_pillar_bar_html(doc["pillars"])}\n'
        f'    {_render_pillar_legend(doc["pillars"])}\n'
        '  </div>\n'
        '  <div class="btn-row">\n'
        '    <a class="btn btn-primary" href="edition.html">Interactive Broadsheet ↗</a>\n'
        f'    <button type="button" class="btn btn-accent" data-copy-url="{E(canonical)}">Copy Briefing Link</button>\n'
        '    <a class="btn" href="edition.png">16:9 PNG</a>\n'
        '    <a class="btn" href="linkedin.png">4:5 PNG</a>\n'
        '    <a class="btn" href="edition.json">JSON</a>\n'
        f'    <a class="btn" href="{E(gh_tree)}" target="_blank" rel="noopener noreferrer">GitHub ↗</a>\n'
        '  </div>\n'
        '  <div class="graphics-grid">\n'
        '    <div class="graphic-card">\n'
        '      <div class="graphic-card-head">\n'
        '        <span class="kicker">DAILY BROADSHEET · 16:9</span>\n'
        '        <span class="mono-meta">3840×2160 PNG</span>\n'
        '      </div>\n'
        f'      <button type="button" class="thumb-trigger graphic-frame" data-lightbox data-variant="edition" '
        f'data-edition-date="{E(item["date"])}" data-ed-num="{ed_num:03d}" '
        f'data-headline="{E(hero["headline"])}" '
        f'data-img-edition="{E(site_ed_prefix + "/edition.png")}" data-img-linkedin="{E(site_ed_prefix + "/linkedin.png")}" '
        f'data-interactive-url="{E(site_ed_prefix + "/edition.html")}">\n'
        f'        <img src="{E(ed_thumb)}" alt="Daily 16:9 broadsheet for {E(item["date"])}" width="480" height="270">\n'
        '      </button>\n'
        '      <div class="graphic-card-actions">\n'
        '        <a class="inline-action-link" href="edition.png">Download 16:9 PNG</a>\n'
        '        <a class="inline-action-link" href="edition.html">Interactive ↗</a>\n'
        '      </div>\n'
        '    </div>\n'
        '    <div class="graphic-card">\n'
        '      <div class="graphic-card-head">\n'
        '        <span class="kicker">LINKEDIN POSTER · 4:5</span>\n'
        '        <span class="mono-meta">2160×2700 #03 SWISS MONOLITH</span>\n'
        '      </div>\n'
        f'      <button type="button" class="thumb-trigger graphic-frame" data-lightbox data-variant="linkedin" '
        f'data-edition-date="{E(item["date"])}" data-ed-num="{ed_num:03d}" '
        f'data-headline="{E(hero["headline"])}" '
        f'data-img-edition="{E(site_ed_prefix + "/edition.png")}" data-img-linkedin="{E(site_ed_prefix + "/linkedin.png")}" '
        f'data-interactive-url="{E(site_ed_prefix + "/edition.html")}">\n'
        f'        <img src="{E(li_thumb)}" alt="LinkedIn 4:5 poster for {E(item["date"])}" width="320" height="400">\n'
        '      </button>\n'
        '      <div class="graphic-card-actions">\n'
        '        <a class="inline-action-link" href="linkedin.png">Download 4:5 PNG</a>\n'
        '        <a class="inline-action-link" href="linkedin-caption.txt">Caption .txt</a>\n'
        '      </div>\n'
        '    </div>\n'
        '  </div>\n'
        '</section>\n'
        f'{caption_html}'
        '<section class="section-block" aria-labelledby="signals-heading">\n'
        '  <div class="section-head">\n'
        f'    <h2 class="section-title" id="signals-heading">Ranked Signals (#1–#{len(trends)})</h2>\n'
        '    <span class="mono-meta" id="day-filter-status" aria-live="polite">Showing all '
        f'{len(trends)} ranked signals.</span>\n'
        '  </div>\n'
        f'  <div class="filter-bar" data-day-filter role="group" aria-label="Filter signals by pillar">{"".join(filter_pills)}</div>\n'
        '  <p id="day-filter-empty" class="page-deck" hidden>No ranked signals in this pillar for today; check Also Tracked Today below or select All.</p>\n'
        f'  <div class="signals-list">{signal_cards_html}</div>\n'
        '</section>\n'
        '<section class="section-block" aria-labelledby="radar-heading">\n'
        '  <div class="section-head">\n'
        '    <h2 class="section-title" id="radar-heading">Builder Radar</h2>\n'
        '    <span class="mono-meta">4 curated builder highlights</span>\n'
        '  </div>\n'
        f'  <div class="radar-grid">{radar_cards_html}</div>\n'
        '</section>\n'
        f'{ambient_html}'
        '<section class="section-block" aria-labelledby="colophon-heading">\n'
        '  <h2 class="section-title" id="colophon-heading">Edition Colophon &amp; Source Health</h2>\n'
        f'  <p class="page-deck">Compiled from {int(sh.get("ok", 0))}/{total_feeds} {E(mode_label)} '
        f'({int(sh.get("total_raw_signals", 0))} signals → {int(sh.get("total_clusters", 0))} clusters){E(unavail_note)}. '
        f'<em>{E(lemma)}</em></p>\n'
        '  <p class="mono-meta">Tip: Use Left / Right arrow keys to step between editions.</p>\n'
        '</section>\n'
        f'{pager_html()}\n'
    )

    og_img = f"{base_url}/editions/{d.year:04d}/{d.month:02d}/{d.day:02d}/edition.png"
    json_ld = {
        "@context": "https://schema.org",
        "@type": "NewsArticle",
        "headline": f"AI Trends Daily — {item['date']}: {hero['headline']}",
        "datePublished": doc.get("generated_at") or f"{item['date']}T08:00:00Z",
        "url": canonical,
        "image": [og_img],
        "description": str(mh.get("tagline") or ""),
        "author": {"@type": "Person", "name": "JM Carbo-Arnau"},
    }

    return _render_page_shell(
        page_dir=cur_dir,
        out_dir=out_dir,
        base_url=base_url,
        title=f"AI Trends Daily — {item['date']} (Ed. #{ed_num:03d})",
        description=f"{hero['headline']} — {mh['tagline']} Pulse {mh['pulse_index']}/100 ({mh['pulse_band']}).",
        canonical_url=canonical,
        og_type="article",
        og_image_url=og_img,
        og_image_alt=f"Daily 16:9 broadsheet for {item['date']}",
        json_ld=json_ld,
        latest_item=latest_item,
        active_nav="latest" if item["date"] == latest_item["date"] else "",
        body_html=body_html,
        extra_head=extra_head,
    )


def _group_month_by_week(month_items: list[dict[str, Any]]) -> list[tuple[int, list[dict[str, Any]]]]:
    by_wk: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for item in month_items:
        by_wk[item["iso_week"]].append(item)
    groups: list[tuple[int, list[dict[str, Any]]]] = []
    for wk, items in by_wk.items():
        items.sort(key=lambda r: r["date"], reverse=True)
        groups.append((wk, items))
    groups.sort(key=lambda pair: pair[1][0]["date"], reverse=True)
    return groups


def _render_month_page(
    year: int,
    month: int,
    month_items: list[dict[str, Any]],
    prev_ym: tuple[int, int] | None,
    next_ym: tuple[int, int] | None,
    iso_week_months: dict[tuple[int, int], list[tuple[int, int]]],
    latest_item: dict[str, Any],
    out_dir: Path,
    base_url: str,
) -> str:
    month_dir = out_dir / "editions" / f"{year:04d}" / f"{month:02d}"
    month_name = calendar.month_name[month]
    ordered = sorted(month_items, key=lambda r: r["date"])
    avg_p = round(sum(int(r["doc"]["masthead"]["pulse_index"]) for r in ordered) / len(ordered))
    peak = max(ordered, key=lambda r: int(r["doc"]["masthead"]["pulse_index"]))
    week_groups = _group_month_by_week(month_items)

    home_href = _rel(month_dir, out_dir / "index.html")
    year_href = _rel(month_dir, out_dir / "editions" / f"{year:04d}" / "index.html")
    archive_href = _rel(month_dir, out_dir / "archive" / "index.html")

    prev_href = (
        _rel(month_dir, out_dir / "editions" / f"{prev_ym[0]:04d}" / f"{prev_ym[1]:02d}" / "index.html")
        if prev_ym
        else ""
    )
    next_href = (
        _rel(month_dir, out_dir / "editions" / f"{next_ym[0]:04d}" / f"{next_ym[1]:02d}" / "index.html")
        if next_ym
        else ""
    )

    extra_head = ""
    if prev_href:
        extra_head += f'<link rel="prev" href="{E(prev_href)}">\n'
    if next_href:
        extra_head += f'<link rel="next" href="{E(next_href)}">\n'

    def pager_html() -> str:
        p_el = (
            f'<a class="pager-link" href="{E(prev_href)}" data-pager="prev">← {E(calendar.month_name[prev_ym[1]])} {prev_ym[0]}</a>'
            if prev_ym
            else '<span class="pager-muted">← Earliest Month</span>'
        )
        n_el = (
            f'<a class="pager-link" href="{E(next_href)}" data-pager="next">{E(calendar.month_name[next_ym[1]])} {next_ym[0]} →</a>'
            if next_ym
            else '<span class="pager-muted">Latest Month →</span>'
        )
        return (
            '<nav class="pager-bar" aria-label="Month navigation">'
            f"  {p_el}"
            '  <div class="pager-center">'
            f'    <a class="pager-link" href="{E(year_href)}">{year} Overview</a>'
            f'    <a class="pager-link" href="{E(archive_href)}">Search Archive</a>'
            '  </div>'
            f"  {n_el}"
            '</nav>'
        )

    week_sections: list[str] = []
    for wk, wk_items in week_groups:
        iso_y = wk_items[0]["iso_year"]
        dates = sorted(r["date_obj"] for r in wk_items)
        span = _fmt_month_day(dates[0]) if dates[0] == dates[-1] else f"{_fmt_month_day(dates[0])} – {_fmt_month_day(dates[-1])}"
        wk_heading = f"Week {wk:02d} ({span}) — {_plural(len(wk_items), 'edition')}"

        peers = [ym for ym in iso_week_months.get((iso_y, wk), []) if ym != (year, month)]
        peer_note = ""
        if peers:
            notes: list[str] = []
            for py, pm in peers:
                pm_name = calendar.month_name[pm]
                pm_href = _rel(month_dir, out_dir / "editions" / f"{py:04d}" / f"{pm:02d}" / "index.html")
                direction = "continues from" if (py, pm) < (year, month) else "continues in"
                notes.append(f'{direction} <a href="{E(pm_href)}">{E(pm_name)} {py}</a>')
            peer_note = f'<p class="mono-meta">ISO Week {wk:02d} {" and ".join(notes)}.</p>'

        cards: list[str] = []
        for r in wk_items:
            dd = f"{r['day']:02d}"
            doc = r["doc"]
            mh = doc["masthead"]
            ed_num = int(doc.get("edition_number", 1))
            hero = sorted(doc["trends"], key=lambda t: int(t["rank"]))[0]
            site_ed_prefix = f"editions/{r['year']:04d}/{r['month']:02d}/{r['day']:02d}"
            day_href = f"{dd}/index.html"
            inter_href = f"{dd}/edition.html"
            ed_thumb = _preview_img_path(out_dir, month_dir, r, "edition")
            li_thumb = _preview_img_path(out_dir, month_dir, r, "linkedin")
            is_seismic = mh["pulse_band"] == "SEISMIC"
            p_bg = "#F5E2E4" if is_seismic else "#F2ECE0"
            p_fg = "#9E1F28" if is_seismic else "#181715"
            cards.append(
                f'<article class="archive-card">\n'
                f'  <div class="archive-card-head">\n'
                f'    <div class="kicker-row">\n'
                f'      <span class="mono-meta"><a class="card-date-link" href="{E(day_href)}"><strong>{E(r["date"])}</strong></a> · Ed. #{ed_num:03d}</span>\n'
                f'      <span class="pill" style="background:{p_bg};color:{p_fg}">Pulse {int(mh["pulse_index"])} · {E(mh["pulse_band"])}</span>\n'
                f'    </div>\n'
                f'    <h3 class="archive-card-title"><a href="{E(day_href)}">{E(hero["headline"])}</a></h3>\n'
                f'    <p class="radar-note card-tagline">{E(str(hero.get("why_it_matters") or ""))}</p>\n'
                f'  </div>\n'
                f'  <div class="gallery-thumbs">\n'
                f'    <button type="button" class="thumb-trigger" data-lightbox data-variant="edition" '
                f'data-edition-date="{E(r["date"])}" data-ed-num="{ed_num:03d}" '
                f'data-headline="{E(hero["headline"])}" '
                f'data-img-edition="{E(site_ed_prefix + "/edition.png")}" data-img-linkedin="{E(site_ed_prefix + "/linkedin.png")}" '
                f'data-briefing-url="{E(site_ed_prefix + "/index.html")}" data-interactive-url="{E(site_ed_prefix + "/edition.html")}">\n'
                f'      <img src="{E(ed_thumb)}" alt="Broadsheet 16:9 for {E(r["date"])}" loading="lazy" width="480" height="270">\n'
                f'    </button>\n'
                f'    <button type="button" class="thumb-trigger" data-lightbox data-variant="linkedin" '
                f'data-edition-date="{E(r["date"])}" data-ed-num="{ed_num:03d}" '
                f'data-headline="{E(hero["headline"])}" '
                f'data-img-edition="{E(site_ed_prefix + "/edition.png")}" data-img-linkedin="{E(site_ed_prefix + "/linkedin.png")}" '
                f'data-briefing-url="{E(site_ed_prefix + "/index.html")}" data-interactive-url="{E(site_ed_prefix + "/edition.html")}">\n'
                f'      <img src="{E(li_thumb)}" alt="LinkedIn 4:5 poster for {E(r["date"])}" loading="lazy" width="320" height="400">\n'
                f'    </button>\n'
                f'  </div>\n'
                f'  <div class="graphic-card-actions">\n'
                f'    <a class="inline-action-link" href="{E(day_href)}">Read Briefing →</a>\n'
                f'    <a class="inline-action-link" href="{E(inter_href)}">Interactive ↗</a>\n'
                f'  </div>\n'
                f'</article>'
            )

        week_sections.append(
            f'<section class="section-block" aria-labelledby="wk-{wk:02d}">\n'
            f'  <h2 class="section-title" id="wk-{wk:02d}">{E(wk_heading)}</h2>\n'
            f'  {peer_note}\n'
            f'  <div class="card-grid-2" style="margin-top:12px">{"".join(cards)}</div>\n'
            f'</section>'
        )

    body_html = (
        f'<nav class="breadcrumb" aria-label="Breadcrumb">\n'
        f'  <a href="{E(home_href)}">Home</a> / <a href="{E(year_href)}">{year}</a> / '
        f'  <span aria-current="page">{E(month_name)} {year}</span>\n'
        f'</nav>\n'
        f'{pager_html()}\n'
        f'<h1 class="page-title">{E(month_name)} {year} Visual Gallery</h1>\n'
        f'<p class="page-deck">{_plural(len(ordered), "daily edition")} archived from {E(ordered[0]["date"])} to {E(ordered[-1]["date"])}. Click any graphic to open the interactive lightbox.</p>\n'
        '<div class="stats-strip">\n'
        f'  <div class="stat-box"><div class="stat-label">Editions</div><div class="stat-value">{len(ordered)}</div></div>\n'
        f'  <div class="stat-box"><div class="stat-label">Date Range</div><div class="stat-value" style="font-size:18px">{E(ordered[0]["date"])} → {E(ordered[-1]["date"])}</div></div>\n'
        f'  <div class="stat-box"><div class="stat-label">Average Pulse</div><div class="stat-value">{avg_p}/100</div></div>\n'
        f'  <div class="stat-box"><div class="stat-label">Peak Pulse</div><div class="stat-value">{int(peak["doc"]["masthead"]["pulse_index"])}/100</div></div>\n'
        '</div>\n'
        f'{"".join(week_sections)}\n'
        f'{pager_html()}\n'
    )

    newest_in_month = ordered[-1]
    og_img = f"{base_url}/editions/{year:04d}/{month:02d}/{newest_in_month['day']:02d}/edition.png"
    canonical = f"{base_url}/editions/{year:04d}/{month:02d}/"
    json_ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": f"AI Trends Daily — {month_name} {year}",
        "url": canonical,
        "description": f"{len(ordered)} daily AI intelligence briefings for {month_name} {year}.",
    }

    return _render_page_shell(
        page_dir=month_dir,
        out_dir=out_dir,
        base_url=base_url,
        title=f"AI Trends Daily — {month_name} {year} Gallery",
        description=f"{month_name} {year} visual archive ({len(ordered)} editions, avg Pulse {avg_p}/100).",
        canonical_url=canonical,
        og_type="website",
        og_image_url=og_img,
        og_image_alt=f"AI Trends Daily broadsheet gallery for {month_name} {year}",
        json_ld=json_ld,
        latest_item=latest_item,
        active_nav="",
        body_html=body_html,
        extra_head=extra_head,
    )


def _render_year_page(
    year: int,
    year_items: list[dict[str, Any]],
    latest_item: dict[str, Any],
    out_dir: Path,
    base_url: str,
) -> str:
    year_dir = out_dir / "editions" / f"{year:04d}"
    ordered = sorted(year_items, key=lambda r: r["date"])
    avg_p = round(sum(int(r["doc"]["masthead"]["pulse_index"]) for r in ordered) / len(ordered))
    peak = max(ordered, key=lambda r: (int(r["doc"]["masthead"]["pulse_index"]), r["date"]))

    home_href = _rel(year_dir, out_dir / "index.html")
    archive_href = _rel(year_dir, out_dir / "archive" / "index.html")

    by_month: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in ordered:
        by_month[r["month"]].append(r)

    month_cards: list[str] = []
    for m in sorted(by_month.keys(), reverse=True):
        m_items = sorted(by_month[m], key=lambda r: r["date"])
        m_name = calendar.month_name[m]
        m_avg = round(sum(int(r["doc"]["masthead"]["pulse_index"]) for r in m_items) / len(m_items))
        m_peak = max(int(r["doc"]["masthead"]["pulse_index"]) for r in m_items)
        m_href = f"{m:02d}/index.html"
        m_thumb = _preview_img_path(out_dir, year_dir, m_items[-1], "edition")
        quick_days = " ".join(
            f'<a class="inline-action-link" href="{m:02d}/{r["day"]:02d}/index.html">{E(r["date"])}</a>'
            for r in reversed(m_items[-3:])
        )
        month_cards.append(
            f'<article class="archive-card">\n'
            f'  <div class="archive-card-head">\n'
            f'    <div class="kicker-row"><span class="kicker">{E(m_name)} {year}</span><span class="mono-meta">{_plural(len(m_items), "edition")}</span></div>\n'
            f'    <h3 class="archive-card-title"><a href="{E(m_href)}">{E(m_name)} {year} Visual Gallery</a></h3>\n'
            f'    <p class="radar-note card-tagline">{E(m_items[0]["date"])} → {E(m_items[-1]["date"])} · Avg Pulse {m_avg}/100 · Peak {m_peak}/100</p>\n'
            f'  </div>\n'
            f'  <a href="{E(m_href)}" class="thumb-trigger"><img src="{E(m_thumb)}" alt="{E(m_name)} {year} gallery thumbnail" loading="lazy" width="480" height="270"></a>\n'
            f'  <div class="graphic-card-actions">'
            f'    <a class="inline-action-link" href="{E(m_href)}">Open {E(m_name)} →</a> {quick_days}'
            f'  </div>\n'
            f'</article>'
        )

    pulse_section = _render_pulse_trajectory(
        ordered,
        from_dir=year_dir,
        out_dir=out_dir,
        title=f"{year} Pulse Trajectory",
        subtitle=f"{_plural(len(ordered), 'edition')} across {_plural(len(by_month), 'month')}",
    )

    body_html = (
        f'<nav class="breadcrumb" aria-label="Breadcrumb">\n'
        f'  <a href="{E(home_href)}">Home</a> / <span aria-current="page">{year}</span>\n'
        f'</nav>\n'
        f'<h1 class="page-title">{year} AI Trends Archive</h1>\n'
        f'<p class="page-deck">{_plural(len(ordered), "daily edition")} spanning {E(ordered[0]["date"])} to {E(ordered[-1]["date"])}.</p>\n'
        '<div class="stats-strip">\n'
        f'  <div class="stat-box"><div class="stat-label">Editions</div><div class="stat-value">{len(ordered)}</div></div>\n'
        f'  <div class="stat-box"><div class="stat-label">Months</div><div class="stat-value">{len(by_month)}</div></div>\n'
        f'  <div class="stat-box"><div class="stat-label">Average Pulse</div><div class="stat-value">{avg_p}/100</div></div>\n'
        f'  <div class="stat-box"><div class="stat-label">Peak Day</div><div class="stat-value" style="font-size:18px">{E(peak["date"])} ({int(peak["doc"]["masthead"]["pulse_index"])})</div></div>\n'
        '</div>\n'
        f'{pulse_section}\n'
        '<section class="section-block" aria-labelledby="year-months-heading">\n'
        '  <div class="section-head">\n'
        f'    <h2 class="section-title" id="year-months-heading">Monthly Visual Galleries ({year})</h2>\n'
        f'    <a class="inline-action-link" href="{E(archive_href)}">Search Full Archive →</a>\n'
        '  </div>\n'
        f'  <div class="archive-auto-grid">{"".join(month_cards)}</div>\n'
        '</section>\n'
    )

    newest_in_year = ordered[-1]
    og_img = f"{base_url}/editions/{year:04d}/{newest_in_year['month']:02d}/{newest_in_year['day']:02d}/edition.png"
    canonical = f"{base_url}/editions/{year:04d}/"
    json_ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": f"AI Trends Daily — {year} Archive",
        "url": canonical,
        "description": f"{len(ordered)} daily AI briefings from {year}.",
    }

    return _render_page_shell(
        page_dir=year_dir,
        out_dir=out_dir,
        base_url=base_url,
        title=f"AI Trends Daily — {year} Archive",
        description=f"{year} AI Trends Daily archive ({len(ordered)} editions across {len(by_month)} months).",
        canonical_url=canonical,
        og_type="website",
        og_image_url=og_img,
        og_image_alt=f"AI Trends Daily {year} archive broadsheet",
        json_ld=json_ld,
        latest_item=latest_item,
        active_nav="",
        body_html=body_html,
    )


def _build_search_index(records: list[dict[str, Any]]) -> dict[str, Any]:
    editions_out: list[dict[str, Any]] = []
    for r in reversed(records):
        doc = r["doc"]
        mh = doc["masthead"]
        trends = sorted(doc["trends"], key=lambda t: int(t["rank"]))
        hero = trends[0]
        prefix = f"editions/{r['year']:04d}/{r['month']:02d}/{r['day']:02d}"
        pillars_present = sorted({str(t.get("category") or "industry") for t in trends})
        radar_titles = [
            str(rad.get("title") or rad.get("big_figure") or "")
            for rad in (doc.get("radar") or [])
        ]
        editions_out.append(
            {
                "date": r["date"],
                "edition_number": int(doc.get("edition_number", 1)),
                "year": r["year"],
                "month": r["month"],
                "day": r["day"],
                "pulse_index": int(mh["pulse_index"]),
                "pulse_band": str(mh["pulse_band"]),
                "mood_label": str(mh["mood_label"]),
                "dominant_pillar": str(mh.get("dominant_pillar") or "industry"),
                "tagline": str(mh.get("tagline") or ""),
                "headline": str(hero.get("headline") or ""),
                "why_it_matters": str(hero.get("why_it_matters") or ""),
                "pillars": pillars_present,
                "path": f"{prefix}/index.html",
                "interactive_path": f"{prefix}/edition.html",
                "edition_png": f"{prefix}/edition.png",
                "linkedin_png": f"{prefix}/linkedin.png",
                "thumb_edition": f"{prefix}/thumbs/edition.jpg",
                "thumb_linkedin": f"{prefix}/thumbs/linkedin.jpg",
                "trends": [
                    {
                        "rank": int(t["rank"]),
                        "category": str(t.get("category") or "industry"),
                        "heat": int(t.get("heat", 0)),
                        "velocity": int(t.get("velocity", 0)),
                        "headline": str(t.get("headline") or ""),
                        "why_it_matters": str(t.get("why_it_matters") or ""),
                        "kicker": str(t.get("kicker") or ""),
                        "key_metric": str(t.get("key_metric") or ""),
                    }
                    for t in trends
                ],
                "radar_titles": radar_titles,
            }
        )
    return {
        "generated_at": str(records[-1]["doc"].get("generated_at") or f"{records[-1]['date']}T08:00:00Z"),
        "count": len(editions_out),
        "editions": editions_out,
    }


def _render_archive_page(
    records: list[dict[str, Any]],
    latest_item: dict[str, Any],
    out_dir: Path,
    base_url: str,
) -> str:
    archive_dir = out_dir / "archive"
    home_href = _rel(archive_dir, out_dir / "index.html")

    pillar_btns = ['<button type="button" class="filter-pill" data-archive-pillar="all" aria-pressed="true">All Pillars</button>']
    for pid in PILLAR_ORDER:
        c = CAT_COLORS[pid]
        pillar_btns.append(
            f'<button type="button" class="filter-pill" data-archive-pillar="{E(pid)}" aria-pressed="false">'
            f'{cat_glyph_svg(pid, size=12, color=c["ink"])} {E(PILLAR_LABELS[pid])}</button>'
        )

    band_btns = ['<button type="button" class="filter-pill" data-archive-band="all" aria-pressed="true">All Bands</button>']
    for band in reversed(PULSE_BANDS):
        band_btns.append(
            f'<button type="button" class="filter-pill" data-archive-band="{E(band)}" aria-pressed="false">{E(band)}</button>'
        )

    # Static progressive-enhancement baseline cards (newest first)
    baseline_cards: list[str] = []
    for r in reversed(records):
        doc = r["doc"]
        mh = doc["masthead"]
        ed_num = int(doc.get("edition_number", 1))
        hero = sorted(doc["trends"], key=lambda t: int(t["rank"]))[0]
        ed_site = _edition_site_dir(out_dir, r)
        site_ed_prefix = f"editions/{r['year']:04d}/{r['month']:02d}/{r['day']:02d}"
        day_href = _rel(archive_dir, ed_site / "index.html")
        inter_href = _rel(archive_dir, ed_site / "edition.html")
        ed_thumb = _preview_img_path(out_dir, archive_dir, r, "edition")
        is_seismic = mh["pulse_band"] == "SEISMIC"
        p_bg = "#F5E2E4" if is_seismic else "#F2ECE0"
        p_fg = "#9E1F28" if is_seismic else "#181715"
        baseline_cards.append(
            f'<article class="archive-card">\n'
            f'  <div class="archive-card-head">\n'
            f'    <div class="kicker-row">\n'
            f'      <span class="mono-meta">{E(r["date"])} · Ed. #{ed_num:03d}</span>\n'
            f'      <span class="pill" style="background:{p_bg};color:{p_fg}">Pulse {int(mh["pulse_index"])} · {E(mh["pulse_band"])}</span>\n'
            f'    </div>\n'
            f'    <h2 class="archive-card-title"><a href="{E(day_href)}">{E(hero["headline"])}</a></h2>\n'
            f'    <p class="radar-note card-tagline">{E(str(hero.get("why_it_matters") or ""))}</p>\n'
            f'  </div>\n'
            f'  <button type="button" class="thumb-trigger" data-lightbox data-variant="edition" '
            f'data-edition-date="{E(r["date"])}" data-ed-num="{ed_num:03d}" '
            f'data-headline="{E(hero["headline"])}" '
            f'data-img-edition="{E(site_ed_prefix + "/edition.png")}" data-img-linkedin="{E(site_ed_prefix + "/linkedin.png")}" '
            f'data-briefing-url="{E(site_ed_prefix + "/index.html")}" data-interactive-url="{E(site_ed_prefix + "/edition.html")}">\n'
            f'    <img src="{E(ed_thumb)}" alt="Broadsheet preview for {E(r["date"])}" loading="lazy" width="480" height="270">\n'
            f'  </button>\n'
            f'  <div class="graphic-card-actions">\n'
            f'    <a class="inline-action-link" href="{E(day_href)}">Read Briefing →</a>\n'
            f'    <a class="inline-action-link" href="{E(inter_href)}">Interactive ↗</a>\n'
            f'  </div>\n'
            f'</article>'
        )

    body_html = (
        f'<nav class="breadcrumb" aria-label="Breadcrumb">\n'
        f'  <a href="{E(home_href)}">Home</a> / <span aria-current="page">Archive &amp; Search</span>\n'
        f'</nav>\n'
        '<h1 class="page-title">Archive &amp; Instant Search</h1>\n'
        f'<p class="page-deck">Explore all {_plural(len(records), "daily edition")} ({E(records[0]["date"])} → {E(records[-1]["date"])}) by keyword, pillar, or Pulse intensity.</p>\n'
        '<section class="search-controls" data-archive-app data-index-url="search-index.json" aria-label="Search and filter editions">\n'
        '  <div class="search-row">\n'
        '    <div class="field-group">\n'
        '      <label class="field-label" for="archive-search">Search headlines, models, repos, or dates</label>\n'
        '      <input class="text-input" type="search" id="archive-search" placeholder="e.g. DeepMind, Qwen, MCP, wireguard, 2026-12...">\n'
        '    </div>\n'
        '    <div class="field-group">\n'
        '      <label class="field-label" for="archive-sort">Sort Order</label>\n'
        '      <select class="select-input" id="archive-sort">\n'
        '        <option value="newest">Newest First</option>\n'
        '        <option value="oldest">Oldest First</option>\n'
        '        <option value="pulse-desc">Highest Pulse</option>\n'
        '        <option value="pulse-asc">Lowest Pulse</option>\n'
        '      </select>\n'
        '    </div>\n'
        '    <button type="button" id="archive-reset" class="btn">Reset</button>\n'
        '  </div>\n'
        '  <div class="filter-bar" role="group" aria-label="Filter by pillar">\n'
        f'    {"".join(pillar_btns)}\n'
        '  </div>\n'
        '  <div class="filter-bar" role="group" aria-label="Filter by pulse band">\n'
        f'    {"".join(band_btns)}\n'
        '  </div>\n'
        f'  <p class="mono-meta" id="archive-status" aria-live="polite">Showing {len(records)} of {len(records)} editions</p>\n'
        '</section>\n'
        '<section aria-label="Edition results">\n'
        f'  <div id="archive-results" class="card-grid-3">{"".join(baseline_cards)}</div>\n'
        '</section>\n'
    )

    og_img = f"{base_url}/editions/{latest_item['year']:04d}/{latest_item['month']:02d}/{latest_item['day']:02d}/edition.png"
    canonical = f"{base_url}/archive/"
    json_ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": "AI Trends Daily — Archive & Search",
        "url": canonical,
        "description": f"Searchable archive of {len(records)} daily AI intelligence briefings.",
    }

    return _render_page_shell(
        page_dir=archive_dir,
        out_dir=out_dir,
        base_url=base_url,
        title="AI Trends Daily — Archive & Search",
        description=f"Searchable archive of {len(records)} AI Trends Daily editions.",
        canonical_url=canonical,
        og_type="website",
        og_image_url=og_img,
        og_image_alt="AI Trends Daily archive preview",
        json_ld=json_ld,
        latest_item=latest_item,
        active_nav="archive",
        body_html=body_html,
    )


def _render_404_page(latest_item: dict[str, Any], out_dir: Path, base_url: str) -> str:
    parsed = urlparse(base_url)
    base_path = parsed.path.rstrip("/")
    lat_rel = f"editions/{latest_item['year']:04d}/{latest_item['month']:02d}/{latest_item['day']:02d}/index.html"

    home_abs = f"{base_url}/index.html"
    archive_abs = f"{base_url}/archive/index.html"
    latest_abs = f"{base_url}/{lat_rel}"

    body_html = (
        '<section class="hero-panel" aria-labelledby="notfound-title">\n'
        '  <div class="kicker">HTTP 404 · PAGE NOT FOUND</div>\n'
        '  <h1 class="page-title" id="notfound-title">This briefing route could not be found.</h1>\n'
        '  <p class="page-deck">The requested edition or archive path may have moved or does not exist. Jump back to the Front Page, Search Archive, or Latest Edition below.</p>\n'
        '  <div class="btn-row">\n'
        f'    <a class="btn btn-primary" data-404-target="index.html" href="{E(home_abs)}">Front Page →</a>\n'
        f'    <a class="btn" data-404-target="archive/index.html" href="{E(archive_abs)}">Archive &amp; Search</a>\n'
        f'    <a class="btn btn-accent" data-404-target="{E(lat_rel)}" href="{E(latest_abs)}">Latest Edition ({E(latest_item["date"])})</a>\n'
        '  </div>\n'
        '</section>\n'
    )

    inline_js = (
        "(function(){"
        f"var sub={_safe_inline_json(base_path)};"
        "var p=window.location.pathname||'';"
        "var prefix='';"
        "if(sub&&p.indexOf(sub+'/')===0){prefix=sub;}"
        "else if(sub&&p===sub){prefix=sub;}"
        "else if(window.location.protocol==='http:'||window.location.protocol==='https:'){prefix='';}"
        "else{return;}"
        "document.querySelectorAll('[data-404-target]').forEach(function(a){"
        "var t=a.getAttribute('data-404-target');"
        "if(t){a.href=window.location.origin+prefix+'/'+t;}"
        "});"
        "})();"
    )

    og_img = f"{base_url}/editions/{latest_item['year']:04d}/{latest_item['month']:02d}/{latest_item['day']:02d}/edition.png"
    json_ld = {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": "Page Not Found — AI Trends Daily",
        "url": f"{base_url}/404.html",
    }

    return _render_page_shell(
        page_dir=out_dir,
        out_dir=out_dir,
        base_url=base_url,
        title="Page Not Found — AI Trends Daily",
        description="Requested page could not be found on AI Trends Daily.",
        canonical_url=f"{base_url}/404.html",
        og_type="website",
        og_image_url=og_img,
        og_image_alt="AI Trends Daily broadsheet preview",
        json_ld=json_ld,
        latest_item=latest_item,
        active_nav="",
        body_html=body_html,
        inline_only=True,
        inline_css=SITE_CSS,
        inline_js=inline_js,
        robots_meta="noindex",
    )


def _rfc822_for_edition(item: dict[str, Any]) -> str:
    doc = item["doc"]
    raw_ts = str(doc.get("generated_at") or "").strip()
    parsed = None
    if raw_ts:
        try:
            iso = raw_ts[:-1] + "+00:00" if raw_ts.endswith("Z") else raw_ts
            parsed = dt.datetime.fromisoformat(iso)
        except ValueError:
            parsed = None
    if parsed is None:
        parsed = dt.datetime.combine(item["date_obj"], dt.time(8, 0), tzinfo=dt.timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return email.utils.format_datetime(parsed.astimezone(dt.timezone.utc))


def _render_feed_xml(records: list[dict[str, Any]], base_url: str) -> str:
    recent = list(reversed(records[-30:]))
    last_build = _rfc822_for_edition(recent[0]) if recent else email.utils.format_datetime(dt.datetime.now(dt.timezone.utc))
    items_xml: list[str] = []
    for r in recent:
        doc = r["doc"]
        mh = doc["masthead"]
        ed_num = int(doc.get("edition_number", 1))
        trends = sorted(doc["trends"], key=lambda t: int(t["rank"]))
        hero = trends[0]
        ed_url = f"{base_url}/editions/{r['year']:04d}/{r['month']:02d}/{r['day']:02d}/"
        title = f"Ed. #{ed_num:03d} ({r['date']}): {hero['headline']} — Pulse {mh['pulse_index']}/100 ({mh['pulse_band']})"
        li_items = "".join(
            f"<li><strong>#{int(t['rank'])}</strong> {html.escape(str(t['headline']))} — {html.escape(str(t['why_it_matters']))}</li>"
            for t in trends
        )
        desc_html = (
            f"<p><strong>Pulse {int(mh['pulse_index'])}/100 ({html.escape(str(mh['pulse_band']))})</strong> · "
            f"{html.escape(str(mh['mood_label']))} — {html.escape(str(mh['tagline']))}</p>"
            f"<ul>{li_items}</ul>"
        )
        items_xml.append(
            "    <item>\n"
            f"      <title>{xml_escape(title)}</title>\n"
            f"      <link>{xml_escape(ed_url)}</link>\n"
            f'      <guid isPermaLink="true">{xml_escape(ed_url)}</guid>\n'
            f"      <pubDate>{xml_escape(_rfc822_for_edition(r))}</pubDate>\n"
            f"      <description>{xml_escape(desc_html)}</description>\n"
            "    </item>"
        )

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">\n'
        "  <channel>\n"
        "    <title>AI Trends Daily</title>\n"
        f"    <link>{xml_escape(base_url + '/')}</link>\n"
        f'    <atom:link href="{xml_escape(base_url + "/feed.xml")}" rel="self" type="application/rss+xml"/>\n'
        "    <description>Automated daily visual intelligence briefings for the AI ecosystem.</description>\n"
        "    <language>en</language>\n"
        f"    <lastBuildDate>{xml_escape(last_build)}</lastBuildDate>\n"
        + "\n".join(items_xml)
        + "\n  </channel>\n</rss>\n"
    )


def _render_sitemap_xml(
    records: list[dict[str, Any]],
    years: list[int],
    year_months: list[tuple[int, int]],
    base_url: str,
) -> str:
    latest_date = records[-1]["date"]
    urls: list[tuple[str, str]] = [
        (f"{base_url}/", latest_date),
        (f"{base_url}/archive/", latest_date),
        (f"{base_url}/privacy.html", latest_date),
    ]
    for y in sorted(years, reverse=True):
        y_last = max(r["date"] for r in records if r["year"] == y)
        urls.append((f"{base_url}/editions/{y:04d}/", y_last))
    for y, m in sorted(year_months, reverse=True):
        m_last = max(r["date"] for r in records if r["year"] == y and r["month"] == m)
        urls.append((f"{base_url}/editions/{y:04d}/{m:02d}/", m_last))
    for r in reversed(records):
        urls.append((f"{base_url}/editions/{r['year']:04d}/{r['month']:02d}/{r['day']:02d}/", r["date"]))

    entries = "\n".join(
        f"  <url>\n    <loc>{xml_escape(u)}</loc>\n    <lastmod>{xml_escape(lastmod)}</lastmod>\n  </url>"
        for u, lastmod in urls
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{entries}\n"
        "</urlset>\n"
    )


INTERACTIVE_PATCH_CSS = """\
html, body { overflow-x: clip; }
.skip-link {
  position: absolute;
  left: -9999px;
  top: 8px;
  z-index: 200;
  background: #181715;
  color: #FFFDF9;
  padding: 10px 16px;
  min-height: 44px;
  display: inline-flex;
  align-items: center;
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 700;
  text-decoration: none;
}
.skip-link:focus, .skip-link:focus-visible { left: 12px; }
a:focus-visible, button:focus-visible, [tabindex="0"]:focus-visible, .drawer-close:focus-visible {
  outline: 2.5px solid #9E1F28;
  outline-offset: 2px;
}
.stage-wrap { padding: 14px; }
@media (max-width: 859px) {
  .stage-wrap {
    min-height: auto;
    justify-content: flex-start;
    padding: 14px 12px 28px;
  }
}
.interactive-bar {
  width: 100%;
  max-width: min(1200px, 100%);
  flex-wrap: wrap;
  gap: 8px 14px;
}
.interactive-nav {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.interactive-nav a {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 44px;
  min-width: 44px;
  padding: 6px 12px;
}
#drawer-close {
  min-height: 44px;
  min-width: 44px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 8px 14px;
}
.poster-fit-frame {
  overflow: hidden;
  margin: 0 auto;
  max-width: 100%;
}
.poster-scale-box {
  width: 1920px !important;
  height: 1080px !important;
  transform-origin: top left !important;
}
"""

INTERACTIVE_FIT_JS = """\
(function () {
  function fitInteractivePoster() {
    if (document.documentElement.classList.contains('export-png')) return;
    var frame = document.querySelector('.poster-fit-frame');
    var box = document.querySelector('.poster-scale-box');
    var bar = document.querySelector('.interactive-bar');
    if (!frame || !box) return;
    var availW = Math.max(280, window.innerWidth - 28);
    var availH = Math.max(220, window.innerHeight - 108);
    var s = Math.min(1, availW / 1920, availH / 1080);
    var scaled = s < 1 ? (Math.floor(s * 10000) / 10000) : 1;
    frame.style.width = Math.min(availW, Math.ceil(1920 * scaled)) + 'px';
    frame.style.height = Math.ceil(1080 * scaled) + 'px';
    box.style.width = '1920px';
    box.style.height = '1080px';
    box.style.transform = scaled < 1 ? ('scale(' + scaled.toFixed(4) + ')') : 'none';
    if (bar) bar.style.width = Math.min(availW, Math.max(Math.round(1920 * scaled), 720)) + 'px';
  }
  window.addEventListener('resize', fitInteractivePoster);
  fitInteractivePoster();

  document.querySelectorAll('.pillar-chip[role="button"], [data-radar-slot]').forEach(function (el) {
    el.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        if (typeof el.click === 'function') {
          el.click();
        } else {
          el.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
        }
      }
    });
  });

  var drawer = document.getElementById('evidence-drawer');
  var drawerClose = document.getElementById('drawer-close');
  if (drawer && drawerClose && typeof MutationObserver === 'function') {
    var wasOpen = drawer.classList.contains('open');
    var lastTrigger = null;
    document.addEventListener('click', function (ev) {
      if (!drawer.classList.contains('open')) {
        var trig = ev.target && ev.target.closest ? ev.target.closest('[data-story-id], [data-radar-slot]') : null;
        if (trig) lastTrigger = trig;
        else if (document.activeElement && document.activeElement !== document.body) lastTrigger = document.activeElement;
      }
    }, true);
    document.addEventListener('keydown', function (ev) {
      if (!drawer.classList.contains('open') && (ev.key === 'Enter' || ev.key === ' ')) {
        lastTrigger = document.activeElement;
      }
    }, true);
    var observer = new MutationObserver(function () {
      var isOpen = drawer.classList.contains('open');
      if (isOpen && !wasOpen) {
        wasOpen = true;
        drawerClose.focus();
      } else if (!isOpen && wasOpen) {
        wasOpen = false;
        if (lastTrigger && typeof lastTrigger.focus === 'function') {
          lastTrigger.focus();
        }
        lastTrigger = null;
      }
    });
    observer.observe(drawer, { attributes: true, attributeFilter: ['class'] });
  }
})();
"""


def _patch_interactive_edition_html(raw_html: str) -> str:
    """Patch copied edition.html for responsive GitHub Pages navigation, accessibility, and overflow-free scaling."""
    out = raw_html
    head_inject = f'<link rel="icon" type="image/svg+xml" href="{FAVICON_DATA_URI}">\n<style>{INTERACTIVE_PATCH_CSS}</style>\n</head>'
    out = out.replace("</head>", head_inject, 1)
    out = out.replace("<body>", '<body>\n<a class="skip-link" href="#poster">Skip to broadsheet</a>', 1)
    out = out.replace('<main class="poster" id="poster">', '<main class="poster" id="poster" tabindex="-1">', 1)
    out = ARCHIVE_LINK_SPAN_RE.sub(
        '<nav class="interactive-nav" aria-label="Interactive Broadsheet Navigation">'
        '<a href="index.html">← Day Briefing</a>'
        '<a href="../../../../index.html">Home</a>'
        '<a href="../../../../archive/index.html">Archive</a>'
        '</nav>',
        out,
        count=1,
    )
    out = out.replace('<div class="poster-scale-box">', '<div class="poster-fit-frame">\n  <div class="poster-scale-box">', 1)
    out = re.sub(r"(</main>\s*</div>)(\s*</div>)", r"\1\n  </div>\2", out, count=1)
    out = out.replace("</body>", f"<script>{INTERACTIVE_FIT_JS}</script>\n</body>", 1)
    return out


def _copy_edition_assets(item: dict[str, Any], dst_dir: Path) -> None:
    """Copy binary & text assets for a day edition into _site/ and patch interactive edition.html."""
    src_dir = item["src_dir"]
    dst_dir.mkdir(parents=True, exist_ok=True)
    for fname in ("edition.png", "linkedin.png", "edition.json", "linkedin-caption.txt"):
        src_file = src_dir / fname
        if src_file.is_file():
            shutil.copy2(src_file, dst_dir / fname)

    src_thumbs = src_dir / "thumbs"
    if src_thumbs.is_dir():
        dst_thumbs = dst_dir / "thumbs"
        dst_thumbs.mkdir(parents=True, exist_ok=True)
        for tname in ("edition.jpg", "linkedin.jpg"):
            tfile = src_thumbs / tname
            if tfile.is_file():
                shutil.copy2(tfile, dst_thumbs / tname)

    src_html = src_dir / "edition.html"
    if src_html.is_file():
        rewritten = _patch_interactive_edition_html(src_html.read_text(encoding="utf-8"))
        (dst_dir / "edition.html").write_text(rewritten, encoding="utf-8")


def _render_privacy_page(latest_item: dict[str, Any], out_dir: Path, base_url: str) -> str:
    contact = "jmcarbo@gmail.com"
    body_html = (
        '<section class="hero-panel" aria-labelledby="privacy-title">\n'
        '  <div class="kicker">LEGAL · PRIVACY</div>\n'
        '  <h1 class="page-title" id="privacy-title">Privacy policy</h1>\n'
        '  <p class="page-deck">Last updated 4 December 2026. This policy covers the '
        'AI Trends Daily website and the LinkedIn publishing integration that shares '
        'each edition to the author’s LinkedIn profile.</p>\n'
        '</section>\n'
        '<section aria-label="Privacy details">\n'
        '  <h2>What this site collects</h2>\n'
        '  <p>The published site is static. It sets no advertising or analytics cookies, '
        'runs no third-party trackers, and stores nothing in your browser beyond what '
        'your browser keeps for any web page.</p>\n'
        '  <h2>LinkedIn publishing integration</h2>\n'
        '  <p>AI Trends Daily uses LinkedIn’s official OAuth 2.0 and Posts API to publish '
        'editions to the author’s own profile. The integration requests '
        '<code>openid</code>, <code>profile</code>, and <code>w_member_social</code>. '
        'It reads the author’s basic profile (name, picture, and member id) to address '
        'the post, and it never reads connections, messages, or other members’ data.</p>\n'
        '  <p>The resulting access token is stored locally on the author’s machine in a '
        'file excluded from version control. It is not transmitted to this website or to '
        'any third party, and it is revoked by removing the app’s access in LinkedIn '
        'settings or by deleting the stored token.</p>\n'
        '  <h2>Edition content</h2>\n'
        '  <p>Each edition links to publicly available sources. No reader accounts, email '
        'addresses, or payment details are collected by this site.</p>\n'
        '  <h2>Contact</h2>\n'
        f'  <p>Questions or deletion requests: <a href="mailto:{E(contact)}">{E(contact)}</a>.</p>\n'
        '</section>\n'
    )
    return _render_page_shell(
        page_dir=out_dir,
        out_dir=out_dir,
        base_url=base_url,
        title="AI Trends Daily — Privacy policy",
        description="Privacy policy for the AI Trends Daily website and its LinkedIn publishing integration.",
        canonical_url=f"{base_url}/privacy.html",
        og_type="website",
        og_image_url=f"{base_url}/editions/{latest_item['year']:04d}/{latest_item['month']:02d}/{latest_item['day']:02d}/edition.png",
        og_image_alt="AI Trends Daily privacy policy",
        json_ld={
            "@context": "https://schema.org",
            "@type": "WebPage",
            "name": "AI Trends Daily — Privacy policy",
            "url": f"{base_url}/privacy.html",
        },
        latest_item=latest_item,
        active_nav="",
        body_html=body_html,
    )


def build_site(
    output_dir: Path | None = None,
    base_url: str | None = None,
    clean: bool = False,
) -> dict[str, Any]:
    """Build complete static site under _site/ (or output_dir) from committed editions/."""
    records = _load_records()
    if not records:
        raise RuntimeError(f"No committed editions found under {editions_root()}")

    out_dir = (output_dir or site_root()).resolve()
    eff_base = (base_url or pages_base_url()).strip().rstrip("/")

    if clean and out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Static infrastructure & assets
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")
    assets_dir = out_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    (assets_dir / "site.css").write_text(SITE_CSS, encoding="utf-8")
    (assets_dir / "site.js").write_text(SITE_JS, encoding="utf-8")

    # Copy day edition assets first so thumbnail/PNG checks see exact output files
    for item in records:
        _copy_edition_assets(item, _edition_site_dir(out_dir, item))

    latest_item = records[-1]

    # Build day pages
    for idx, item in enumerate(records):
        prev_item = records[idx - 1] if idx > 0 else None
        next_item = records[idx + 1] if idx + 1 < len(records) else None
        day_dir = _edition_site_dir(out_dir, item)
        day_html = _render_day_page(item, prev_item, next_item, latest_item, out_dir, eff_base)
        (day_dir / "index.html").write_text(day_html, encoding="utf-8")

    # Track ISO week cross-month spans and group by year/month
    iso_week_months: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    by_ym: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
    by_year: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        wk_key = (r["iso_year"], r["iso_week"])
        ym = (r["year"], r["month"])
        if ym not in iso_week_months[wk_key]:
            iso_week_months[wk_key].append(ym)
        by_ym[ym].append(r)
        by_year[r["year"]].append(r)
    for wk_key in iso_week_months:
        iso_week_months[wk_key].sort()

    sorted_yms = sorted(by_ym.keys())
    for idx, ym in enumerate(sorted_yms):
        prev_ym = sorted_yms[idx - 1] if idx > 0 else None
        next_ym = sorted_yms[idx + 1] if idx + 1 < len(sorted_yms) else None
        y, m = ym
        month_html = _render_month_page(
            y, m, by_ym[ym], prev_ym, next_ym, iso_week_months, latest_item, out_dir, eff_base
        )
        month_dir = out_dir / "editions" / f"{y:04d}" / f"{m:02d}"
        month_dir.mkdir(parents=True, exist_ok=True)
        (month_dir / "index.html").write_text(month_html, encoding="utf-8")

    sorted_years = sorted(by_year.keys())
    for y in sorted_years:
        year_html = _render_year_page(y, by_year[y], latest_item, out_dir, eff_base)
        year_dir = out_dir / "editions" / f"{y:04d}"
        year_dir.mkdir(parents=True, exist_ok=True)
        (year_dir / "index.html").write_text(year_html, encoding="utf-8")

    # Archive & search index
    archive_dir = out_dir / "archive"
    archive_dir.mkdir(parents=True, exist_ok=True)
    search_index = _build_search_index(records)
    (archive_dir / "search-index.json").write_text(
        json.dumps(search_index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (archive_dir / "index.html").write_text(
        _render_archive_page(records, latest_item, out_dir, eff_base), encoding="utf-8"
    )

    # Front page, 404, RSS, sitemap, robots
    (out_dir / "index.html").write_text(
        _render_front_page(records, out_dir, eff_base), encoding="utf-8"
    )
    (out_dir / "404.html").write_text(
        _render_404_page(latest_item, out_dir, eff_base), encoding="utf-8"
    )
    (out_dir / "privacy.html").write_text(
        _render_privacy_page(latest_item, out_dir, eff_base), encoding="utf-8"
    )
    (out_dir / "feed.xml").write_text(
        _render_feed_xml(records, eff_base), encoding="utf-8"
    )
    (out_dir / "sitemap.xml").write_text(
        _render_sitemap_xml(records, sorted_years, sorted_yms, eff_base), encoding="utf-8"
    )
    (out_dir / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {eff_base}/sitemap.xml\n", encoding="utf-8"
    )

    return {
        "output_dir": str(out_dir),
        "base_url": eff_base,
        "days": len(records),
        "months": len(sorted_yms),
        "years": len(sorted_years),
        "html_pages": 3 + len(records) + len(sorted_yms) + len(sorted_years),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build static GitHub Pages site under _site/.")
    parser.add_argument("--output", help="Output directory (defaults to _site/)")
    parser.add_argument("--base-url", help="Override canonical GitHub Pages base URL")
    parser.add_argument("--clean", action="store_true", help="Remove output directory before rebuilding")
    args = parser.parse_args(argv)

    out = Path(args.output).expanduser().resolve() if args.output else None
    stats = build_site(output_dir=out, base_url=args.base_url, clean=args.clean)
    print(
        f"PAGES_BUILT: out={stats['output_dir']} base_url={stats['base_url']} "
        f"years={stats['years']} months={stats['months']} days={stats['days']} pages={stats['html_pages']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
