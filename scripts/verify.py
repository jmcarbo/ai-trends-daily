#!/usr/bin/env python3
"""Deterministic 7-Gate QA Verifier (G1–G7) for ai-trends-daily editions.

Zero third-party Python imaging packages required:
  - Reads PNG IHDR dimensions directly via stdlib struct
  - Validates edition.json schema, copy budgets, provenance, HTTPS links, and HTML CSP
  - Runs one fast headless Playwright Chromium pass to verify exact 1920x1080 bounds,
    zero text overflow/clipping, zero SVG bubble/label collisions, .export-png purity,
    and PNG pixel whitespace floor via in-page <canvas> getImageData().

Outputs:
  <RUN>/qa-report.json
  Stdout: GATE lines, COVERAGE line, and VERIFY: PASS | FAIL
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import struct
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from common import (  # noqa: E402
    FAMILIES,
    MOOD_LABELS,
    PILLAR_ORDER,
    PULSE_BANDS,
    RADAR_SLOTS,
    STAGES,
    edition_dir,
    is_safe_https_url,
    run_dir_for_date,
    word_count,
    write_json,
)

EMOJI_RE = re.compile(
    "[\U0001F300-\U0001F9FF\U0001FA00-\U0001FAFF\u2600-\u26FF\u2700-\u27BF]"
)
EXTERNAL_CDN_RE = re.compile(
    r"<(?:link|script|img)\b[^>]*(?:href|src)\s*=\s*['\"]https?://",
    re.IGNORECASE,
)


def read_png_dimensions(png_path: Path) -> tuple[int, int] | None:
    if not png_path.is_file():
        return None
    data = png_path.read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    w, h = struct.unpack(">II", data[16:24])
    return int(w), int(h)


def check_g4_schema_and_budgets(edition: dict[str, Any]) -> tuple[bool, list[str], dict[str, Any]]:
    errs: list[str] = []
    if edition.get("schema_version") != "1.0":
        errs.append(f"schema_version must be '1.0', got {edition.get('schema_version')!r}")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", str(edition.get("edition_date", ""))):
        errs.append("edition_date must be YYYY-MM-DD")

    mh = edition.get("masthead") or {}
    if mh.get("title") != "AI TRENDS DAILY":
        errs.append("masthead.title must be 'AI TRENDS DAILY'")
    if mh.get("kicker") != "DAILY SIGNAL BRIEFING":
        errs.append("masthead.kicker must be 'DAILY SIGNAL BRIEFING'")
    if mh.get("mood_label") not in MOOD_LABELS:
        errs.append(f"masthead.mood_label invalid: {mh.get('mood_label')!r}")
    if mh.get("pulse_band") not in PULSE_BANDS:
        errs.append(f"masthead.pulse_band invalid: {mh.get('pulse_band')!r}")
    if len(str(mh.get("tagline", ""))) > 78 or word_count(mh.get("tagline", "")) > 12:
        errs.append(f"masthead.tagline exceeds 78 chars / 12 words: {mh.get('tagline')!r}")
    if len(str(mh.get("pulse_delta_label", ""))) > 36:
        errs.append(f"masthead.pulse_delta_label exceeds 36 chars")

    pillars = edition.get("pillars") or []
    if len(pillars) != 5 or [p.get("id") for p in pillars] != list(PILLAR_ORDER):
        errs.append("pillars must have exactly 5 entries in canonical order")
    else:
        pct_sum = sum(int(p.get("share_pct", 0)) for p in pillars)
        if pct_sum != 100:
            errs.append(f"pillars share_pct sum must equal 100, got {pct_sum}")

    trends = edition.get("trends") or []
    if not (5 <= len(trends) <= 7):
        errs.append(f"trends length must be 5..7, got {len(trends)}")

    seen_ids: set[str] = set()
    prev_heat = 101
    visible_texts: list[str] = [
        str(mh.get("title", "")),
        str(mh.get("kicker", "")),
        str(mh.get("mood_label", "")),
        str(mh.get("tagline", "")),
        str(mh.get("pulse_band", "")),
        str(mh.get("pulse_delta_label", "")),
    ]

    for idx, t in enumerate(trends, start=1):
        tid = str(t.get("id", ""))
        if not tid or tid in seen_ids:
            errs.append(f"trend #{idx} missing or duplicate id: {tid!r}")
        seen_ids.add(tid)
        if int(t.get("rank", -1)) != idx:
            errs.append(f"trend {tid} rank must be sequential ({idx}), got {t.get('rank')}")
        if t.get("category") not in PILLAR_ORDER:
            errs.append(f"trend {tid} invalid category: {t.get('category')!r}")
        if t.get("stage") not in STAGES:
            errs.append(f"trend {tid} invalid stage: {t.get('stage')!r}")
        heat = int(t.get("heat", -1))
        vel = int(t.get("velocity", -1))
        if not (0 <= heat <= 100) or not (0 <= vel <= 100):
            errs.append(f"trend {tid} heat/velocity out of 0..100")
        if heat > prev_heat:
            errs.append(f"trend {tid} heat ({heat}) breaks descending order (prev {prev_heat})")
        prev_heat = heat

        bl = str(t.get("bubble_label", ""))
        bm = str(t.get("bubble_meta", ""))
        hl = str(t.get("headline", ""))
        why = str(t.get("why_it_matters", ""))
        km = str(t.get("key_metric", ""))
        kick = str(t.get("kicker", ""))

        if len(bl) > 22 or word_count(bl) > 4:
            errs.append(f"trend {tid} bubble_label exceeds 22 chars / 4 words: {bl!r}")
        if len(bm) > 22:
            errs.append(f"trend {tid} bubble_meta exceeds 22 chars: {bm!r}")
        if idx == 1:
            if len(kick) > 24 or word_count(kick) > 4:
                errs.append(f"hero kicker exceeds 24 chars: {kick!r}")
            if len(hl) > 62 or word_count(hl) > 10:
                errs.append(f"hero headline exceeds 62 chars / 10 words: {hl!r}")
            if len(why) > 88 or word_count(why) > 14:
                errs.append(f"hero why_it_matters exceeds 88 chars / 14 words: {why!r}")
        else:
            if len(hl) > 48 or word_count(hl) > 8:
                errs.append(f"trend #{idx} headline exceeds 48 chars / 8 words: {hl!r}")
            if len(why) > 68 or word_count(why) > 10:
                errs.append(f"trend #{idx} why_it_matters exceeds 68 chars / 10 words: {why!r}")
        if len(km) > 24:
            errs.append(f"trend {tid} key_metric exceeds 24 chars: {km!r}")

        cs = t.get("cross_source") or {}
        fams = cs.get("families") or []
        if any(f not in FAMILIES for f in fams) or int(cs.get("family_count", 0)) != len(set(fams)):
            errs.append(f"trend {tid} cross_source family_count mismatch")

        if not (t.get("sources") or []):
            errs.append(f"trend {tid} must have >= 1 source link")

        visible_texts.extend([bl, hl, why, km])
        if idx == 1:
            visible_texts.append(kick)

    radar = edition.get("radar") or []
    if len(radar) != 4 or [r.get("slot") for r in radar] != list(RADAR_SLOTS):
        errs.append("radar must have exactly 4 slots in order ['repo', 'paper', 'model', 'figure']")
    else:
        for r in radar:
            slot = r.get("slot")
            note = str(r.get("note", ""))
            if len(note) > 60 or word_count(note) > 10:
                errs.append(f"radar {slot} note exceeds 60 chars / 10 words: {note!r}")
            if slot == "figure":
                bf = str(r.get("big_figure", ""))
                if not bf or len(bf) > 12:
                    errs.append(f"radar figure big_figure invalid: {bf!r}")
                visible_texts.extend([bf, note, str(r.get("source_label", ""))])
            else:
                tt = str(r.get("title", ""))
                if not tt or len(tt) > 36:
                    errs.append(f"radar {slot} title invalid/too long: {tt!r}")
                visible_texts.extend([tt, note, str(r.get("metric", ""))])

    total_words = sum(word_count(x) for x in visible_texts)
    if total_words > 270:
        errs.append(f"visible static editorial word count {total_words} exceeds ceiling 270")

    return len(errs) == 0, errs, {"visible_words": total_words, "trend_count": len(trends), "radar_count": len(radar)}


def check_g5_provenance_and_honesty(edition: dict[str, Any], run_dir: Path) -> tuple[bool, list[str]]:
    errs: list[str] = []
    raw_path = run_dir / "raw_signals.json"
    log_path = run_dir / "fetch-log.json"

    valid_cids: set[str] | None = None
    if raw_path.is_file():
        raw_doc = json.loads(raw_path.read_text(encoding="utf-8"))
        valid_cids = {c["cluster_id"] for c in raw_doc.get("clusters", []) if "cluster_id" in c}

    if log_path.is_file():
        flog = json.loads(log_path.read_text(encoding="utf-8"))
        summ = flog.get("summary") or {}
        sh = edition.get("source_health") or {}
        for k in ("ok", "degraded", "unavailable"):
            if int(sh.get(k, -1)) != int(summ.get(k, -2)):
                errs.append(f"source_health.{k} ({sh.get(k)}) does not match fetch-log.json ({summ.get(k)})")

    for t in edition.get("trends", []):
        tid = t.get("id", "?")
        prov = t.get("provenance") or {}
        origin = prov.get("origin")
        cids = prov.get("cluster_ids") or []
        if origin not in ("feeds", "feeds+web", "web_search"):
            errs.append(f"trend {tid} invalid provenance.origin: {origin!r}")
        if origin != "web_search":
            if not cids:
                errs.append(f"trend {tid} origin={origin} requires non-empty cluster_ids")
            elif valid_cids is not None:
                for cid in cids:
                    if cid not in valid_cids:
                        errs.append(f"trend {tid} references unknown cluster_id {cid!r}")
        # Check delta honesty: Day 1 cannot claim non-null heat_delta
        delta = t.get("delta") or {}
        if int(delta.get("days_active", 1)) == 1 and delta.get("heat_delta") is not None:
            errs.append(f"trend {tid} is Day 1 but sets non-null heat_delta (fabricated delta)")
        for s in t.get("sources") or []:
            if not is_safe_https_url(s.get("url")):
                errs.append(f"trend {tid} has non-HTTPS source URL: {s.get('url')!r}")

    for a in edition.get("ambient_signals") or []:
        if not is_safe_https_url(a.get("url")):
            errs.append(f"ambient {a.get('id')} has non-HTTPS url")
        if valid_cids is not None and a.get("cluster_id") not in valid_cids:
            errs.append(f"ambient {a.get('id')} references unknown cluster_id {a.get('cluster_id')!r}")

    for r in edition.get("radar") or []:
        if not is_safe_https_url(r.get("url")):
            errs.append(f"radar {r.get('slot')} has non-HTTPS url")
        prov = r.get("provenance") or {}
        if prov.get("origin") != "web_search" and valid_cids is not None:
            for cid in prov.get("cluster_ids") or []:
                if cid not in valid_cids:
                    errs.append(f"radar {r.get('slot')} unknown cluster_id {cid!r}")

    return len(errs) == 0, errs


def check_g7_html_integrity(html_text: str, edition: dict[str, Any]) -> tuple[bool, list[str]]:
    errs: list[str] = []
    if "Content-Security-Policy" not in html_text:
        errs.append("Missing Content-Security-Policy meta tag")
    if EXTERNAL_CDN_RE.search(html_text):
        errs.append("Detected external http(s) CDN link/script/img in HTML")
    # Count executable <script> tags (excluding application/json data block)
    scripts = re.findall(r"<script(?:\s+[^>]*)?>", html_text, re.IGNORECASE)
    exec_scripts = [s for s in scripts if "application/json" not in s.lower()]
    if len(exec_scripts) > 1:
        errs.append(f"Expected <= 1 executable inline script, found {len(exec_scripts)}")
    for t in edition.get("trends", []):
        sid = t["id"]
        if html_text.count(f'data-story-id="{sid}"') < 2:
            errs.append(f"Story {sid} missing bubble+ledger data-story-id parity")
    return len(errs) == 0, errs


def run_browser_audit(html_path: Path, png_path: Path | None, browser: Any | None = None) -> dict[str, Any]:
    png_b64 = base64.b64encode(png_path.read_bytes()).decode("ascii") if (png_path and png_path.is_file()) else ""
    if browser is None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            br = p.chromium.launch()
            try:
                return run_browser_audit(html_path, png_path, browser=br)
            finally:
                br.close()

    page = browser.new_page(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
    try:
        page.goto(html_path.resolve().as_uri(), wait_until="load")
        page.evaluate("() => document.documentElement.classList.add('export-png')")
        page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")

        audit = page.evaluate(
            """(pngB64) => {
              const poster = document.getElementById('poster');
              const pr = poster.getBoundingClientRect();
              const g1Errors = [];
              if (Math.round(pr.width) !== 1920 || Math.round(pr.height) !== 1080) {
                g1Errors.push(`poster rect ${pr.width}x${pr.height} != 1920x1080`);
              }
              if (poster.scrollWidth > 1920 || poster.scrollHeight > 1080) {
                g1Errors.push(`poster overflow scroll=${poster.scrollWidth}x${poster.scrollHeight}`);
              }
              // Check clipped/overflowing visible text boxes (ignoring single-line ellipsis intentionally checked via scrollWidth)
              const textSelectors = '.hero-headline,.hero-why,.m-headline,.m-why,.radar-title,.radar-note,.mast-title,.z2-deck';
              const overflowEls = [];
              document.querySelectorAll(textSelectors).forEach(el => {
                if (el.scrollHeight > el.clientHeight + 3) {
                  overflowEls.push({cls: el.className, text: el.textContent.trim().slice(0, 40), sh: el.scrollHeight, ch: el.clientHeight});
                }
                if (el.classList.contains('m-headline') || el.classList.contains('m-why') || el.classList.contains('radar-title')) {
                  if (el.scrollWidth > el.clientWidth + 2) {
                    overflowEls.push({cls: el.className + '(horiz)', text: el.textContent.trim().slice(0, 48), sw: el.scrollWidth, cw: el.clientWidth});
                  }
                }
              });

              // G2: Pairwise SVG collision audit in landscape-svg
              const svg = document.getElementById('landscape-svg');
              const sr = svg.getBoundingClientRect();
              const circles = [];
              const labels = [];
              svg.querySelectorAll('.bubble-node').forEach(g => {
                const sid = g.getAttribute('data-story-id');
                const halo = g.querySelector('.bubble-halo');
                const core = g.querySelector('.bubble-core');
                const c = halo || core;
                if (c) {
                  circles.push({
                    sid,
                    cx: parseFloat(c.getAttribute('cx')),
                    cy: parseFloat(c.getAttribute('cy')),
                    r: parseFloat(c.getAttribute('r')) + 1.5
                  });
                }
                const callout = g.querySelector('.bubble-callout');
                if (callout) {
                  const bb = callout.getBBox();
                  labels.push({sid, x: bb.x, y: bb.y, w: bb.width, h: bb.height});
                }
              });

              const collisions = [];
              // Bubble vs Bubble
              for (let i = 0; i < circles.length; i++) {
                for (let j = i + 1; j < circles.length; j++) {
                  const a = circles[i], b = circles[j];
                  const d = Math.hypot(a.cx - b.cx, a.cy - b.cy);
                  if (d < a.r + b.r + 3.5) {
                    collisions.push(`bubble ${a.sid} vs ${b.sid} gap=${(d - a.r - b.r).toFixed(1)}px`);
                  }
                }
              }
              // Label vs Label & Label vs Plot Bounds
              for (let i = 0; i < labels.length; i++) {
                const a = labels[i];
                if (a.x < 60 || a.x + a.w > 1078 || a.y < 14 || a.y + a.h > 604) {
                  collisions.push(`label ${a.sid} out-of-bounds (${a.x.toFixed(1)},${a.y.toFixed(1)},${(a.x+a.w).toFixed(1)},${(a.y+a.h).toFixed(1)})`);
                }
                for (let j = i + 1; j < labels.length; j++) {
                  const b = labels[j];
                  const overlap = !(a.x + a.w + 3 <= b.x || b.x + b.w + 3 <= a.x || a.y + a.h + 3 <= b.y || b.y + b.h + 3 <= a.y);
                  if (overlap) collisions.push(`label ${a.sid} vs ${b.sid}`);
                }
                // Label vs ANY circle
                for (let k = 0; k < circles.length; k++) {
                  const c = circles[k];
                  const nx = Math.max(a.x, Math.min(c.cx, a.x + a.w));
                  const ny = Math.max(a.y, Math.min(c.cy, a.y + a.h));
                  const dist = Math.hypot(c.cx - nx, c.cy - ny);
                  if (dist < c.r + 3.0) {
                    collisions.push(`label ${a.sid} vs bubble ${c.sid} gap=${(dist - c.r).toFixed(1)}px`);
                  }
                }
              }

              // G3: Print/PNG purity & zero-slop check
              const g3Errors = [];
              document.querySelectorAll('.interactive-only').forEach(el => {
                const r = el.getBoundingClientRect();
                if (r.width > 0 || r.height > 0) g3Errors.push(`leaked interactive-only element: ${el.className}`);
              });
              poster.querySelectorAll('*').forEach(el => {
                const cs = getComputedStyle(el);
                if (cs.boxShadow && cs.boxShadow !== 'none') g3Errors.push(`box-shadow on ${el.className}`);
                if (cs.backgroundImage && cs.backgroundImage.includes('gradient')) g3Errors.push(`gradient on ${el.className}`);
              });
              const staticText = poster.innerText || '';

              return new Promise((resolve) => {
                if (!pngB64) {
                  resolve({g1Errors, overflowEls, collisions, g3Errors, staticText, pixelAudit: null});
                  return;
                }
                const img = new Image();
                img.onload = () => {
                  const canvas = document.createElement('canvas');
                  // Downsample 4x to 960x540 for ultra-fast accurate pixel histogram
                  canvas.width = 960;
                  canvas.height = 540;
                  const ctx = canvas.getContext('2d');
                  ctx.drawImage(img, 0, 0, 960, 540);
                  const d = ctx.getImageData(0, 0, 960, 540).data;
                  let paper = 0;
                  const total = 960 * 540;
                  const buckets = new Set();
                  for (let i = 0; i < d.length; i += 4) {
                    const r = d[i], g = d[i+1], b = d[i+2];
                    // Warm archival paper / elevated surface / light recessed surface
                    if (r >= 234 && g >= 228 && b >= 218) {
                      paper++;
                    } else {
                      buckets.add(`${r>>5},${g>>5},${b>>5}`);
                    }
                  }
                  resolve({
                    g1Errors,
                    overflowEls,
                    collisions,
                    g3Errors,
                    staticText,
                    pixelAudit: {
                      paperPct: +(100 * paper / total).toFixed(2),
                      inkBuckets: buckets.size
                    }
                  });
                };
                img.onerror = () => resolve({g1Errors, overflowEls, collisions, g3Errors, staticText, pixelAudit: null});
                img.src = 'data:image/png;base64,' + pngB64;
              });
            }""",
            png_b64,
        )
        return audit
    finally:
        page.close()


def _resolve_paths(target: Path) -> tuple[Path, Path]:
    """Resolve (edition_dir, run_dir) from either editions/YYYY/MM/DD, .runs/YYYY/MM/DD, or a temp dir."""
    ed_path = target / "edition.json"
    if ed_path.is_file():
        try:
            day = json.loads(ed_path.read_text(encoding="utf-8")).get("edition_date")
            if isinstance(day, str) and re.match(r"^\d{4}-\d{2}-\d{2}$", day):
                rdir = run_dir_for_date(day)
                edir = edition_dir(day)
                # If target is the committed edition_dir, pair with .runs/YYYY/MM/DD
                if target.resolve() == edir.resolve():
                    return target, rdir
                # If target is .runs/YYYY/MM/DD and committed edition_dir exists, pair them
                if target.resolve() == rdir.resolve() and (edir / "edition.html").is_file():
                    return edir, target
        except Exception:
            pass
    return target, target


def verify_run(
    target_dir: Path,
    skip_browser: bool = False,
    browser: Any | None = None,
    run_dir: Path | None = None,
) -> tuple[bool, dict[str, Any]]:
    ed_dir, auto_run_dir = _resolve_paths(target_dir)
    rdir = run_dir or auto_run_dir

    ed_path = ed_dir / "edition.json" if (ed_dir / "edition.json").is_file() else (rdir / "edition.json")
    html_path = ed_dir / "edition.html" if (ed_dir / "edition.html").is_file() else (rdir / "edition.html")
    png_path = ed_dir / "edition.png" if (ed_dir / "edition.png").is_file() else (rdir / "edition.png")

    edition = json.loads(ed_path.read_text(encoding="utf-8"))
    html_text = html_path.read_text(encoding="utf-8")

    gates: dict[str, dict[str, Any]] = {}

    # G4
    ok4, errs4, stats4 = check_g4_schema_and_budgets(edition)
    gates["G4"] = {"pass": ok4, "errors": errs4, "stats": stats4}

    # G5
    ok5, errs5 = check_g5_provenance_and_honesty(edition, rdir)
    gates["G5"] = {"pass": ok5, "errors": errs5}

    # G7
    ok7, errs7 = check_g7_html_integrity(html_text, edition)
    gates["G7"] = {"pass": ok7, "errors": errs7}

    # G1, G2, G3, G6
    if skip_browser:
        gates["G1"] = {"pass": True, "errors": [], "skipped": True}
        gates["G2"] = {"pass": True, "errors": [], "skipped": True}
        gates["G3"] = {"pass": True, "errors": [], "skipped": True}
        gates["G6"] = {"pass": True, "errors": [], "skipped": True}
    else:
        g1_errs: list[str] = []
        dims = read_png_dimensions(png_path)
        if dims != (3840, 2160):
            g1_errs.append(f"PNG IHDR dimensions {dims} != (3840, 2160)")

        audit = run_browser_audit(html_path, png_path, browser=browser)
        g1_errs.extend(audit.get("g1Errors") or [])
        for ov in audit.get("overflowEls") or []:
            g1_errs.append(f"text overflow in {ov['cls']}: {ov['text']!r}")
        gates["G1"] = {"pass": len(g1_errs) == 0, "errors": g1_errs, "png_dims": dims}

        g2_errs = list(audit.get("collisions") or [])
        gates["G2"] = {"pass": len(g2_errs) == 0, "errors": g2_errs}

        g3_errs = list(audit.get("g3Errors") or [])
        if EMOJI_RE.search(audit.get("staticText") or ""):
            g3_errs.append("Decorative emoji detected in static poster text")
        gates["G3"] = {"pass": len(g3_errs) == 0, "errors": g3_errs}

        g6_errs: list[str] = []
        pa = audit.get("pixelAudit")
        if not pa:
            g6_errs.append("Could not decode PNG pixel histogram")
        else:
            paper_pct = pa["paperPct"]
            if not (28.0 <= paper_pct <= 88.0):
                g6_errs.append(f"Paper whitespace ratio {paper_pct}% outside [28%, 88%]")
            if pa["inkBuckets"] < 3:
                g6_errs.append(f"Only {pa['inkBuckets']} ink color buckets detected")
        gates["G6"] = {"pass": len(g6_errs) == 0, "errors": g6_errs, "pixel_audit": pa}

    all_pass = all(g["pass"] for g in gates.values())
    report = {
        "pass": all_pass,
        "edition_date": edition.get("edition_date"),
        "gates": gates,
    }
    write_json(rdir / "qa-report.json", report)
    return all_pass, report


def run_linkedin_browser_audit(html_path: Path, png_path: Path | None, browser: Any | None = None) -> dict[str, Any]:
    png_b64 = base64.b64encode(png_path.read_bytes()).decode("ascii") if (png_path and png_path.is_file()) else ""
    if browser is None:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            br = p.chromium.launch()
            try:
                return run_linkedin_browser_audit(html_path, png_path, browser=br)
            finally:
                br.close()

    page = browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=1)
    try:
        page.goto(html_path.resolve().as_uri(), wait_until="load")
        page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")

        audit = page.evaluate(
            """(pngB64) => {
              const poster = document.getElementById('li-poster');
              const pr = poster.getBoundingClientRect();
              const l1Errors = [];
              if (Math.round(pr.width) !== 1080 || Math.round(pr.height) !== 1350) {
                l1Errors.push(`li-poster rect ${pr.width}x${pr.height} != 1080x1350`);
              }
              if (poster.scrollWidth > 1080 || poster.scrollHeight > 1350) {
                l1Errors.push(`li-poster overflow scroll=${poster.scrollWidth}x${poster.scrollHeight}`);
              }
              // Safe frame check [44, 36, 1036, 1310] on visible text boxes + clip check
              document.querySelectorAll('.clamp-2, .clamp-3, .clamp-4').forEach(el => {
                if (el.scrollHeight > el.clientHeight + 3) {
                  l1Errors.push(`clamp clipped: ${el.className} -> ${el.textContent.trim().slice(0, 44)}`);
                }
              });
              // Long-idea contract: the text must physically fit its declared line box,
              // not merely be hidden by -webkit-line-clamp.
              const lineCount = (el) => {
                try {
                  const r = document.createRange();
                  r.selectNodeContents(el);
                  return new Set(Array.from(r.getClientRects()).map(x => Math.round(x.top))).size;
                } catch (e) { return 0; }
              };
              poster.querySelectorAll('.li-hero-headline').forEach(el => {
                if (lineCount(el) > 3) l1Errors.push(`hero headline exceeds 3 lines: ${el.textContent.trim().slice(0, 40)}`);
              });
              poster.querySelectorAll('.li-hero-why').forEach(el => {
                if (lineCount(el) > 4) l1Errors.push(`hero summary exceeds 4 lines: ${el.textContent.trim().slice(0, 40)}`);
              });
              poster.querySelectorAll('.li-row-headline').forEach(el => {
                if (lineCount(el) > 2) l1Errors.push(`mover headline exceeds 2 lines: ${el.textContent.trim().slice(0, 40)}`);
              });
              poster.querySelectorAll('.li-row-why').forEach(el => {
                if (lineCount(el) > 2) l1Errors.push(`mover sub-sentence exceeds 2 lines: ${el.textContent.trim().slice(0, 40)}`);
                if (el.textContent.trim().length === 0) l1Errors.push(`mover sub-sentence empty on rank ${el.closest('.li-row')?.querySelector('.li-row-num')?.textContent}`);
              });

              // L2: Global mobile legibility floor (>= 26.0px on all visible DOM & SVG text for effortless 344px phone clarity)
              const l2Errors = [];
              let minFont = 999;
              const checkNodeFont = (el) => {
                const cs = getComputedStyle(el);
                const fs = parseFloat(cs.fontSize || '0');
                if (fs > 0 && fs < minFont) minFont = fs;
                if (fs > 0 && fs < 25.95) {
                  l2Errors.push(`font < 26.0px (${fs.toFixed(1)}px) on ${el.tagName}.${el.className}: ${el.textContent.trim().slice(0, 28)}`);
                }
              };
              const walker = document.createTreeWalker(poster, NodeFilter.SHOW_TEXT);
              let tn;
              const seenEls = new Set();
              while ((tn = walker.nextNode())) {
                if (!tn.textContent || !tn.textContent.trim()) continue;
                const el = tn.parentElement;
                if (!el || seenEls.has(el)) continue;
                seenEls.add(el);
                const r = el.getBoundingClientRect();
                if (r.width === 0 || r.height === 0) continue;
                if (r.left < 42 || r.right > 1038 || r.top < 34 || r.bottom > 1312) {
                  l1Errors.push(`safe-frame breach on ${el.className}: [${r.left.toFixed(0)},${r.top.toFixed(0)},${r.right.toFixed(0)},${r.bottom.toFixed(0)}]`);
                }
                checkNodeFont(el);
              }
              const heroEl = poster.querySelector('.li-hero-headline');
              if (heroEl && parseFloat(getComputedStyle(heroEl).fontSize) < 36) {
                l2Errors.push(`hero headline < 36px`);
              }
              poster.querySelectorAll('.li-row-headline').forEach(el => {
                if (parseFloat(getComputedStyle(el).fontSize) < 20) l2Errors.push(`row headline < 20px`);
              });

              // L3: SVG bullet bar purity (zero <text> inside bullet SVGs)
              const l3Errors = [];
              poster.querySelectorAll('.li-bullet-svg').forEach(svg => {
                if (svg.querySelectorAll('text').length > 0) {
                  l3Errors.push('bullet SVG must not contain inline <text>');
                }
              });

              // L4: Print purity (zero shadow/gradient)
              const l4Errors = [];
              poster.querySelectorAll('*').forEach(el => {
                const cs = getComputedStyle(el);
                if (cs.boxShadow && cs.boxShadow !== 'none') l4Errors.push(`box-shadow on ${el.className}`);
                if (cs.backgroundImage && cs.backgroundImage.includes('gradient')) l4Errors.push(`gradient on ${el.className}`);
              });

              const staticText = poster.innerText || '';
              return new Promise((resolve) => {
                if (!pngB64) {
                  resolve({l1Errors, l2Errors, l3Errors, l4Errors, minFont, staticText, pixelAudit: null});
                  return;
                }
                const img = new Image();
                img.onload = () => {
                  const canvas = document.createElement('canvas');
                  canvas.width = 540;
                  canvas.height = 675;
                  const ctx = canvas.getContext('2d');
                  ctx.drawImage(img, 0, 0, 540, 675);
                  const d = ctx.getImageData(0, 0, 540, 675).data;
                  let paper = 0;
                  const total = 540 * 675;
                  const buckets = new Set();
                  for (let i = 0; i < d.length; i += 4) {
                    const r = d[i], g = d[i+1], b = d[i+2];
                    if (r >= 234 && g >= 228 && b >= 218) {
                      paper++;
                    } else {
                      buckets.add(`${r>>5},${g>>5},${b>>5}`);
                    }
                  }
                  resolve({
                    l1Errors, l2Errors, l3Errors, l4Errors, minFont, staticText,
                    pixelAudit: { paperPct: +(100 * paper / total).toFixed(2), inkBuckets: buckets.size }
                  });
                };
                img.onerror = () => resolve({l1Errors, l2Errors, l3Errors, l4Errors, minFont, staticText, pixelAudit: null});
                img.src = 'data:image/png;base64,' + pngB64;
              });
            }""",
            png_b64,
        )
        return audit
    finally:
        page.close()


def linkedin_editorial_word_count(edition: dict[str, Any]) -> int:
    """Count editorial words rendered on the 4:5 LinkedIn PNG (apples-to-apples with G4 desktop editorial count)."""
    mh = edition.get("masthead") or {}
    trends = sorted(edition.get("trends") or [], key=lambda t: int(t.get("rank", 99)))
    radar = edition.get("radar") or []
    parts: list[str] = [
        str(mh.get("title", "")),
        str(mh.get("mood_label", "")),
        str(mh.get("pulse_band", "")),
    ]
    for idx, t in enumerate(trends, start=1):
        parts.append(str(t.get("headline", "")))
        parts.append(str(t.get("key_metric", "")))
        if idx == 1:
            parts.append(str(t.get("kicker", "")))
            parts.append(str(t.get("why_it_matters", "")))
    for r in radar:
        parts.append(str(r.get("note", "")))
        if r.get("slot") == "figure":
            parts.append(str(r.get("big_figure", "")))
            parts.append(str(r.get("source_label", "")))
        else:
            parts.append(str(r.get("title", "")))
            parts.append(str(r.get("metric", "")))
    return sum(word_count(p) for p in parts)


def verify_linkedin_run(
    target_dir: Path,
    skip_browser: bool = False,
    browser: Any | None = None,
    run_dir: Path | None = None,
) -> tuple[bool, dict[str, Any]]:
    ed_dir, auto_run_dir = _resolve_paths(target_dir)
    rdir = run_dir or auto_run_dir

    ed_path = ed_dir / "edition.json" if (ed_dir / "edition.json").is_file() else (rdir / "edition.json")
    html_path = rdir / "edition-linkedin.html" if (rdir / "edition-linkedin.html").is_file() else (ed_dir / "edition-linkedin.html")
    png_path = (
        ed_dir / "linkedin.png"
        if (ed_dir / "linkedin.png").is_file()
        else (rdir / "edition-linkedin.png" if (rdir / "edition-linkedin.png").is_file() else (ed_dir / "edition-linkedin.png"))
    )

    edition = json.loads(ed_path.read_text(encoding="utf-8"))
    html_text = html_path.read_text(encoding="utf-8")

    gates: dict[str, dict[str, Any]] = {}

    # L5: Schema & provenance honesty + mobile editorial & total rendered word budgets
    ok4, errs4, _ = check_g4_schema_and_budgets(edition)
    ok5, errs5 = check_g5_provenance_and_honesty(edition, rdir)
    l5_errs = errs4 + errs5
    li_ed_words = linkedin_editorial_word_count(edition)
    if li_ed_words > 185:
        l5_errs.append(f"LinkedIn editorial word count {li_ed_words} exceeds ceiling 185")

    # L7: Strict CSP, zero scripts, zero external CDNs
    l7_errs: list[str] = []
    if "Content-Security-Policy" not in html_text:
        l7_errs.append("Missing Content-Security-Policy meta tag")
    if EXTERNAL_CDN_RE.search(html_text):
        l7_errs.append("Detected external http(s) CDN link/script/img in LinkedIn HTML")
    if re.search(r"<script\b", html_text, re.IGNORECASE):
        l7_errs.append("LinkedIn static print HTML must contain 0 <script> tags")
    gates["L7"] = {"pass": len(l7_errs) == 0, "errors": l7_errs}

    if skip_browser:
        gates["L1"] = {"pass": True, "errors": [], "skipped": True}
        gates["L2"] = {"pass": True, "errors": [], "skipped": True}
        gates["L3"] = {"pass": True, "errors": [], "skipped": True}
        gates["L4"] = {"pass": True, "errors": [], "skipped": True}
        gates["L5"] = {"pass": len(l5_errs) == 0, "errors": l5_errs, "editorial_words": li_ed_words}
        gates["L6"] = {"pass": True, "errors": [], "skipped": True}
    else:
        l1_errs: list[str] = []
        dims = read_png_dimensions(png_path)
        if dims != (2160, 2700):
            l1_errs.append(f"LinkedIn PNG IHDR dimensions {dims} != (2160, 2700)")
        audit = run_linkedin_browser_audit(html_path, png_path, browser=browser)
        l1_errs.extend(audit.get("l1Errors") or [])
        gates["L1"] = {"pass": len(l1_errs) == 0, "errors": l1_errs, "png_dims": dims}

        l2_errs = list(audit.get("l2Errors") or [])
        gates["L2"] = {"pass": len(l2_errs) == 0, "errors": l2_errs, "min_font_px": audit.get("minFont")}

        l3_errs = list(audit.get("l3Errors") or [])
        gates["L3"] = {"pass": len(l3_errs) == 0, "errors": l3_errs}

        l4_errs = list(audit.get("l4Errors") or [])
        static_txt = audit.get("staticText") or ""
        if EMOJI_RE.search(static_txt):
            l4_errs.append("Decorative emoji/dingbat detected in LinkedIn poster text")
        gates["L4"] = {"pass": len(l4_errs) == 0, "errors": l4_errs}

        li_words = word_count(static_txt)
        if li_words > 258:
            l5_errs.append(f"LinkedIn total rendered tokens {li_words} exceeds ceiling 258")
        gates["L5"] = {
            "pass": len(l5_errs) == 0,
            "errors": l5_errs,
            "editorial_words": li_ed_words,
            "visible_words": li_words,
        }

        l6_errs: list[str] = []
        pa = audit.get("pixelAudit")
        if not pa:
            l6_errs.append("Could not decode LinkedIn PNG pixel histogram")
        else:
            if not (55.0 <= pa["paperPct"] <= 88.0):
                l6_errs.append(f"LinkedIn paper whitespace {pa['paperPct']}% outside [55%, 88%]")
            if pa["inkBuckets"] < 4:
                l6_errs.append(f"Only {pa['inkBuckets']} ink buckets detected (require >= 4)")
        gates["L6"] = {"pass": len(l6_errs) == 0, "errors": l6_errs, "pixel_audit": pa}

    all_pass = all(g["pass"] for g in gates.values())
    report = {"pass": all_pass, "variant": "linkedin", "edition_date": edition.get("edition_date"), "gates": gates}
    write_json(rdir / "qa-report-linkedin.json", report)
    return all_pass, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify rendered ai-trends-daily edition against G1-G7 and/or L1-L7.")
    parser.add_argument("target_dir", help="Edition directory (editions/YYYY/MM/DD) or run directory (.runs/YYYY/MM/DD)")
    parser.add_argument("--variant", choices=("desktop", "linkedin", "both"), default="both")
    parser.add_argument("--no-browser", action="store_true", help="Skip Playwright DOM/PNG checks (unit tests)")
    args = parser.parse_args(argv)

    target = Path(args.target_dir).expanduser().resolve()
    ed_dir, rdir = _resolve_paths(target)
    overall_ok = True

    has_desktop = (ed_dir / "edition.html").is_file() or (rdir / "edition.html").is_file()
    has_linkedin = (rdir / "edition-linkedin.html").is_file() or (ed_dir / "edition-linkedin.html").is_file()

    if args.variant in ("desktop", "both") and has_desktop:
        ok, report = verify_run(target, skip_browser=args.no_browser)
        overall_ok = overall_ok and ok
        gate_str = " · ".join(f"{k} [{'PASS' if report['gates'][k]['pass'] else 'FAIL'}]" for k in ("G1", "G2", "G3", "G4", "G5", "G6", "G7"))
        print(f"HARD GATES: {gate_str}")
        for k in ("G1", "G2", "G3", "G4", "G5", "G6", "G7"):
            for err in report["gates"][k].get("errors") or []:
                print(f"  [{k} FAIL] {err}")
        g4s = report["gates"]["G4"].get("stats") or {}
        pa = (report["gates"]["G6"].get("pixel_audit") or {}) if "G6" in report["gates"] else {}
        print(
            f"COVERAGE: trends={g4s.get('trend_count', 0)} radar={g4s.get('radar_count', 0)} "
            f"visible_words={g4s.get('visible_words', 0)}/270 "
            f"paper_pct={pa.get('paperPct', 'n/a')}% ink_buckets={pa.get('inkBuckets', 'n/a')}"
        )

    if args.variant in ("linkedin", "both") and has_linkedin:
        ok_li, rep_li = verify_linkedin_run(target, skip_browser=args.no_browser)
        overall_ok = overall_ok and ok_li
        lg_str = " · ".join(f"{k} [{'PASS' if rep_li['gates'][k]['pass'] else 'FAIL'}]" for k in ("L1", "L2", "L3", "L4", "L5", "L6", "L7"))
        print(f"LINKEDIN GATES: {lg_str}")
        for k in ("L1", "L2", "L3", "L4", "L5", "L6", "L7"):
            for err in rep_li["gates"][k].get("errors") or []:
                print(f"  [{k} FAIL] {err}")
        pa_li = (rep_li["gates"]["L6"].get("pixel_audit") or {})
        print(
            f"LINKEDIN COVERAGE: editorial_words={rep_li['gates']['L5'].get('editorial_words', 'n/a')}/185 "
            f"total_tokens={rep_li['gates']['L5'].get('visible_words', 'n/a')}/258 "
            f"min_font={rep_li['gates']['L2'].get('min_font_px', 'n/a')}px "
            f"paper_pct={pa_li.get('paperPct', 'n/a')}% ink_buckets={pa_li.get('inkBuckets', 'n/a')}"
        )

    if not has_desktop and not has_linkedin:
        print(f"ERROR: No rendered HTML found in {ed_dir} or {rdir}", file=sys.stderr)
        overall_ok = False

    print("VERIFY: PASS" if overall_ok else "VERIFY: FAIL")
    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
