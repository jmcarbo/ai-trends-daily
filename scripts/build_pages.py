#!/usr/bin/env python3
"""Deterministic static site generator for ai-trends-daily (_site/).

Builds a lean, accessible, zero-CDN publication site from committed
editions/YYYY/MM/DD/ artifacts without mutating the committed git tree.

Key surfaces under _site/ (configurable via --output):
  .nojekyll
  index.html                        Lean single-viewport interactive broadsheet (latest edition)
  editions/YYYY/MM/DD/index.html    Lean single-viewport interactive broadsheet for date YYYY-MM-DD
  editions/YYYY/MM/DD/edition.html  Standalone interactive broadsheet with Pages nav
  editions/YYYY/MM/DD/...           Copied PNGs, JPEGs, edition.json, and linkedin-caption.txt
  ontology/index.html               Standalone 2D Evolving Ontology Atlas (Concepts, Clusters, Entities, Matrix)
  archive/index.html                Progressive-enhancement searchable archive
  archive/search-index.json         Backward-compatible edition search index
  assets/ontology.json              Inferred evolving ontology (domains, concepts, clusters, entities, timeline)
  assets/items-index.json           Compact integer-indexed search catalog across all trends/radar/ambient
  assets/site.css                   FT/Swiss warm-paper stylesheet (zero external fonts/CDNs)
  assets/site.js                    Interactive broadsheet, Date Jump, Search Palette, 2D Ontology Explorer
  editions/YYYY/index.html          Year overview & Pulse trajectory
  editions/YYYY/MM/index.html       Month visual gallery grouped by ISO week
  privacy.html, 404.html, feed.xml, sitemap.xml, robots.txt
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
    site_root,
)
from ontology import (  # noqa: E402
    build_edition_ontology_slice,
    write_ontology_artifacts,
)
from render import (  # noqa: E402
    CAT_COLORS,
    STAGE_META,
    cat_glyph_svg,
    render_heat_bar_svg,
    stage_glyph_svg,
)

E = html.escape
REPO_GITHUB_URL = "https://github.com/jmcarbo/ai-trends-daily"
ASSETS_SRC_DIR = Path(__file__).resolve().parent / "site_assets"

FAVICON_DATA_URI = (
    "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
    "%3Crect width='32' height='32' fill='%23FAF7F2'/%3E"
    "%3Crect x='2' y='2' width='28' height='4' fill='%23B8292F'/%3E"
    "%3Crect x='2' y='26' width='28' height='2' fill='%23181715'/%3E"
    "%3Ctext x='16' y='22' text-anchor='middle' font-family='Georgia,serif' "
    "font-size='15' font-weight='700' fill='%23181715'%3EAI%3C/text%3E%3C/svg%3E"
)

ARCHIVE_LINK_SPAN_RE = re.compile(
    r'(?:<span>\s*)?<a\s+href="[^"]*README\.md"[^>]*>Archive</a>(?:\s*</span>)?'
)
POSTER_STYLE_RE = re.compile(r"<style>(.*?)</style>", re.DOTALL)
POSTER_MAIN_RE = re.compile(r'(<main\s+class="poster"\s+id="poster"[^>]*>.*?</main>)', re.DOTALL)
HTML_BODY_BLOCK_RE = re.compile(r"html,\s*body\s*\{[^}]*\}", re.DOTALL)

SEARCH_ICON_SVG = (
    '<svg class="vb-icon" width="14" height="14" viewBox="0 0 16 16" fill="none" '
    'stroke="currentColor" stroke-width="1.7" aria-hidden="true">'
    '<circle cx="7" cy="7" r="4.8"/><line x1="10.7" y1="10.7" x2="14.2" y2="14.2"/></svg>'
)

ONTOLOGY_ICON_SVG = (
    '<svg class="vb-icon" width="14" height="14" viewBox="0 0 16 16" fill="none" '
    'stroke="currentColor" stroke-width="1.5" aria-hidden="true">'
    '<circle cx="3.5" cy="8" r="2"/><circle cx="12.5" cy="3.5" r="2"/><circle cx="12.5" cy="12.5" r="2"/>'
    '<line x1="5.4" y1="7.1" x2="10.6" y2="4.4"/><line x1="5.4" y1="8.9" x2="10.6" y2="11.6"/></svg>'
)


def _read_static_asset(name: str) -> str:
    return (ASSETS_SRC_DIR / name).read_text(encoding="utf-8")


def _rel(from_dir: Path, target: Path) -> str:
    return Path(os.path.relpath(target, from_dir)).as_posix()


def _safe_inline_json(payload: Any) -> str:
    """Serialize compact JSON safely for inline <script> blocks."""
    return (
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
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


def _fmt_compact_date(d: dt.date) -> str:
    return f"{d.strftime('%a')}, {d.day} {d.strftime('%b %Y')}"


def _fmt_month_day(d: dt.date) -> str:
    return f"{d.strftime('%b')} {d.day}"


def _pulse_dot_color(band: str) -> str:
    if band == "SEISMIC":
        return "#B8292F"
    if band == "HEATED":
        return "#A35A0D"
    if band == "ACTIVE":
        return "#237356"
    return "#526070"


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


def _extract_poster_parts(src_dir: Path) -> tuple[str, str]:
    """Extract clean poster CSS and <div class='poster' id='poster'>...</div> from edition.html."""
    raw_path = src_dir / "edition.html"
    if not raw_path.is_file():
        return "", '<div class="poster" id="poster"><h1 class="mast-title">AI TRENDS DAILY</h1></div>'
    raw = raw_path.read_text(encoding="utf-8")

    css = ""
    m_css = POSTER_STYLE_RE.search(raw)
    if m_css:
        css = HTML_BODY_BLOCK_RE.sub("", m_css.group(1))

    poster_html = '<div class="poster" id="poster"><h1 class="mast-title">AI TRENDS DAILY</h1></div>'
    m_main = POSTER_MAIN_RE.search(raw)
    if m_main:
        frag = m_main.group(1)
        frag = re.sub(
            r'^<main\s+class="poster"\s+id="poster"[^>]*>',
            '<div class="poster" id="poster" role="region" aria-label="Interactive AI Trends Broadsheet">',
            frag,
            count=1,
        )
        frag = re.sub(r"</main>\s*$", "</div>", frag, count=1)
        poster_html = frag
    return css, poster_html


# ---------------------------------------------------------------------------
# Preserved card helpers (exported for unit tests & backward compatibility)
# ---------------------------------------------------------------------------


def _render_delta_pill(delta: dict[str, Any]) -> str:
    direction = str(delta.get("direction") or "new")
    hd = delta.get("heat_delta")
    days_active = int(delta.get("days_active") or 1)
    if direction == "new":
        text, bg, fg = "NEW", "#F5E2E4", "#9E1F28"
    elif direction == "up":
        diff = f"+{hd}" if hd is not None else "UP"
        text, bg, fg = f"▲ {diff} · {days_active}d", "#CBE4D9", "#144B37"
    elif direction == "down":
        diff = f"{hd}" if hd is not None else "DOWN"
        text, bg, fg = f"▼ {diff} · {days_active}d", "#F0DEC4", "#733D05"
    else:
        text, bg, fg = f"— · {days_active}d", "#EAE4DA", "#4E4840"
    return f'<span class="pill" style="background:{bg};color:{fg}">{E(text)}</span>'


def _render_consensus_pips(cross: dict[str, Any]) -> str:
    fc = int(cross.get("family_count") or 1)
    fams = [FAMILY_CODES.get(f, str(f)[:2].upper()) for f in (cross.get("families") or [])]
    fam_str = " ".join(fams) if fams else "1"
    return f'<span class="mono-meta">{fc}/5 ({E(fam_str)})</span>'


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
            f'<a class="inline-action-link" href="{E(surl)}" target="_blank" rel="noopener noreferrer">'
            f'[{E(fam_code)}] {E(pub)}: {E(lbl)}{E(meta)} ↗</a>'
        )

    clean_detail = _clean_detail_snippet(t.get("detail"), t.get("why_it_matters"))
    return (
        f'<article class="archive-card" style="border-left:4px solid {c["bar"]}" data-signal-card data-category="{E(pid)}">\n'
        f'  <div class="kicker-row">\n'
        f'    <span class="pill" style="background:#181715;color:#FFFDF9">#{rank}</span>\n'
        f'    <span class="pill" style="background:{c["wash"]};color:{c["ink"]}">'
        f'{cat_glyph_svg(pid, size=12, color=c["ink"])} {E(pillar_label)}</span>\n'
        f'    <span class="pill" style="background:{st_bg};color:{st_ink}">'
        f'{stage_glyph_svg(stage, st_ink)} {E(st_label)}</span>\n'
        f'    {_render_delta_pill(t.get("delta") or {})}\n'
        f'    <span class="mono-meta">{render_heat_bar_svg(heat, c["bar"], width=72, height=9)} Heat {heat} · Vel {vel}</span>\n'
        f'  </div>\n'
        f'  <h3 class="archive-card-title">{hl_html}</h3>\n'
        f'  <p class="card-tagline">{E(str(t.get("why_it_matters") or ""))}</p>\n'
        f'  <p class="card-tagline">{E(clean_detail)}</p>\n'
        f'  <div class="graphic-card-actions">{"".join(src_links)}</div>\n'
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
    head_html = (
        f'<div class="stat-value">{E(str(r.get("big_figure") or ""))}</div>'
        if slot == "figure"
        else f'<h3 class="archive-card-title">{E(str(r.get("title") or ""))}</h3>'
    )
    footer_html = (
        f'<div class="graphic-card-actions"><a class="inline-action-link" href="{E(url)}" target="_blank" rel="noopener noreferrer">Open Source ↗</a></div>'
        if is_safe_https_url(url)
        else ""
    )
    return (
        f'<article class="archive-card" style="border-top:3px solid {c["bar"]}">\n'
        f'  <div class="kicker-row"><span class="kicker" style="color:{c["ink"]}">{E(kicker)}</span><span class="mono-meta">{E(metric)}</span></div>\n'
        f'  {head_html}\n'
        f'  <p class="card-tagline">{E(note)}</p>\n'
        f'  <p class="mono-meta">{E(detail)}</p>\n'
        f'  {footer_html}\n'
        f'</article>'
    )


# ---------------------------------------------------------------------------
# Shared Interactive Overlays (Search Palette, 2D Ontology Modal, Lightbox)
# ---------------------------------------------------------------------------


def _render_shared_overlays(
    *,
    page_dir: Path,
    out_dir: Path,
    latest_item: dict[str, Any],
    include_drawer: bool = False,
    include_viewer_popovers: bool | None = None,
) -> str:
    archive_href = _rel(page_dir, out_dir / "archive" / "index.html")
    latest_href = _rel(page_dir, out_dir / "index.html")
    with_popovers = include_drawer if include_viewer_popovers is None else include_viewer_popovers

    drawer_html = (
        '<div class="amb-tooltip" id="amb-tooltip" role="tooltip"></div>\n'
        '<div class="dr-backdrop" id="dr-backdrop"></div>\n'
        '<aside class="dr-panel" id="dr-panel" role="dialog" aria-modal="true" aria-hidden="true" inert aria-label="Signal evidence and ontology drawer">\n'
        '  <div class="dr-top">\n'
        '    <span class="dr-top-kicker" id="dr-kicker">SIGNAL</span>\n'
        '    <div class="dr-top-actions">\n'
        '      <button type="button" class="dr-icon-btn" id="dr-copy-link">Copy Link</button>\n'
        '      <button type="button" class="dr-icon-btn" id="dr-close">Close <kbd class="vb-kbd kbd-hint">Esc</kbd></button>\n'
        '    </div>\n'
        '  </div>\n'
        '  <div class="dr-body" id="dr-body"></div>\n'
        '  <div class="dr-foot">\n'
        '    <button type="button" class="dr-step-btn" id="dr-prev">← Prev <kbd class="vb-kbd kbd-hint">[</kbd></button>\n'
        '    <span class="dr-step-count" id="dr-count"></span>\n'
        '    <button type="button" class="dr-step-btn" id="dr-next"><kbd class="vb-kbd kbd-hint">]</kbd> Next →</button>\n'
        '  </div>\n'
        '</aside>\n'
        if include_drawer
        else ""
    )

    date_popover = (
        '<div class="pop-backdrop" id="pop-backdrop" hidden></div>\n'
        '<div class="dp-popover" id="dp-popover" role="dialog" aria-modal="true" aria-label="Jump to edition date" hidden>\n'
        '  <div class="dp-head">\n'
        '    <div class="dp-month-nav">\n'
        '      <button type="button" class="dp-nav-btn" id="dp-prev-month" aria-label="Previous month">‹</button>\n'
        '      <span class="dp-month-title" id="dp-month-title">Loading…</span>\n'
        '      <button type="button" class="dp-nav-btn" id="dp-next-month" aria-label="Next month">›</button>\n'
        '    </div>\n'
        f'    <a class="dp-latest-btn" id="dp-latest-btn" href="{E(latest_href)}">Latest ({E(latest_item["date"][5:])})</a>\n'
        '  </div>\n'
        '  <label class="sr-only" for="dp-quick-input">Jump to date or edition number</label>\n'
        '  <input class="dp-quick-input" id="dp-quick-input" type="search" placeholder="Jump: 2026-11-20, #015, or keyword…">\n'
        '  <div class="dp-quick-matches" id="dp-quick-matches" hidden></div>\n'
        '  <div class="dp-weekdays" aria-hidden="true"><span>M</span><span>T</span><span>W</span><span>T</span><span>F</span><span>S</span><span>S</span></div>\n'
        '  <div class="dp-grid" id="dp-grid"></div>\n'
        '  <div class="dp-legend" aria-hidden="true">\n'
        '    <span class="dp-legend-item"><span class="vb-pulse-dot" style="background:#B8292F"></span>Seismic 85+</span>\n'
        '    <span class="dp-legend-item"><span class="vb-pulse-dot" style="background:#A35A0D"></span>Heated 70+</span>\n'
        '    <span class="dp-legend-item"><span class="vb-pulse-dot" style="background:#237356"></span>Active</span>\n'
        '  </div>\n'
        '  <div class="dp-preview" id="dp-preview"></div>\n'
        '  <div class="dp-foot">\n'
        '    <div class="dp-months" id="dp-months"></div>\n'
        f'    <a class="dp-all-link" href="{E(archive_href)}">All Editions →</a>\n'
        '  </div>\n'
        '</div>\n'
        if with_popovers
        else ""
    )

    search_modal = (
        '<div class="modal-backdrop" id="sp-backdrop" hidden>\n'
        '  <div class="sp-modal" role="dialog" aria-modal="true" aria-label="Search signals, clusters, and ontology">\n'
        '    <div class="sp-input-row">\n'
        f'      {SEARCH_ICON_SVG}\n'
        '      <label class="sr-only" for="sp-input">Search items, clusters, concepts, entities, or dates</label>\n'
        '      <input class="sp-input" id="sp-input" type="search" placeholder="Search items, story clusters, concepts, entities, or dates…" autocomplete="off">\n'
        '      <button type="button" class="sp-clear-btn" id="sp-clear" hidden>Clear</button>\n'
        '      <button type="button" class="dr-icon-btn" id="sp-close">Close <kbd class="vb-kbd kbd-hint">Esc</kbd></button>\n'
        '    </div>\n'
        '    <div class="sp-tabs-row">\n'
        '      <div class="sp-tabs" role="tablist" aria-label="Search scope">\n'
        '        <button type="button" class="sp-tab" role="tab" data-sp-tab="all" aria-selected="true">All</button>\n'
        '        <button type="button" class="sp-tab" role="tab" data-sp-tab="clusters" aria-selected="false">Clusters &amp; Topics</button>\n'
        '        <button type="button" class="sp-tab" role="tab" data-sp-tab="items" aria-selected="false">Items</button>\n'
        '        <button type="button" class="sp-tab" role="tab" data-sp-tab="editions" aria-selected="false">Editions</button>\n'
        '      </div>\n'
        '      <span class="mono-meta" id="sp-status" aria-live="polite"></span>\n'
        '    </div>\n'
        '    <div class="sp-domains" id="sp-domains" role="group" aria-label="Filter by domain"></div>\n'
        '    <div class="sp-results" id="sp-results"></div>\n'
        '    <div class="sp-foot">\n'
        '      <span>↑/↓ navigate · Enter open · Esc close</span>\n'
        '      <span>100% static client-side index</span>\n'
        '    </div>\n'
        '  </div>\n'
        '</div>\n'
    )

    ontology_modal = (
        '<div class="modal-backdrop" id="ox-backdrop" hidden>\n'
        '  <div class="ox-modal" role="dialog" aria-modal="true" aria-label="Evolving AI Ontology Explorer">\n'
        '    <div class="ox-head">\n'
        '      <div class="ox-head-top">\n'
        '        <div class="ox-title-wrap">\n'
        '          <h2 class="ox-heading">Evolving AI Ontology</h2>\n'
        '          <span class="ox-stats-inline" data-ox-stats></span>\n'
        '        </div>\n'
        '        <button type="button" class="dr-icon-btn" id="ox-close">Close <kbd class="vb-kbd kbd-hint">Esc</kbd></button>\n'
        '      </div>\n'
        '      <div class="ox-controls">\n'
        '        <div class="ox-tabs" role="tablist" aria-label="Ontology view">\n'
        '          <button type="button" class="sp-tab" role="tab" data-ox-tab="concepts" aria-selected="true">Concepts</button>\n'
        '          <button type="button" class="sp-tab" role="tab" data-ox-tab="clusters" aria-selected="false">Story Clusters</button>\n'
        '          <button type="button" class="sp-tab" role="tab" data-ox-tab="entities" aria-selected="false">Entities</button>\n'
        '          <button type="button" class="sp-tab" role="tab" data-ox-tab="matrix" aria-selected="false">Evolution Matrix</button>\n'
        '        </div>\n'
        '        <input class="ox-filter-input" type="search" data-ox-filter placeholder="Filter ontology…" aria-label="Filter ontology">\n'
        '      </div>\n'
        '      <div class="ox-facets">\n'
        '        <div class="ox-facet-group" data-ox-domains role="group" aria-label="Filter by domain"></div>\n'
        '        <div class="ox-facet-group" data-ox-statuses role="group" aria-label="Filter by lifecycle"></div>\n'
        '      </div>\n'
        '    </div>\n'
        '    <div class="ox-body" data-ox-body>\n'
        '      <div class="ox-master" data-ox-master></div>\n'
        '      <div class="ox-detail" data-ox-detail></div>\n'
        '    </div>\n'
        '  </div>\n'
        '</div>\n'
    )

    lightbox = (
        '<dialog id="graphic-lightbox" class="lightbox-dialog" aria-labelledby="lightbox-title">\n'
        '  <div class="lightbox-panel">\n'
        '    <div class="lightbox-header">\n'
        '      <div><div class="mono-meta" id="lightbox-meta">Edition</div><strong id="lightbox-title">Graphic Preview</strong></div>\n'
        '      <div class="graphic-card-actions">\n'
        '        <button type="button" id="lightbox-tab-edition" class="filter-pill" aria-pressed="true">16:9 Broadsheet</button>\n'
        '        <button type="button" id="lightbox-tab-linkedin" class="filter-pill" aria-pressed="false">4:5 LinkedIn</button>\n'
        '        <button type="button" id="lightbox-close" class="btn">Close</button>\n'
        '      </div>\n'
        '    </div>\n'
        '    <div class="lightbox-stage"><img id="lightbox-img" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==" alt="Edition graphic preview"></div>\n'
        '    <div class="lightbox-footer">\n'
        '      <a id="lightbox-download" class="inline-action-link" href="#" download>Download PNG</a>\n'
        '      <span class="mono-meta">Press Esc to close</span>\n'
        '    </div>\n'
        '  </div>\n'
        '</dialog>\n'
        if with_popovers
        else ""
    )

    return drawer_html + date_popover + search_modal + ontology_modal + lightbox


# ---------------------------------------------------------------------------
# 1. LEAN VIEWER SHELL (/index.html and /editions/YYYY/MM/DD/index.html)
# ---------------------------------------------------------------------------


def _render_mobile_signal_index(item: dict[str, Any]) -> str:
    """Compact, legible mobile-only (<860px) signal list tapping into the same Evidence Drawer."""
    doc = item["doc"]
    mh = doc["masthead"]
    trends = sorted(doc["trends"], key=lambda t: int(t["rank"]))
    radar = doc.get("radar") or []
    ambient = doc.get("ambient_signals") or []

    rows: list[str] = []
    for t in trends:
        pid = str(t.get("category") or "industry")
        c = CAT_COLORS.get(pid, CAT_COLORS["industry"])
        rank = int(t["rank"])
        bg = "#B8292F" if rank == 1 else c["bar"]
        rows.append(
            f'<li><button type="button" class="mb-row" data-open-item="trend:{E(str(t["id"]))}">'
            f'<span class="mb-row-rank" style="--row-accent:{bg}">{rank}</span>'
            f'<span class="mb-row-body">'
            f'<span class="mb-row-hl">{E(str(t["headline"]))}</span>'
            f'<span class="mb-row-meta">Heat {int(t["heat"])} · {E(str(t.get("key_metric") or PILLAR_LABELS.get(pid, pid)))}</span>'
            f'</span>'
            f'<span class="mb-row-chev" aria-hidden="true">›</span>'
            f'</button></li>'
        )

    radar_btns: list[str] = []
    for rad in radar:
        slot = str(rad.get("slot") or "")
        ttl = str(rad.get("big_figure") or rad.get("title") or "")
        radar_btns.append(
            f'<button type="button" class="mb-radar-btn" data-open-item="radar:{E(slot)}">'
            f'<span class="mb-radar-kicker">{E(str(rad.get("kicker") or slot.upper()))}</span>'
            f'<span class="mb-radar-title">{E(ttl)}</span>'
            f'</button>'
        )

    amb_html = ""
    if ambient:
        amb_btns = "".join(
            f'<button type="button" class="mb-ambient-btn" data-open-item="ambient:{E(str(a["id"]))}">'
            f'<span>{E(str(a.get("headline") or ""))}</span>'
            f'<span class="mono-meta">H{int(a.get("heat", 50))}</span>'
            f'</button>'
            for a in ambient
        )
        amb_html = (
            f'<details class="mb-ambient-details">'
            f'<summary>Also Tracked ({len(ambient)} ambient signals)</summary>'
            f'{amb_btns}'
            f'</details>'
        )

    return (
        '<section class="mb-index" aria-label="Edition signals index">\n'
        '  <div class="mb-index-head">\n'
        f'    <span class="mb-index-title">Ranked Signals · {E(item["date"])}</span>\n'
        f'    <span class="mb-index-meta">Pulse {int(mh["pulse_index"])} · {E(mh["pulse_band"])}</span>\n'
        '  </div>\n'
        f'  <ol class="mb-list">{"".join(rows)}</ol>\n'
        f'  <div class="mb-radar-grid">{"".join(radar_btns)}</div>\n'
        f'  {amb_html}\n'
        '</section>\n'
    )


def _render_viewer_page(
    *,
    item: dict[str, Any],
    prev_item: dict[str, Any] | None,
    next_item: dict[str, Any] | None,
    latest_item: dict[str, Any],
    page_dir: Path,
    out_dir: Path,
    base_url: str,
    is_front_page: bool,
    ontology_payload: dict[str, Any],
    items_payload: dict[str, Any],
) -> str:
    doc = item["doc"]
    mh = doc["masthead"]
    d = item["date_obj"]
    ed_num = int(doc.get("edition_number", 1))
    trends = sorted(doc["trends"], key=lambda t: int(t["rank"]))
    hero = trends[0]

    data_root = _rel(page_dir, out_dir)
    css_href = _rel(page_dir, out_dir / "assets" / "site.css")
    js_href = _rel(page_dir, out_dir / "assets" / "site.js")
    home_href = _rel(page_dir, out_dir / "index.html")
    archive_href = _rel(page_dir, out_dir / "archive" / "index.html")
    ontology_href = _rel(page_dir, out_dir / "ontology" / "index.html")
    month_href = _rel(page_dir, out_dir / "editions" / f"{d.year:04d}" / f"{d.month:02d}" / "index.html")
    feed_href = _rel(page_dir, out_dir / "feed.xml")
    privacy_href = _rel(page_dir, out_dir / "privacy.html")

    ed_site_dir = _edition_site_dir(out_dir, item)
    ed_png_href = _rel(page_dir, ed_site_dir / "edition.png")
    li_png_href = _rel(page_dir, ed_site_dir / "linkedin.png")
    ed_json_href = _rel(page_dir, ed_site_dir / "edition.json")
    ed_inter_href = _rel(page_dir, ed_site_dir / "edition.html")
    cap_txt_href = _rel(page_dir, ed_site_dir / "linkedin-caption.txt")

    prev_href = _rel(page_dir, _edition_site_dir(out_dir, prev_item) / "index.html") if prev_item else ""
    next_href = _rel(page_dir, _edition_site_dir(out_dir, next_item) / "index.html") if next_item else ""

    site_ed_prefix = f"editions/{d.year:04d}/{d.month:02d}/{d.day:02d}"
    canonical = f"{base_url}/" if is_front_page else f"{base_url}/{site_ed_prefix}/"
    day_canonical = f"{base_url}/{site_ed_prefix}/"
    og_img = f"{base_url}/{site_ed_prefix}/edition.png"
    gh_tree = f"{REPO_GITHUB_URL}/tree/main/{site_ed_prefix}"

    extra_head = ""
    if prev_href and not is_front_page:
        extra_head += f'<link rel="prev" href="{E(prev_href)}">\n'
    if next_href and not is_front_page:
        extra_head += f'<link rel="next" href="{E(next_href)}">\n'

    # Read caption for optional copy action in quiet overflow menu
    cap_path = ed_site_dir / "linkedin-caption.txt"
    cap_raw = cap_path.read_text(encoding="utf-8").strip() if cap_path.is_file() else ""
    marker = "--- FIRST COMMENT (PRIMARY SOURCES) ---"
    post_body = cap_raw.split(marker, 1)[0].strip() if marker in cap_raw else cap_raw

    poster_css, poster_html = _extract_poster_parts(item["src_dir"])
    ont_slice = build_edition_ontology_slice(item["date"], ontology_payload, items_payload)

    prev_el = (
        f'<a class="vb-step" href="{E(prev_href)}" data-pager="prev" '
        f'title="Previous edition: {E(prev_item["date"])} (←)" aria-label="Previous day {E(prev_item["date"])}">←</a>'
        if prev_item
        else '<span class="vb-step is-disabled" aria-hidden="true">←</span>'
    )
    next_el = (
        f'<a class="vb-step" href="{E(next_href)}" data-pager="next" '
        f'title="Next edition: {E(next_item["date"])} (→)" aria-label="Next day {E(next_item["date"])}">→</a>'
        if next_item
        else '<span class="vb-step is-disabled" aria-hidden="true">→</span>'
    )
    latest_pill = (
        f'<a class="vb-latest-pill" href="{E(home_href)}" title="Jump to latest edition ({E(latest_item["date"])})">Latest ({E(latest_item["date"][5:])}) →</a>'
        if item["date"] != latest_item["date"]
        else ""
    )

    p_dot = _pulse_dot_color(str(mh.get("pulse_band") or ""))

    more_menu_html = (
        '<div class="more-menu" id="more-menu" role="menu" aria-label="Edition assets and navigation" hidden>\n'
        '  <div class="more-group-lbl">Edition Visuals &amp; Share</div>\n'
        f'  <button type="button" class="more-item" role="menuitem" data-copy-url="{E(day_canonical)}"><span>Copy Briefing Link</span><span class="mono-meta">URL</span></button>\n'
        f'  <button type="button" class="more-item" role="menuitem" data-lightbox data-variant="linkedin" '
        f'data-edition-date="{E(item["date"])}" data-ed-num="{ed_num:03d}" data-headline="{E(hero["headline"])}" '
        f'data-img-edition="{E(site_ed_prefix + "/edition.png")}" data-img-linkedin="{E(site_ed_prefix + "/linkedin.png")}">'
        '<span>Preview 4:5 LinkedIn Card</span><span class="mono-meta">PNG</span></button>\n'
        f'  <a class="more-item" role="menuitem" href="{E(ed_png_href)}" download><span>Download 16:9 Broadsheet</span><span class="mono-meta">4K</span></a>\n'
        f'  <a class="more-item" role="menuitem" href="{E(li_png_href)}" download><span>Download 4:5 LinkedIn Poster</span><span class="mono-meta">PNG</span></a>\n'
        + (
            '  <button type="button" class="more-item" role="menuitem" data-copy-target="#hidden-linkedin-caption"><span>Copy LinkedIn Caption</span><span class="mono-meta">TXT</span></button>\n'
            if post_body
            else ""
        )
        + '  <div class="more-sep"></div>\n'
        '  <div class="more-group-lbl">Data &amp; Source</div>\n'
        f'  <a class="more-item" role="menuitem" href="{E(ed_json_href)}"><span>Edition JSON</span><span class="mono-meta">.json</span></a>\n'
        f'  <a class="more-item" role="menuitem" href="{E(cap_txt_href)}"><span>Caption File</span><span class="mono-meta">.txt</span></a>\n'
        f'  <a class="more-item" role="menuitem" href="{E(ed_inter_href)}"><span>Standalone Broadsheet</span><span class="mono-meta">↗</span></a>\n'
        f'  <a class="more-item" role="menuitem" href="{E(gh_tree)}" target="_blank" rel="noopener noreferrer"><span>Edition on GitHub</span><span class="mono-meta">↗</span></a>\n'
        '  <div class="more-sep"></div>\n'
        '  <div class="more-group-lbl">Browse</div>\n'
        f'  <a class="more-item" role="menuitem" href="{E(ontology_href)}"><span>Ontology Atlas</span><span class="mono-meta">2D</span></a>\n'
        f'  <a class="more-item" role="menuitem" href="{E(archive_href)}"><span>Full Edition Archive</span><span class="mono-meta">All</span></a>\n'
        f'  <a class="more-item" role="menuitem" href="{E(month_href)}"><span>{E(calendar.month_name[d.month])} {d.year} Gallery</span><span class="mono-meta">Month</span></a>\n'
        f'  <a class="more-item" role="menuitem" href="{E(feed_href)}"><span>RSS Feed</span><span class="mono-meta">XML</span></a>\n'
        f'  <a class="more-item" role="menuitem" href="{E(privacy_href)}"><span>Privacy Policy</span><span class="mono-meta">Legal</span></a>\n'
        '</div>\n'
    )

    hidden_cap = (
        f'<pre id="hidden-linkedin-caption" class="sr-only">{E(post_body)}</pre>\n'
        if post_body
        else ""
    )

    json_ld = (
        {
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": "AI Trends Daily",
            "url": f"{base_url}/",
            "description": "Automated daily visual intelligence briefings for the AI ecosystem.",
            "dateModified": doc.get("generated_at") or f"{item['date']}T08:00:00Z",
        }
        if is_front_page
        else {
            "@context": "https://schema.org",
            "@type": "NewsArticle",
            "headline": f"AI Trends Daily — {item['date']}: {hero['headline']}",
            "datePublished": doc.get("generated_at") or f"{item['date']}T08:00:00Z",
            "url": canonical,
            "image": [og_img],
            "description": str(mh.get("tagline") or ""),
            "author": {"@type": "Person", "name": "JM Carbo-Arnau"},
        }
    )

    title = (
        f"AI Trends Daily — {hero['headline']} ({item['date']})"
        if is_front_page
        else f"AI Trends Daily — {item['date']} (Ed. #{ed_num:03d})"
    )
    description = f"{hero['headline']} — {mh['tagline']} Pulse {mh['pulse_index']}/100 ({mh['pulse_band']})."

    return (
        "<!DOCTYPE html>\n"
        f'<html lang="en" data-root="{E(data_root)}" data-edition-date="{E(item["date"])}">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{E(title)}</title>\n"
        f'<meta name="description" content="{E(description)}">\n'
        f'<link rel="icon" type="image/svg+xml" href="{FAVICON_DATA_URI}">\n'
        f'<link rel="canonical" href="{E(canonical)}">\n'
        f'<link rel="alternate" type="application/rss+xml" title="AI Trends Daily RSS" href="{E(feed_href)}">\n'
        f"{extra_head}"
        f'<meta property="og:type" content="{"website" if is_front_page else "article"}">\n'
        '<meta property="og:site_name" content="AI Trends Daily">\n'
        f'<meta property="og:title" content="{E(title)}">\n'
        f'<meta property="og:description" content="{E(description)}">\n'
        f'<meta property="og:url" content="{E(canonical)}">\n'
        f'<meta property="og:image" content="{E(og_img)}">\n'
        f'<meta property="og:image:alt" content="AI Trends Daily broadsheet for {E(item["date"])}">\n'
        '<meta name="twitter:card" content="summary_large_image">\n'
        f'<meta name="twitter:title" content="{E(title)}">\n'
        f'<meta name="twitter:description" content="{E(description)}">\n'
        f'<meta name="twitter:image" content="{E(og_img)}">\n'
        f'<script type="application/ld+json">{_safe_inline_json(json_ld)}</script>\n'
        f"<style>{poster_css}</style>\n"
        f'<link rel="stylesheet" href="{E(css_href)}">\n'
        "</head>\n"
        '<body class="viewer-body">\n'
        '<a class="skip-link" href="#main-content">Skip to interactive broadsheet</a>\n'
        '<div id="live-announcer" class="sr-only" aria-live="polite" aria-atomic="true"></div>\n'
        '<header class="vb-bar">\n'
        '  <div class="vb-inner">\n'
        '    <div class="vb-left">\n'
        f'      <a class="vb-brand" href="{E(home_href)}">AI TRENDS DAILY</a>\n'
        f'      {latest_pill}\n'
        '    </div>\n'
        '    <nav class="vb-center" aria-label="Edition date navigation">\n'
        '      <div class="vb-date-group">\n'
        f'        {prev_el}\n'
        f'        <button type="button" class="vb-date-btn" id="date-jump-trigger" aria-haspopup="dialog" aria-expanded="false" title="Pulse {int(mh["pulse_index"])}/100 ({E(mh["pulse_band"])}) — jump to any date (D)">\n'
        f'          <span class="vb-pulse-dot" style="background:{p_dot}" aria-hidden="true"></span>\n'
        f'          <span>{E(_fmt_compact_date(d))}</span>\n'
        f'          <span class="vb-date-meta">#{ed_num:03d} · P{int(mh["pulse_index"])}</span>\n'
        '          <span class="vb-caret" aria-hidden="true">▾</span>\n'
        '        </button>\n'
        f'        {next_el}\n'
        '      </div>\n'
        '    </nav>\n'
        '    <div class="vb-right">\n'
        '      <button type="button" class="vb-search-btn" id="search-trigger" data-open-search aria-label="Search items and clusters">\n'
        f'        <span class="vb-search-left">{SEARCH_ICON_SVG}<span class="vb-search-label">Search items &amp; clusters…</span></span>\n'
        '        <kbd class="vb-kbd">/</kbd>\n'
        '      </button>\n'
        '      <button type="button" class="vb-ont-btn" id="ontology-trigger" data-open-ontology title="Browse Evolving Ontology (T)">\n'
        f'        {ONTOLOGY_ICON_SVG}<span>Ontology</span><kbd class="vb-kbd">T</kbd>\n'
        '      </button>\n'
        '      <button type="button" class="vb-more-btn" id="more-menu-trigger" aria-haspopup="menu" aria-expanded="false" aria-label="More options and downloads">⋯</button>\n'
        '    </div>\n'
        '  </div>\n'
        '</header>\n'
        '<div class="zoom-bar" aria-label="Broadsheet zoom controls">\n'
        '  <div class="zoom-controls">\n'
        '    <button type="button" class="zoom-btn" data-zoom-scale="0" aria-pressed="false">Fit</button>\n'
        '    <button type="button" class="zoom-btn" data-zoom-scale="0.72" aria-pressed="true">72%</button>\n'
        '    <button type="button" class="zoom-btn" data-zoom-scale="1" aria-pressed="false">100%</button>\n'
        '  </div>\n'
        '  <button type="button" class="zoom-btn" id="zoom-close-btn">Done</button>\n'
        '</div>\n'
        '<main id="main-content" class="viewer-stage" tabindex="-1">\n'
        '  <div class="poster-shell">\n'
        '    <div class="poster-fit-frame">\n'
        '      <div class="poster-scale-box">\n'
        f'        {poster_html}\n'
        '      </div>\n'
        '    </div>\n'
        '    <button type="button" class="mb-zoom-pill" id="mb-zoom-open">Inspect &amp; Zoom ⤢</button>\n'
        '  </div>\n'
        f'  {_render_mobile_signal_index(item)}\n'
        '</main>\n'
        '<footer class="vb-rail">\n'
        '  <div class="vb-rail-hints">Click any bubble, row, or dot to inspect · ←/→ Dates · D Calendar · / Search · T Ontology</div>\n'
        '  <div class="vb-rail-links">\n'
        f'    <a href="{E(ontology_href)}">Ontology Atlas</a>\n'
        f'    <a href="{E(archive_href)}">Archive</a>\n'
        f'    <a href="{E(feed_href)}">RSS</a>\n'
        f'    <a href="{E(privacy_href)}">Privacy</a>\n'
        f'    <a href="{E(REPO_GITHUB_URL)}" target="_blank" rel="noopener noreferrer">GitHub ↗</a>\n'
        '  </div>\n'
        '</footer>\n'
        f"{more_menu_html}"
        f"{hidden_cap}"
        f"{_render_shared_overlays(page_dir=page_dir, out_dir=out_dir, latest_item=latest_item, include_drawer=True)}"
        f'<script id="edition-data" type="application/json">{_safe_inline_json(doc)}</script>\n'
        f'<script id="edition-ontology" type="application/json">{_safe_inline_json(ont_slice)}</script>\n'
        f'<script defer src="{E(js_href)}"></script>\n'
        "</body>\n"
        "</html>\n"
    )


# ---------------------------------------------------------------------------
# 2. SUPPORTING PAGE SHELL (Ontology Atlas, Archive, Year, Month, Privacy, 404)
# ---------------------------------------------------------------------------


def _render_supporting_shell(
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
    home_href = _rel(page_dir, out_dir / "index.html")
    ontology_href = _rel(page_dir, out_dir / "ontology" / "index.html")
    archive_href = _rel(page_dir, out_dir / "archive" / "index.html")
    feed_href = _rel(page_dir, out_dir / "feed.xml")
    sitemap_href = _rel(page_dir, out_dir / "sitemap.xml")
    privacy_href = _rel(page_dir, out_dir / "privacy.html")
    lemma = str(load_config().get("lemma") or "Engineered by JM Carbo-Arnau, distilled by Neon.").strip()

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

    robots_tag = f'<meta name="robots" content="{E(robots_meta)}">\n' if robots_meta else ""
    alt_feed = "" if inline_only else f'<link rel="alternate" type="application/rss+xml" title="AI Trends Daily RSS" href="{E(feed_href)}">\n'

    right_controls = (
        ""
        if inline_only
        else (
            '      <button type="button" class="vb-search-btn" data-open-search aria-label="Search items and clusters">'
            f'<span class="vb-search-left">{SEARCH_ICON_SVG}<span class="vb-search-label">Search items &amp; clusters…</span></span>'
            '<kbd class="vb-kbd">/</kbd></button>'
        )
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
        '<header class="vb-bar">\n'
        '  <div class="vb-inner">\n'
        '    <div class="vb-left">\n'
        f'      <a class="vb-brand" {shell_link("index.html", home_href)}>AI TRENDS DAILY</a>\n'
        '    </div>\n'
        '    <nav class="site-nav" aria-label="Primary">\n'
        f'      <a class="nav-link" {shell_link("index.html", home_href, nav_attr("home"))}>Latest Broadsheet</a>\n'
        f'      <a class="nav-link" {shell_link("ontology/index.html", ontology_href, nav_attr("ontology"))}>Ontology</a>\n'
        f'      <a class="nav-link" {shell_link("archive/index.html", archive_href, nav_attr("archive"))}>Archive</a>\n'
        f'      <a class="nav-link" {shell_link("feed.xml", feed_href)}>RSS</a>\n'
        '    </nav>\n'
        '    <div class="vb-right">\n'
        f'      {right_controls}\n'
        '    </div>\n'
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
        '        <div class="mono-meta">Evolving AI signal ontology · 100% static GitHub Pages</div>\n'
        '      </div>\n'
        '      <div class="footer-links">\n'
        f'        <a {shell_link("index.html", home_href)}>Latest</a>\n'
        f'        <a {shell_link("ontology/index.html", ontology_href)}>Ontology</a>\n'
        f'        <a {shell_link("archive/index.html", archive_href)}>Archive</a>\n'
        f'        <a {shell_link("feed.xml", feed_href)}>RSS</a>\n'
        f'        <a {shell_link("privacy.html", privacy_href)}>Privacy</a>\n'
        f'        <a {shell_link("sitemap.xml", sitemap_href)}>Sitemap</a>\n'
        f'        <a href="{E(REPO_GITHUB_URL)}" target="_blank" rel="noopener noreferrer">GitHub ↗</a>\n'
        '      </div>\n'
        '    </div>\n'
        '  </div>\n'
        '</footer>\n'
        + ("" if inline_only else _render_shared_overlays(page_dir=page_dir, out_dir=out_dir, latest_item=latest_item, include_drawer=False))
        + f"{script_block}\n"
        "</body>\n"
        "</html>\n"
    )


# ---------------------------------------------------------------------------
# 3. STANDALONE 2D ONTOLOGY ATLAS PAGE (/ontology/index.html)
# ---------------------------------------------------------------------------


def _render_ontology_page(
    records: list[dict[str, Any]],
    latest_item: dict[str, Any],
    ontology_payload: dict[str, Any],
    out_dir: Path,
    base_url: str,
) -> str:
    ont_dir = out_dir / "ontology"
    home_href = _rel(ont_dir, out_dir / "index.html")
    counts = ontology_payload.get("counts") or {}

    # Progressive-enhancement static fallback summary (replaced dynamically by JS mount)
    static_concepts: list[str] = []
    for c in (ontology_payload.get("concepts") or [])[:12]:
        static_concepts.append(
            f'<div class="ox-item-btn"><div class="ox-item-top">'
            f'<span class="ox-item-name">{E(c["label"])}</span>'
            f'<span class="st-pill st-{E(c["status"])}">{E(c["status"])}</span>'
            f'</div><div class="ox-item-bot"><span>{c["story_count"]} stories · {c["day_count"]}d</span>'
            f'<span>{E(c["first_seen"])} → {E(c["last_seen"])}</span></div></div>'
        )

    body_html = (
        f'<nav class="breadcrumb" aria-label="Breadcrumb"><a href="{E(home_href)}">Latest Broadsheet</a> / <span aria-current="page">Evolving Ontology</span></nav>\n'
        '<h1 class="page-title">Evolving AI Ontology Atlas</h1>\n'
        f'<p class="page-deck">Automatically inferred across {_plural(len(records), "edition")} ({E(records[0]["date"])} → {E(records[-1]["date"])}): '
        f'{counts.get("domains", 6)} domains, {counts.get("concepts", 0)} concepts ({counts.get("emergent_concepts", 0)} auto-evolved), '
        f'{counts.get("clusters", 0)} multi-day story clusters, and {counts.get("entities", 0)} tracked entities. Click any signal to jump directly to its interactive broadsheet.</p>\n'
        '<section class="ox-standalone" id="ox-standalone" aria-label="Interactive 2D ontology explorer">\n'
        '  <div class="ox-head">\n'
        '    <div class="ox-controls">\n'
        '      <div class="ox-tabs" role="tablist" aria-label="Ontology view">\n'
        '        <button type="button" class="sp-tab" role="tab" data-ox-tab="concepts" aria-selected="true">Concepts</button>\n'
        '        <button type="button" class="sp-tab" role="tab" data-ox-tab="clusters" aria-selected="false">Story Clusters</button>\n'
        '        <button type="button" class="sp-tab" role="tab" data-ox-tab="entities" aria-selected="false">Entities</button>\n'
        '        <button type="button" class="sp-tab" role="tab" data-ox-tab="matrix" aria-selected="false">Evolution Matrix</button>\n'
        '      </div>\n'
        '      <input class="ox-filter-input" type="search" data-ox-filter placeholder="Filter ontology…" aria-label="Filter ontology">\n'
        '    </div>\n'
        '    <div class="ox-facets">\n'
        '      <div class="ox-facet-group" data-ox-domains role="group" aria-label="Filter by domain"></div>\n'
        '      <div class="ox-facet-group" data-ox-statuses role="group" aria-label="Filter by lifecycle"></div>\n'
        '    </div>\n'
        '  </div>\n'
        '  <div class="ox-body" data-ox-body>\n'
        f'    <div class="ox-master" data-ox-master>{"".join(static_concepts)}</div>\n'
        '    <div class="ox-detail" data-ox-detail><p class="mono-meta">Loading interactive ontology…</p></div>\n'
        '  </div>\n'
        '</section>\n'
    )

    og_img = f"{base_url}/editions/{latest_item['year']:04d}/{latest_item['month']:02d}/{latest_item['day']:02d}/edition.png"
    canonical = f"{base_url}/ontology/"
    return _render_supporting_shell(
        page_dir=ont_dir,
        out_dir=out_dir,
        base_url=base_url,
        title="AI Trends Daily — Evolving Ontology Atlas",
        description=f"Browse {counts.get('concepts', 0)} evolving AI concepts and {counts.get('clusters', 0)} multi-day story clusters across {len(records)} editions.",
        canonical_url=canonical,
        og_type="website",
        og_image_url=og_img,
        og_image_alt="AI Trends Daily evolving ontology atlas",
        json_ld={
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": "AI Trends Daily — Evolving Ontology Atlas",
            "url": canonical,
            "description": f"Evolving ontology covering {len(records)} daily AI editions.",
        },
        latest_item=latest_item,
        active_nav="ontology",
        body_html=body_html,
    )


# ---------------------------------------------------------------------------
# 4. PULSE TRAJECTORY, YEAR, MONTH, ARCHIVE, PRIVACY, 404, RSS, SITEMAP
# ---------------------------------------------------------------------------


def _render_pulse_trajectory(
    items: list[dict[str, Any]],
    from_dir: Path,
    out_dir: Path,
    title: str,
    subtitle: str,
) -> str:
    if not items:
        return ""
    ordered = sorted(items, key=lambda r: r["date"])
    pulses = [int(r["doc"]["masthead"]["pulse_index"]) for r in ordered]
    min_p, max_p = min(pulses), max(pulses)
    avg_p = round(sum(pulses) / len(pulses))
    y_min = 0 if min_p < 40 else (40 if min_p < 55 else 55)
    y_max = 100
    w, h = 760.0, 210.0
    left, right, top, bottom = 44.0, 20.0, 16.0, 32.0
    plot_w, plot_h = w - left - right, h - top - bottom

    def to_y(val: float) -> float:
        return round(top + (1.0 - (val - y_min) / max(1.0, float(y_max - y_min))) * plot_h, 1)

    grid_svg: list[str] = []
    for val in (40, 55, 70, 85, 100):
        if val < y_min:
            continue
        gy = to_y(val)
        stroke = "#9E1F28" if val == 85 else "#DFD6C5"
        dash = ' stroke-dasharray="4 4"' if val < 100 else ""
        grid_svg.append(f'<line x1="{left}" y1="{gy}" x2="{w - right}" y2="{gy}" stroke="{stroke}" stroke-width="1"{dash}/>')
        grid_svg.append(
            f'<text x="{left - 6}" y="{gy + 4}" text-anchor="end" font-family="SF Mono,ui-monospace,monospace" font-size="12" fill="#585148">{val}</text>'
        )

    coords: list[tuple[float, float, dict[str, Any]]] = []
    n = len(ordered)
    for idx, item in enumerate(ordered):
        px = round(left + (plot_w / 2.0 if n == 1 else (idx / (n - 1)) * plot_w), 1)
        py = to_y(int(item["doc"]["masthead"]["pulse_index"]))
        coords.append((px, py, item))

    poly_pts = " ".join(f"{px},{py}" for px, py, _ in coords)
    base_y = to_y(y_min)
    path_svg = (
        f'<polygon points="{coords[0][0]},{base_y} {poly_pts} {coords[-1][0]},{base_y}" fill="#F5E2E4" opacity="0.55"/>'
        f'<polyline points="{poly_pts}" fill="none" stroke="#9E1F28" stroke-width="2.2" stroke-linejoin="round"/>'
        if n >= 2
        else ""
    )

    pts_svg: list[str] = []
    for px, py, item in coords:
        doc = item["doc"]
        mh = doc["masthead"]
        hero = sorted(doc["trends"], key=lambda t: int(t["rank"]))[0]
        ed_num = int(doc.get("edition_number", 1))
        href = _rel(from_dir, _edition_site_dir(out_dir, item) / "index.html")
        dot_fill = "#B8292F" if mh["pulse_band"] == "SEISMIC" else "#181715"
        aria = f"Ed. #{ed_num:03d} {item['date']} Pulse {mh['pulse_index']}: {hero['headline']}"
        pts_svg.append(
            f'<a href="{E(href)}" data-pulse-point data-date="{E(item["date"])}" data-ed="{ed_num:03d}" '
            f'data-pulse="{int(mh["pulse_index"])}" data-band="{E(mh["pulse_band"])}" '
            f'data-mood="{E(mh["mood_label"])}" data-headline="{E(hero["headline"])}" aria-label="{E(aria)}">'
            f'<title>{E(aria)}</title>'
            f'<circle cx="{px}" cy="{py}" r="14" fill="transparent"/>'
            f'<circle cx="{px}" cy="{py}" r="4.5" fill="{dot_fill}" stroke="#FAF7F2" stroke-width="1.5"/></a>'
        )

    latest = ordered[-1]
    lmh = latest["doc"]["masthead"]
    lhero = sorted(latest["doc"]["trends"], key=lambda t: int(t["rank"]))[0]
    return (
        '<section class="section-block" aria-labelledby="pulse-traj-heading">\n'
        '  <div class="section-head">\n'
        f'    <h2 class="section-title" id="pulse-traj-heading">{E(title)}</h2>\n'
        f'    <span class="mono-meta">{E(subtitle)} · Min {min_p} · Avg {avg_p} · Peak {max_p}</span>\n'
        '  </div>\n'
        '  <div class="pulse-chart-card" data-pulse-chart>\n'
        '    <div class="pulse-readout-bar" data-pulse-readout>'
        f'<strong>Ed. #{int(latest["doc"].get("edition_number", 1)):03d} · {E(latest["date"])} · Pulse {int(lmh["pulse_index"])}/100 ({E(lmh["pulse_band"])})</strong>'
        f'<span> · {E(lmh["mood_label"])} — {E(lhero["headline"])}</span></div>\n'
        f'    <svg class="pulse-chart-svg" viewBox="0 0 {int(w)} {int(h)}" role="img" aria-label="{E(title)}">'
        f'{"".join(grid_svg)}{path_svg}{"".join(pts_svg)}</svg>\n'
        '  </div>\n'
        '</section>\n'
    )


def _group_month_by_week(month_items: list[dict[str, Any]]) -> list[tuple[int, list[dict[str, Any]]]]:
    by_wk: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for item in month_items:
        by_wk[item["iso_week"]].append(item)
    groups = [(wk, sorted(items, key=lambda r: r["date"], reverse=True)) for wk, items in by_wk.items()]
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
    prev_href = _rel(month_dir, out_dir / "editions" / f"{prev_ym[0]:04d}" / f"{prev_ym[1]:02d}" / "index.html") if prev_ym else ""
    next_href = _rel(month_dir, out_dir / "editions" / f"{next_ym[0]:04d}" / f"{next_ym[1]:02d}" / "index.html") if next_ym else ""

    extra_head = ""
    if prev_href:
        extra_head += f'<link rel="prev" href="{E(prev_href)}">\n'
    if next_href:
        extra_head += f'<link rel="next" href="{E(next_href)}">\n'

    p_el = f'<a class="pager-link" href="{E(prev_href)}" data-pager="prev">← {E(calendar.month_name[prev_ym[1]])} {prev_ym[0]}</a>' if prev_ym else '<span class="pager-muted">← Earliest Month</span>'
    n_el = f'<a class="pager-link" href="{E(next_href)}" data-pager="next">{E(calendar.month_name[next_ym[1]])} {next_ym[0]} →</a>' if next_ym else '<span class="pager-muted">Latest Month →</span>'
    pager = (
        f'<nav class="pager-bar" aria-label="Month navigation">{p_el}'
        f'<div class="pager-center"><a class="pager-link" href="{E(year_href)}">{year} Overview</a>'
        f'<a class="pager-link" href="{E(archive_href)}">Archive</a></div>{n_el}</nav>'
    )

    week_sections: list[str] = []
    for wk, wk_items in week_groups:
        dates = sorted(r["date_obj"] for r in wk_items)
        span = _fmt_month_day(dates[0]) if dates[0] == dates[-1] else f"{_fmt_month_day(dates[0])} – {_fmt_month_day(dates[-1])}"
        cards: list[str] = []
        for r in wk_items:
            dd = f"{r['day']:02d}"
            doc = r["doc"]
            mh = doc["masthead"]
            ed_num = int(doc.get("edition_number", 1))
            hero = sorted(doc["trends"], key=lambda t: int(t["rank"]))[0]
            day_href = f"{dd}/index.html"
            ed_thumb = _preview_img_path(out_dir, month_dir, r, "edition")
            is_s = mh["pulse_band"] == "SEISMIC"
            cards.append(
                f'<article class="archive-card">\n'
                f'  <div><div class="kicker-row"><span class="mono-meta">{E(r["date"])} · Ed. #{ed_num:03d}</span>'
                f'<span class="pill" style="background:{"#F5E2E4" if is_s else "#F2ECE0"};color:{"#9E1F28" if is_s else "#181715"}">Pulse {int(mh["pulse_index"])}</span></div>'
                f'<h3 class="archive-card-title"><a href="{E(day_href)}">{E(hero["headline"])}</a></h3>'
                f'<p class="card-tagline">{E(str(hero.get("why_it_matters") or ""))}</p></div>\n'
                f'  <a href="{E(day_href)}" class="thumb-trigger"><img src="{E(ed_thumb)}" alt="Broadsheet for {E(r["date"])}" loading="lazy" width="480" height="270"></a>\n'
                f'  <div class="graphic-card-actions"><a class="inline-action-link" href="{E(day_href)}">Open Interactive Broadsheet →</a></div>\n'
                f'</article>'
            )
        week_sections.append(
            f'<section class="section-block" aria-labelledby="wk-{wk:02d}">'
            f'<h2 class="section-title" id="wk-{wk:02d}">Week {wk:02d} ({E(span)}) — {_plural(len(wk_items), "edition")}</h2>'
            f'<div class="card-grid-3" style="margin-top:12px">{"".join(cards)}</div></section>'
        )

    body_html = (
        f'<nav class="breadcrumb" aria-label="Breadcrumb"><a href="{E(home_href)}">Latest</a> / <a href="{E(year_href)}">{year}</a> / <span aria-current="page">{E(month_name)} {year}</span></nav>\n'
        f'{pager}\n'
        f'<h1 class="page-title">{E(month_name)} {year} Editions</h1>\n'
        f'<p class="page-deck">{_plural(len(ordered), "daily edition")} ({E(ordered[0]["date"])} → {E(ordered[-1]["date"])}) · Avg Pulse {avg_p}/100 · Peak {int(peak["doc"]["masthead"]["pulse_index"])}/100.</p>\n'
        f'{"".join(week_sections)}\n'
        f'{pager}\n'
    )

    newest = ordered[-1]
    return _render_supporting_shell(
        page_dir=month_dir,
        out_dir=out_dir,
        base_url=base_url,
        title=f"AI Trends Daily — {month_name} {year} Gallery",
        description=f"{month_name} {year} archive ({len(ordered)} editions, avg Pulse {avg_p}/100).",
        canonical_url=f"{base_url}/editions/{year:04d}/{month:02d}/",
        og_type="website",
        og_image_url=f"{base_url}/editions/{year:04d}/{month:02d}/{newest['day']:02d}/edition.png",
        og_image_alt=f"AI Trends Daily broadsheet gallery for {month_name} {year}",
        json_ld={"@context": "https://schema.org", "@type": "CollectionPage", "name": f"AI Trends Daily — {month_name} {year}", "url": f"{base_url}/editions/{year:04d}/{month:02d}/"},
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
        m_href = f"{m:02d}/index.html"
        m_thumb = _preview_img_path(out_dir, year_dir, m_items[-1], "edition")
        month_cards.append(
            f'<article class="archive-card"><div><div class="kicker-row"><span class="kicker">{E(m_name)} {year}</span>'
            f'<span class="mono-meta">{_plural(len(m_items), "edition")}</span></div>'
            f'<h3 class="archive-card-title"><a href="{E(m_href)}">{E(m_name)} {year}</a></h3>'
            f'<p class="card-tagline">{E(m_items[0]["date"])} → {E(m_items[-1]["date"])} · Avg Pulse {m_avg}/100</p></div>'
            f'<a href="{E(m_href)}" class="thumb-trigger"><img src="{E(m_thumb)}" alt="{E(m_name)} {year} latest broadsheet" loading="lazy" width="480" height="270"></a>'
            f'<div class="graphic-card-actions"><a class="inline-action-link" href="{E(m_href)}">Open {E(m_name)} →</a></div></article>'
        )

    pulse_section = _render_pulse_trajectory(
        ordered, from_dir=year_dir, out_dir=out_dir, title=f"{year} Pulse Trajectory", subtitle=f"{_plural(len(ordered), 'edition')}"
    )
    body_html = (
        f'<nav class="breadcrumb" aria-label="Breadcrumb"><a href="{E(home_href)}">Latest</a> / <span aria-current="page">{year}</span></nav>\n'
        f'<h1 class="page-title">{year} AI Trends Archive</h1>\n'
        f'<p class="page-deck">{_plural(len(ordered), "daily edition")} spanning {E(ordered[0]["date"])} to {E(ordered[-1]["date"])}.</p>\n'
        '<div class="stats-strip">\n'
        f'  <div class="stat-box"><div class="stat-label">Editions</div><div class="stat-value">{len(ordered)}</div></div>\n'
        f'  <div class="stat-box"><div class="stat-label">Months</div><div class="stat-value">{len(by_month)}</div></div>\n'
        f'  <div class="stat-box"><div class="stat-label">Average Pulse</div><div class="stat-value">{avg_p}/100</div></div>\n'
        f'  <div class="stat-box"><div class="stat-label">Peak Day</div><div class="stat-value" style="font-size:17px">{E(peak["date"])} ({int(peak["doc"]["masthead"]["pulse_index"])})</div></div>\n'
        '</div>\n'
        f'{pulse_section}\n'
        '<section class="section-block" aria-labelledby="year-months-heading">\n'
        f'  <div class="section-head"><h2 class="section-title" id="year-months-heading">Monthly Galleries ({year})</h2>'
        f'  <a class="inline-action-link" href="{E(archive_href)}">Search Full Archive →</a></div>\n'
        f'  <div class="archive-auto-grid">{"".join(month_cards)}</div>\n'
        '</section>\n'
    )
    newest = ordered[-1]
    return _render_supporting_shell(
        page_dir=year_dir,
        out_dir=out_dir,
        base_url=base_url,
        title=f"AI Trends Daily — {year} Archive",
        description=f"{year} AI Trends Daily archive ({len(ordered)} editions).",
        canonical_url=f"{base_url}/editions/{year:04d}/",
        og_type="website",
        og_image_url=f"{base_url}/editions/{year:04d}/{newest['month']:02d}/{newest['day']:02d}/edition.png",
        og_image_alt=f"AI Trends Daily {year} archive",
        json_ld={"@context": "https://schema.org", "@type": "CollectionPage", "name": f"AI Trends Daily — {year} Archive", "url": f"{base_url}/editions/{year:04d}/"},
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
        radar_titles = [str(rad.get("title") or rad.get("big_figure") or "") for rad in (doc.get("radar") or [])]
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
    ontology_href = _rel(archive_dir, out_dir / "ontology" / "index.html")

    pillar_btns = ['<button type="button" class="filter-pill" data-archive-pillar="all" aria-pressed="true">All Pillars</button>']
    for pid in PILLAR_ORDER:
        c = CAT_COLORS[pid]
        pillar_btns.append(
            f'<button type="button" class="filter-pill" data-archive-pillar="{E(pid)}" aria-pressed="false">'
            f'{cat_glyph_svg(pid, size=12, color=c["ink"])} {E(PILLAR_LABELS[pid])}</button>'
        )

    band_btns = ['<button type="button" class="filter-pill" data-archive-band="all" aria-pressed="true">All Bands</button>']
    for band in reversed(PULSE_BANDS):
        band_btns.append(f'<button type="button" class="filter-pill" data-archive-band="{E(band)}" aria-pressed="false">{E(band)}</button>')

    baseline_cards: list[str] = []
    for r in reversed(records):
        doc = r["doc"]
        mh = doc["masthead"]
        ed_num = int(doc.get("edition_number", 1))
        hero = sorted(doc["trends"], key=lambda t: int(t["rank"]))[0]
        ed_site = _edition_site_dir(out_dir, r)
        day_href = _rel(archive_dir, ed_site / "index.html")
        ed_thumb = _preview_img_path(out_dir, archive_dir, r, "edition")
        is_s = mh["pulse_band"] == "SEISMIC"
        baseline_cards.append(
            f'<article class="archive-card">'
            f'<div><div class="kicker-row"><span class="mono-meta">{E(r["date"])} · Ed. #{ed_num:03d}</span>'
            f'<span class="pill" style="background:{"#F5E2E4" if is_s else "#F2ECE0"};color:{"#9E1F28" if is_s else "#181715"}">Pulse {int(mh["pulse_index"])} · {E(mh["pulse_band"])}</span></div>'
            f'<h2 class="archive-card-title"><a href="{E(day_href)}">{E(hero["headline"])}</a></h2>'
            f'<p class="card-tagline">{E(str(hero.get("why_it_matters") or ""))}</p></div>'
            f'<a href="{E(day_href)}" class="thumb-trigger"><img src="{E(ed_thumb)}" alt="Broadsheet for {E(r["date"])}" loading="lazy" width="480" height="270"></a>'
            f'<div class="graphic-card-actions"><a class="inline-action-link" href="{E(day_href)}">Open Interactive Edition →</a></div>'
            f'</article>'
        )

    body_html = (
        f'<nav class="breadcrumb" aria-label="Breadcrumb"><a href="{E(home_href)}">Latest Broadsheet</a> / <span aria-current="page">Archive</span></nav>\n'
        '<div class="section-head">\n'
        '  <div><h1 class="page-title">Edition Archive</h1>'
        f'  <p class="page-deck">All {_plural(len(records), "daily edition")} ({E(records[0]["date"])} → {E(records[-1]["date"])}). Press <code>/</code> anywhere to search individual items &amp; clusters, or browse the <a href="{E(ontology_href)}">Evolving Ontology</a>.</p></div>\n'
        '</div>\n'
        '<section class="search-controls" data-archive-app data-index-url="search-index.json" aria-label="Filter editions">\n'
        '  <div class="search-row">\n'
        '    <div class="field-group"><label class="field-label" for="archive-search">Filter editions by keyword or date</label>'
        '    <input class="text-input" type="search" id="archive-search" placeholder="e.g. DeepMind, Qwen, MCP, 2026-12…"></div>\n'
        '    <div class="field-group"><label class="field-label" for="archive-sort">Sort</label>'
        '    <select class="select-input" id="archive-sort"><option value="newest">Newest First</option><option value="oldest">Oldest First</option><option value="pulse-desc">Highest Pulse</option><option value="pulse-asc">Lowest Pulse</option></select></div>\n'
        '    <button type="button" id="archive-reset" class="btn">Reset</button>\n'
        '  </div>\n'
        f'  <div class="filter-bar" role="group" aria-label="Filter by pillar">{"".join(pillar_btns)}</div>\n'
        f'  <div class="filter-bar" role="group" aria-label="Filter by pulse band">{"".join(band_btns)}</div>\n'
        f'  <p class="mono-meta" id="archive-status" aria-live="polite">Showing {len(records)} of {len(records)} editions</p>\n'
        '</section>\n'
        f'<section aria-label="Edition results"><div id="archive-results" class="card-grid-3">{"".join(baseline_cards)}</div></section>\n'
    )

    og_img = f"{base_url}/editions/{latest_item['year']:04d}/{latest_item['month']:02d}/{latest_item['day']:02d}/edition.png"
    return _render_supporting_shell(
        page_dir=archive_dir,
        out_dir=out_dir,
        base_url=base_url,
        title="AI Trends Daily — Archive & Search",
        description=f"Searchable archive of {len(records)} AI Trends Daily editions.",
        canonical_url=f"{base_url}/archive/",
        og_type="website",
        og_image_url=og_img,
        og_image_alt="AI Trends Daily archive preview",
        json_ld={"@context": "https://schema.org", "@type": "CollectionPage", "name": "AI Trends Daily — Archive", "url": f"{base_url}/archive/"},
        latest_item=latest_item,
        active_nav="archive",
        body_html=body_html,
    )


def _render_privacy_page(latest_item: dict[str, Any], out_dir: Path, base_url: str) -> str:
    contact = "jmcarbo@gmail.com"
    body_html = (
        '<section class="hero-panel" aria-labelledby="privacy-title">\n'
        '  <div class="kicker">LEGAL · PRIVACY</div>\n'
        '  <h1 class="page-title" id="privacy-title">Privacy policy</h1>\n'
        '  <p class="page-deck">Last updated 4 December 2026. This policy covers the AI Trends Daily website and the LinkedIn publishing integration that shares each edition to the author’s LinkedIn profile.</p>\n'
        '</section>\n'
        '<section class="section-block" aria-label="Privacy details">\n'
        '  <h2>What this site collects</h2>\n'
        '  <p>The published site is static. It sets no advertising or analytics cookies, runs no third-party trackers, and stores nothing in your browser beyond what your browser keeps for any web page.</p>\n'
        '  <h2>LinkedIn publishing integration</h2>\n'
        '  <p>AI Trends Daily uses LinkedIn’s official OAuth 2.0 and Posts API to publish editions to the author’s own profile. The integration requests <code>openid</code>, <code>profile</code>, and <code>w_member_social</code>.</p>\n'
        '  <h2>Contact</h2>\n'
        f'  <p>Questions or deletion requests: <a href="mailto:{E(contact)}">{E(contact)}</a>.</p>\n'
        '</section>\n'
    )
    return _render_supporting_shell(
        page_dir=out_dir,
        out_dir=out_dir,
        base_url=base_url,
        title="AI Trends Daily — Privacy policy",
        description="Privacy policy for the AI Trends Daily website and its LinkedIn publishing integration.",
        canonical_url=f"{base_url}/privacy.html",
        og_type="website",
        og_image_url=f"{base_url}/editions/{latest_item['year']:04d}/{latest_item['month']:02d}/{latest_item['day']:02d}/edition.png",
        og_image_alt="AI Trends Daily privacy policy",
        json_ld={"@context": "https://schema.org", "@type": "WebPage", "name": "AI Trends Daily — Privacy policy", "url": f"{base_url}/privacy.html"},
        latest_item=latest_item,
        active_nav="",
        body_html=body_html,
    )


def _render_404_page(latest_item: dict[str, Any], out_dir: Path, base_url: str, site_css: str) -> str:
    parsed = urlparse(base_url)
    base_path = parsed.path.rstrip("/")
    lat_rel = f"editions/{latest_item['year']:04d}/{latest_item['month']:02d}/{latest_item['day']:02d}/index.html"
    body_html = (
        '<section class="hero-panel" aria-labelledby="notfound-title">\n'
        '  <div class="kicker">HTTP 404 · PAGE NOT FOUND</div>\n'
        '  <h1 class="page-title" id="notfound-title">This briefing route could not be found.</h1>\n'
        '  <p class="page-deck">Jump back to the Latest Broadsheet, Evolving Ontology Atlas, or Edition Archive below.</p>\n'
        '  <div class="btn-row">\n'
        f'    <a class="btn btn-primary" data-404-target="index.html" href="{E(base_url + "/index.html")}">Latest Broadsheet →</a>\n'
        f'    <a class="btn" data-404-target="ontology/index.html" href="{E(base_url + "/ontology/index.html")}">Ontology Atlas</a>\n'
        f'    <a class="btn" data-404-target="archive/index.html" href="{E(base_url + "/archive/index.html")}">Archive</a>\n'
        f'    <a class="btn btn-accent" data-404-target="{E(lat_rel)}" href="{E(base_url + "/" + lat_rel)}">Edition {E(latest_item["date"])}</a>\n'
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
    return _render_supporting_shell(
        page_dir=out_dir,
        out_dir=out_dir,
        base_url=base_url,
        title="Page Not Found — AI Trends Daily",
        description="Requested page could not be found on AI Trends Daily.",
        canonical_url=f"{base_url}/404.html",
        og_type="website",
        og_image_url=f"{base_url}/editions/{latest_item['year']:04d}/{latest_item['month']:02d}/{latest_item['day']:02d}/edition.png",
        og_image_alt="AI Trends Daily broadsheet preview",
        json_ld={"@context": "https://schema.org", "@type": "WebPage", "name": "Page Not Found — AI Trends Daily", "url": f"{base_url}/404.html"},
        latest_item=latest_item,
        active_nav="",
        body_html=body_html,
        inline_only=True,
        inline_css=site_css,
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
            f"{html.escape(str(mh['mood_label']))} — {html.escape(str(mh['tagline']))}</p><ul>{li_items}</ul>"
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
        (f"{base_url}/ontology/", latest_date),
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


# ---------------------------------------------------------------------------
# Standalone edition.html Patcher (preserved for backward compatibility)
# ---------------------------------------------------------------------------

INTERACTIVE_PATCH_CSS = """\
html, body { overflow-x: clip; }
.skip-link {
  position: absolute; left: -9999px; top: 8px; z-index: 200;
  background: #181715; color: #FFFDF9; padding: 10px 16px; min-height: 44px;
  display: inline-flex; align-items: center; font-family: var(--font-mono);
  font-size: 13px; font-weight: 700; text-decoration: none;
}
.skip-link:focus, .skip-link:focus-visible { left: 12px; }
a:focus-visible, button:focus-visible, [tabindex="0"]:focus-visible, .drawer-close:focus-visible {
  outline: 2.5px solid #9E1F28; outline-offset: 2px;
}
.stage-wrap { padding: 14px; }
.interactive-bar { width: 100%; max-width: min(1200px, 100%); flex-wrap: wrap; gap: 8px 14px; }
.interactive-nav { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.interactive-nav a { display: inline-flex; align-items: center; justify-content: center; min-height: 44px; min-width: 44px; padding: 6px 12px; }
#drawer-close { min-height: 44px; min-width: 44px; display: inline-flex; align-items: center; justify-content: center; padding: 8px 14px; }
.poster-fit-frame { overflow: hidden; margin: 0 auto; max-width: 100%; }
.poster-scale-box { width: 1920px !important; height: 1080px !important; transform-origin: top left !important; }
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
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); el.click(); }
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
      }
    }, true);
    var observer = new MutationObserver(function () {
      var isOpen = drawer.classList.contains('open');
      if (isOpen && !wasOpen) { wasOpen = true; drawerClose.focus(); }
      else if (!isOpen && wasOpen) {
        wasOpen = false;
        if (lastTrigger && typeof lastTrigger.focus === 'function') lastTrigger.focus();
        lastTrigger = null;
      }
    });
    observer.observe(drawer, { attributes: true, attributeFilter: ['class'] });
  }
})();
"""


def _patch_interactive_edition_html(raw_html: str) -> str:
    out = raw_html
    head_inject = f'<link rel="icon" type="image/svg+xml" href="{FAVICON_DATA_URI}">\n<style>{INTERACTIVE_PATCH_CSS}</style>\n</head>'
    out = out.replace("</head>", head_inject, 1)
    out = out.replace("<body>", '<body>\n<a class="skip-link" href="#poster">Skip to broadsheet</a>', 1)
    out = out.replace('<main class="poster" id="poster">', '<main class="poster" id="poster" tabindex="-1">', 1)
    out = ARCHIVE_LINK_SPAN_RE.sub(
        '<nav class="interactive-nav" aria-label="Interactive Broadsheet Navigation">'
        '<a href="index.html">← Day Viewer</a>'
        '<a href="../../../../index.html">Home</a>'
        '<a href="../../../../ontology/index.html">Ontology</a>'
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


# ---------------------------------------------------------------------------
# Main Site Builder
# ---------------------------------------------------------------------------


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
    site_css = _read_static_asset("site.css")
    site_js = _read_static_asset("site.js")
    (assets_dir / "site.css").write_text(site_css, encoding="utf-8")
    (assets_dir / "site.js").write_text(site_js, encoding="utf-8")

    # Infer & write evolving ontology + item search index
    ontology_payload, items_payload = write_ontology_artifacts(records, out_dir=out_dir)

    # Copy day edition assets first so thumbnail/PNG/caption checks see exact files
    for item in records:
        _copy_edition_assets(item, _edition_site_dir(out_dir, item))

    latest_item = records[-1]

    # Build lean single-viewport day viewer pages
    for idx, item in enumerate(records):
        prev_item = records[idx - 1] if idx > 0 else None
        next_item = records[idx + 1] if idx + 1 < len(records) else None
        day_dir = _edition_site_dir(out_dir, item)
        day_html = _render_viewer_page(
            item=item,
            prev_item=prev_item,
            next_item=next_item,
            latest_item=latest_item,
            page_dir=day_dir,
            out_dir=out_dir,
            base_url=eff_base,
            is_front_page=False,
            ontology_payload=ontology_payload,
            items_payload=items_payload,
        )
        (day_dir / "index.html").write_text(day_html, encoding="utf-8")

    # Front page (/) — same lean single-viewport interactive broadsheet for latest edition
    front_prev = records[-2] if len(records) >= 2 else None
    (out_dir / "index.html").write_text(
        _render_viewer_page(
            item=latest_item,
            prev_item=front_prev,
            next_item=None,
            latest_item=latest_item,
            page_dir=out_dir,
            out_dir=out_dir,
            base_url=eff_base,
            is_front_page=True,
            ontology_payload=ontology_payload,
            items_payload=items_payload,
        ),
        encoding="utf-8",
    )

    # Standalone 2D Ontology Atlas page (/ontology/index.html)
    ont_dir = out_dir / "ontology"
    ont_dir.mkdir(parents=True, exist_ok=True)
    (ont_dir / "index.html").write_text(
        _render_ontology_page(records, latest_item, ontology_payload, out_dir, eff_base),
        encoding="utf-8",
    )

    # Year & Month archive galleries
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

    sorted_yms = sorted(by_ym.keys())
    for idx, ym in enumerate(sorted_yms):
        prev_ym = sorted_yms[idx - 1] if idx > 0 else None
        next_ym = sorted_yms[idx + 1] if idx + 1 < len(sorted_yms) else None
        y, m = ym
        month_dir = out_dir / "editions" / f"{y:04d}" / f"{m:02d}"
        month_dir.mkdir(parents=True, exist_ok=True)
        (month_dir / "index.html").write_text(
            _render_month_page(y, m, by_ym[ym], prev_ym, next_ym, iso_week_months, latest_item, out_dir, eff_base),
            encoding="utf-8",
        )

    sorted_years = sorted(by_year.keys())
    for y in sorted_years:
        year_dir = out_dir / "editions" / f"{y:04d}"
        year_dir.mkdir(parents=True, exist_ok=True)
        (year_dir / "index.html").write_text(
            _render_year_page(y, by_year[y], latest_item, out_dir, eff_base),
            encoding="utf-8",
        )

    # Archive & backward-compatible search-index.json
    archive_dir = out_dir / "archive"
    archive_dir.mkdir(parents=True, exist_ok=True)
    search_index = _build_search_index(records)
    (archive_dir / "search-index.json").write_text(
        json.dumps(search_index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    (archive_dir / "index.html").write_text(
        _render_archive_page(records, latest_item, out_dir, eff_base), encoding="utf-8"
    )

    # 404, Privacy, RSS, Sitemap, Robots
    (out_dir / "404.html").write_text(
        _render_404_page(latest_item, out_dir, eff_base, site_css), encoding="utf-8"
    )
    (out_dir / "privacy.html").write_text(
        _render_privacy_page(latest_item, out_dir, eff_base), encoding="utf-8"
    )
    (out_dir / "feed.xml").write_text(_render_feed_xml(records, eff_base), encoding="utf-8")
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
        "concepts": int((ontology_payload.get("counts") or {}).get("concepts", 0)),
        "clusters": int((ontology_payload.get("counts") or {}).get("clusters", 0)),
        "html_pages": 5 + len(records) + len(sorted_yms) + len(sorted_years),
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
        f"years={stats['years']} months={stats['months']} days={stats['days']} "
        f"concepts={stats['concepts']} clusters={stats['clusters']} pages={stats['html_pages']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
