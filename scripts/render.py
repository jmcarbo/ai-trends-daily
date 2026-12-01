#!/usr/bin/env python3
"""Render edition.json into a publication-grade 1920x1080 HTML/SVG poster + 3840x2160 PNG.

Outputs (written directly to repo-relative editions/YYYY/MM/DD/):
  editions/YYYY/MM/DD/edition.json        structured edition payload
  editions/YYYY/MM/DD/edition.html        self-contained interactive editorial poster
  editions/YYYY/MM/DD/edition.png         2x retina (3840x2160) print-pure PNG via Playwright Chromium
  editions/YYYY/MM/DD/thumbs/edition.jpg  lightweight 480x270 JPEG preview for GitHub READMEs
  editions/YYYY/MM/DD/linkedin.png        #03 Swiss Monolith 4:5 (2160x2700) PNG (via render_linkedin.py)
  editions/YYYY/MM/DD/linkedin-caption.txt ready-to-post LinkedIn copy + first-comment links
  editions/YYYY/MM/DD/thumbs/linkedin.jpg lightweight 320x400 JPEG preview for GitHub READMEs
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import math
import sys
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))
from common import (  # noqa: E402
    FAMILIES,
    PILLAR_LABELS,
    PILLAR_ORDER,
    RADAR_KICKERS,
    edition_dir,
    load_config,
    make_thumbnail,
    parse_iso,
    run_dir_for_date,
    write_json,
)

E = html.escape

# Richer print-calibrated mineral washes (22-28% visual weight on #FAF7F2 paper)
CAT_COLORS = {
    "models": {"ink": "#143F66", "bar": "#226296", "wash": "#CFE1F0", "soft": "#E7EFF6"},
    "agents": {"ink": "#733D05", "bar": "#A35A0D", "wash": "#F0DEC4", "soft": "#F5ECE0"},
    "opensource": {"ink": "#144B37", "bar": "#237356", "wash": "#CBE4D9", "soft": "#E6F1EC"},
    "research": {"ink": "#4C2766", "bar": "#6F4091", "wash": "#E0D3EB", "soft": "#EFEAF4"},
    "industry": {"ink": "#313B46", "bar": "#526070", "wash": "#D5DCE3", "soft": "#E9EDF1"},
}

FAMILY_SHORT_LABELS = {
    "community": "COMM",
    "research": "RES",
    "code": "CODE",
    "lab": "LAB",
    "press": "PRESS",
}

STAGE_META = {
    "breaking": ("BREAKING", "#9E1F28", "#F4DDE0"),
    "surging": ("SURGE", "#A6242B", "#F5E2DF"),
    "heating": ("HEATING", "#6E3E1F", "#EFE2D4"),
    "sustained": ("STEADY", "#4E4840", "#EAE4DA"),
    "emerging": ("EMERGING", "#3D3832", "#E8E2D7"),
}

# SVG Landscape Plot Constants (Zone 2c: 1080 x 618)
PLOT_W = 1080
PLOT_H = 618
Y_RAIL_W = 60
LANE_W = 204  # 5 * 204 = 1020; 60 + 1020 = 1080
PLOT_TOP = 14
PLOT_BOTTOM = 604
PLOT_INNER_H = PLOT_BOTTOM - PLOT_TOP  # 590
# Strictly linear continuous Y-axis for velocity 35..100 (86% of plot), plus compact SIMMER 0..34 strip (14%)
Y_HEAT_END = round(PLOT_TOP + 0.86 * PLOT_INNER_H, 1)   # 521.4
LIN_TOP = PLOT_TOP + 34.0                               # v=100 center (gives ~10px air above v=70 for #6 and puts #1 high in SURGING)
LIN_BOT = Y_HEAT_END - 24.0                             # v=35 center
Y_SURGE_END = round(LIN_TOP + ((100.0 - 70.0) / 65.0) * (LIN_BOT - LIN_TOP), 1)  # exact linear v=70 line!


def stage_glyph_svg(stage: str, color: str) -> str:
    if stage == "breaking":
        inner = f'<circle cx="4" cy="4" r="3" fill="{color}"/>'
    elif stage == "surging":
        inner = f'<polygon points="4,1 7.3,6.8 0.7,6.8" fill="{color}"/>'
    elif stage == "heating":
        inner = (
            f'<polyline points="2.2,1.8 6.4,1.8 6.4,6.0" fill="none" stroke="{color}" stroke-width="1.35"/>'
            f'<line x1="1.6" y1="6.6" x2="6.2" y2="2.0" stroke="{color}" stroke-width="1.35"/>'
        )
    elif stage == "sustained":
        inner = f'<rect x="1.5" y="1.5" width="5" height="5" fill="{color}"/>'
    else:
        inner = f'<polygon points="4,0.8 7.2,4 4,7.2 0.8,4" fill="{color}"/>'
    return (
        f'<svg width="8" height="8" viewBox="0 0 8 8" aria-hidden="true" '
        f'style="display:inline-block;vertical-align:-0.5px;margin-right:3px;flex-shrink:0">{inner}</svg>'
    )


def cat_glyph_svg(cat: str, size: int = 12, color: str | None = None) -> str:
    stroke = color or "currentColor"
    if cat == "models":
        inner = (
            f'<polygon points="6,1.2 10.8,6 6,10.8 1.2,6" fill="none" stroke="{stroke}" stroke-width="1.45"/>'
            f'<circle cx="6" cy="6" r="1.45" fill="{stroke}"/>'
        )
    elif cat == "agents":
        inner = (
            f'<polyline points="2,3 5.5,6 2,9" fill="none" stroke="{stroke}" stroke-width="1.55" stroke-linecap="square"/>'
            f'<line x1="6.5" y1="9" x2="10.5" y2="9" stroke="{stroke}" stroke-width="1.55" stroke-linecap="square"/>'
        )
    elif cat == "opensource":
        inner = (
            f'<circle cx="3.2" cy="2.6" r="1.5" fill="none" stroke="{stroke}" stroke-width="1.4"/>'
            f'<circle cx="8.8" cy="3.6" r="1.5" fill="none" stroke="{stroke}" stroke-width="1.4"/>'
            f'<circle cx="3.2" cy="9.4" r="1.5" fill="none" stroke="{stroke}" stroke-width="1.4"/>'
            f'<line x1="3.2" y1="4.1" x2="3.2" y2="7.9" stroke="{stroke}" stroke-width="1.4"/>'
            f'<path d="M8.8,5.1 C8.8,7.4 3.2,6.4 3.2,7.9" fill="none" stroke="{stroke}" stroke-width="1.4"/>'
        )
    elif cat == "research":
        inner = (
            f'<path d="M2.5,1.5 H7.8 L9.8,3.5 V10.5 H2.5 Z" fill="none" stroke="{stroke}" stroke-width="1.4" stroke-linejoin="miter"/>'
            f'<line x1="4.2" y1="5.6" x2="8.0" y2="5.6" stroke="{stroke}" stroke-width="1.3"/>'
            f'<line x1="4.2" y1="7.9" x2="7.2" y2="7.9" stroke="{stroke}" stroke-width="1.3"/>'
        )
    else:  # industry
        inner = (
            f'<line x1="1.2" y1="10.2" x2="10.8" y2="10.2" stroke="{stroke}" stroke-width="1.35"/>'
            f'<rect x="2.2" y="6.2" width="1.9" height="4.0" fill="{stroke}"/>'
            f'<rect x="5.05" y="4.0" width="1.9" height="6.2" fill="{stroke}"/>'
            f'<rect x="7.9" y="1.8" width="1.9" height="8.4" fill="{stroke}"/>'
        )
    return (
        f'<svg class="cat-glyph" width="{size}" height="{size}" viewBox="0 0 12 12" '
        f'aria-hidden="true" style="display:inline-block;vertical-align:-1px;flex-shrink:0">{inner}</svg>'
    )


def bubble_radius(heat: int) -> float:
    """True zero-based proportional area scaling: area = pi * r^2 is strictly proportional to heat (0..100)."""
    h = max(16.0, min(100.0, float(heat)))
    return round(39.0 * math.sqrt(h / 100.0), 1)


def halo_outer_radius(r: float, family_count: int) -> float:
    """Consensus rings are drawn INSIDE the circle so outer diameter strictly reflects Heat."""
    return r + 2.0


def velocity_to_y(velocity: int) -> float:
    """Strictly continuous linear Y-axis for velocity 35..100; compressed strip for SIMMER 0..34."""
    v = max(0.0, min(100.0, float(velocity)))
    if v >= 35.0:
        return round(LIN_TOP + ((100.0 - v) / 65.0) * (LIN_BOT - LIN_TOP), 1)
    frac = (35.0 - v) / 35.0
    return round(Y_HEAT_END + 14.0 + frac * (PLOT_BOTTOM - Y_HEAT_END - 30.0), 1)


def band_bg_for_y(y: float) -> str:
    """Monotonically fading thermal velocity band backgrounds (warmest at top -> lightest at bottom)."""
    if y < Y_SURGE_END:
        return "#EFE7DA"
    if y < Y_HEAT_END:
        return "#F7F3EC"
    return "#FAF7F2"


def _rect_intersects_circle(rx: float, ry: float, rw: float, rh: float, cx: float, cy: float, cr: float) -> bool:
    nx = max(rx, min(cx, rx + rw))
    ny = max(ry, min(cy, ry + rh))
    dx = cx - nx
    dy = cy - ny
    return (dx * dx + dy * dy) < (cr * cr)


def _rects_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], pad: float = 5.0) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return not (ax + aw + pad <= bx or bx + bw + pad <= ax or ay + ah + pad <= by or by + bh + pad <= ay)


def _est_text_w(text: str, char_w: float) -> float:
    wide = sum(1 for c in text if c in "MW@#%&")
    narrow = sum(1 for c in text if c in "ijlI1!.,:;'| ")
    normal = len(text) - wide - narrow
    return normal * char_w + wide * (char_w * 1.28) + narrow * (char_w * 0.56)


def compute_landscape_layout(
    trends: list[dict[str, Any]],
    ambient: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministic beeswarm packing + zero-collision callout solver avoiding band dividers."""
    lane_idx = {p: i for i, p in enumerate(PILLAR_ORDER)}
    nodes: list[dict[str, Any]] = []

    for t in trends:
        li = lane_idx.get(t["category"], 0)
        lane_left = Y_RAIL_W + li * LANE_W
        lane_right = lane_left + LANE_W
        r = bubble_radius(int(t["heat"]))
        fc = int((t.get("cross_source") or {}).get("family_count", 1))
        outer_r = halo_outer_radius(r, fc)
        vel = int(t["velocity"])
        target_x = lane_left + LANE_W / 2.0
        target_y = velocity_to_y(vel)

        # Keep each bubble inside continuous linear bounds (only clamp strictly inside SIMMER if <35)
        if vel >= 35:
            band_min_y = PLOT_TOP + outer_r + 8.0
            band_max_y = Y_HEAT_END - outer_r - 14.0
        else:
            band_min_y = Y_HEAT_END + outer_r + 6.0
            band_max_y = PLOT_BOTTOM - outer_r - 6.0

        # Only apply horizontal stagger if another bubble in the SAME lane is vertically close (collision risk)
        close_in_lane = sum(
            1 for n in nodes if n["lane"] == li and abs(n["ty"] - target_y) < (n["outer_r"] + outer_r + 60.0)
        )
        if close_in_lane > 0:
            offset_dir = 1 if (close_in_lane % 2 == 1) else -1
            target_x += offset_dir * min(32.0, (LANE_W / 2.0) - outer_r - 10.0)
        nodes.append(
            {
                "trend": t,
                "rank": int(t["rank"]),
                "lane": li,
                "lane_left": lane_left,
                "lane_right": lane_right,
                "r": r,
                "outer_r": outer_r,
                "fc": fc,
                "tx": lane_left + LANE_W / 2.0,
                "ty": max(band_min_y, min(band_max_y, target_y)),
                "band_min_y": band_min_y,
                "band_max_y": band_max_y,
                "x": target_x,
                "y": max(band_min_y, min(band_max_y, target_y)),
                "inertia": 2.0 if int(t["rank"]) == 1 else (1.3 if int(t["rank"]) <= 3 else 1.0),
            }
        )

    min_gap = 18.0
    for step in range(120):
        # Apply gentle spring pull first (disabled in final 20 iterations so pure separation always wins)
        if step < 100:
            for nd in nodes:
                nd["y"] += (nd["ty"] - nd["y"]) * 0.05
                nd["x"] += (nd["tx"] - nd["x"]) * 0.02

        for i in range(len(nodes)):
            for j in range(i + 1, len(nodes)):
                a, b = nodes[i], nodes[j]
                dx = b["x"] - a["x"]
                dy = b["y"] - a["y"]
                dist = math.hypot(dx, dy)
                req = a["outer_r"] + b["outer_r"] + min_gap
                if dist < req:
                    if dist < 1e-3:
                        dx, dy, dist = (1.0 if (j % 2 == 0) else -1.0), 0.35, 1.06
                    overlap = req - dist
                    ux, uy = dx / dist, dy / dist
                    total_inv = (1.0 / a["inertia"]) + (1.0 / b["inertia"])
                    wa = (1.0 / a["inertia"]) / total_inv
                    wb = (1.0 / b["inertia"]) / total_inv
                    a["x"] -= ux * overlap * wa * 1.15
                    b["x"] += ux * overlap * wb * 1.15
                    a["y"] -= uy * overlap * wa * 1.05
                    b["y"] += uy * overlap * wb * 1.05

        for nd in nodes:
            min_x = nd["lane_left"] + nd["outer_r"] + 10.0
            max_x = nd["lane_right"] - nd["outer_r"] - 10.0
            nd["x"] = max(min_x, min(max_x, nd["x"]))
            nd["y"] = max(nd["band_min_y"], min(nd["band_max_y"], nd["y"]))

    # Place zero-collision callout labels in rank order 1..N
    placed_boxes: list[tuple[float, float, float, float]] = []
    occupied_lanes = {nd["lane"] for nd in nodes}
    empty_lane_boxes = []
    for li in range(5):
        if li not in occupied_lanes:
            cx = Y_RAIL_W + li * LANE_W + LANE_W / 2.0
            cy = (Y_SURGE_END + Y_HEAT_END) / 2.0
            empty_lane_boxes.append((cx - 46.0, cy - 12.0, 92.0, 24.0))

    for nd in sorted(nodes, key=lambda n: n["rank"]):
        t = nd["trend"]
        l1 = str(t.get("bubble_label") or "")
        l2 = str(t.get("bubble_meta") or "")
        bw = min(180.0, max(106.0, _est_text_w(l1, 7.6), _est_text_w(l2, 6.7)) + 14.0)
        bh = 31.0
        cx, cy, orad = nd["x"], nd["y"], nd["outer_r"]

        candidates: list[tuple[float, float, str, float]] = []
        vel_pref_above = int(t["velocity"]) >= 70
        for gap in (4.0, 10.0, 18.0, 28.0, 42.0, 58.0):
            # Inside SURGING (>=70) place labels consistently ABOVE so vertical title order strictly mirrors velocity;
            # inside HEATING (<70) place labels consistently BELOW so vertical title order strictly mirrors velocity!
            top_pen = (0.0 if vel_pref_above else 0.8) if gap <= 10 else gap
            bot_pen = (0.8 if vel_pref_above else 0.0) if gap <= 10 else gap
            candidates.append((cx - bw / 2.0, cy - orad - gap - bh, "middle", top_pen))
            candidates.append((cx - bw / 2.0, cy + orad + gap, "middle", bot_pen))
            candidates.append((cx + orad + gap, cy - bh / 2.0, "start", 1.2 + gap * 0.25))
            candidates.append((cx - orad - gap - bw, cy - bh / 2.0, "end", 1.3 + gap * 0.25))
            candidates.append((cx + orad * 0.72 + gap, cy - orad * 0.72 - bh - gap * 0.3, "start", 2.0 + gap * 0.3))
            candidates.append((cx - orad * 0.72 - gap - bw, cy - orad * 0.72 - bh - gap * 0.3, "end", 2.1 + gap * 0.3))
            candidates.append((cx + orad * 0.72 + gap, cy + orad * 0.72 + gap * 0.3, "start", 2.2 + gap * 0.3))
            candidates.append((cx - orad * 0.72 - gap - bw, cy + orad * 0.72 + gap * 0.3, "end", 2.3 + gap * 0.3))
        # Extra wide horizontal/vertical scan inside neighboring space if local ring is crowded
        for dx_off in (-160.0, -90.0, 0.0, 90.0, 160.0):
            for dy_off in (-95.0, -55.0, 55.0, 95.0):
                candidates.append((cx + dx_off - bw / 2.0, cy + dy_off - bh / 2.0, "middle", 45.0 + abs(dx_off) * 0.05))

        best = None
        best_cost = 1e9
        for lx, ly, anchor, base_pen in candidates:
            if lx < Y_RAIL_W + 6.0 or lx + bw > PLOT_W - 6.0 or ly < PLOT_TOP + 4.0 or ly + bh > PLOT_BOTTOM - 4.0:
                continue
            rect = (lx, ly, bw, bh)
            hit = False
            for other in nodes:
                if _rect_intersects_circle(lx, ly, bw, bh, other["x"], other["y"], other["outer_r"] + 6.0):
                    hit = True
                    break
            if hit:
                continue
            for pb in placed_boxes + empty_lane_boxes:
                if _rects_overlap(rect, pb, pad=6.0):
                    hit = True
                    break
            if hit:
                continue

            # Heavily penalize straddling OR crossing into the wrong velocity band!
            divider_pen = 0.0
            vel = int(t["velocity"])
            for div_y in (Y_SURGE_END, Y_HEAT_END):
                if ly - 4.0 < div_y < ly + bh + 4.0:
                    divider_pen += 120.0
            if vel >= 70 and (ly + bh > Y_SURGE_END - 4.0):
                divider_pen += 260.0
            elif 35 <= vel < 70 and (ly < Y_SURGE_END + 4.0 or ly + bh > Y_HEAT_END - 4.0):
                divider_pen += 260.0

            own_lane_overflow = max(0.0, nd["lane_left"] + 4.0 - lx) + max(0.0, (lx + bw) - (nd["lane_right"] - 4.0))
            box_cx, box_cy = lx + bw / 2.0, ly + bh / 2.0
            dist = math.hypot(box_cx - cx, box_cy - cy)
            cost = base_pen + divider_pen + own_lane_overflow * 0.3 + dist * 0.08
            if cost < best_cost:
                best_cost = cost
                best = (lx, ly, bw, bh, anchor)

        if best is None:
            # Deterministic grid scan across the entire plot to guarantee zero collisions even in dense lanes
            for gx in range(int(Y_RAIL_W + 10), int(PLOT_W - bw - 10), 28):
                for gy in range(int(PLOT_TOP + 8), int(Y_HEAT_END - bh - 8), 22):
                    rect = (float(gx), float(gy), bw, bh)
                    if any(_rect_intersects_circle(gx, gy, bw, bh, o["x"], o["y"], o["outer_r"] + 6.0) for o in nodes):
                        continue
                    if any(_rects_overlap(rect, pb, pad=6.0) for pb in placed_boxes + empty_lane_boxes):
                        continue
                    d_cost = math.hypot(gx + bw / 2.0 - cx, gy + bh / 2.0 - cy)
                    if d_cost < best_cost:
                        best_cost = d_cost
                        best = (float(gx), float(gy), bw, bh, "middle")
        if best is None:
            lx = max(Y_RAIL_W + 8.0, min(PLOT_W - bw - 8.0, cx - bw / 2.0))
            ly = max(PLOT_TOP + 6.0, min(PLOT_BOTTOM - bh - 6.0, cy + orad + 10.0))
            best = (lx, ly, bw, bh, "middle")

        lx, ly, bw, bh, anchor = best
        placed_boxes.append((lx, ly, bw, bh))
        nx = max(lx, min(cx, lx + bw))
        ny = max(ly, min(cy, ly + bh))
        edge_dist = math.hypot(nx - cx, ny - cy) - orad
        nd["label"] = {
            "x": round(lx, 1),
            "y": round(ly, 1),
            "w": round(bw, 1),
            "h": round(bh, 1),
            "anchor": anchor,
            "tx": round(lx + bw / 2.0 if anchor == "middle" else (lx + 6.0 if anchor == "start" else lx + bw - 6.0), 1),
            "needs_leader": edge_dist > 13.0,
            "lx2": round(nx, 1),
            "ly2": round(ny, 1),
            "bg": band_bg_for_y(ly + bh / 2.0),
        }

    # Place ambient background dots (r = 5px) symmetrically inside each SIMMER lane (no accidental single-dot offset!)
    ambient_by_lane: dict[int, list[dict[str, Any]]] = {}
    for a in ambient[:16]:
        li = lane_idx.get(a.get("category", "industry"), 0)
        ambient_by_lane.setdefault(li, []).append(a)

    ambient_nodes: list[dict[str, Any]] = []
    for li, items in sorted(ambient_by_lane.items()):
        lane_left = Y_RAIL_W + li * LANE_W
        items.sort(key=lambda x: -int(x.get("velocity", 20)))
        count = len(items)
        for idx_in_lane, a in enumerate(items):
            if count == 1:
                ax = lane_left + LANE_W / 2.0
            else:
                # Even horizontal distribution across middle 62% of lane
                span = LANE_W * 0.62
                ax = lane_left + (LANE_W - span) / 2.0 + span * (idx_in_lane / (count - 1))
            ay = velocity_to_y(int(a.get("velocity", 20)))
            ay = max(Y_HEAT_END + 12.0, min(PLOT_BOTTOM - 22.0, ay))
            ambient_nodes.append({"item": a, "x": round(ax, 1), "y": round(ay, 1), "lane": li})

    return nodes, ambient_nodes


def render_mood_gauge_svg(pulse_index: int) -> str:
    idx = max(0, min(100, int(pulse_index)))
    seg_colors = ["#D6CEBF", "#C4B9A6", "#A35A0D", "#B8292F", "#7F1820"]
    segs = []
    for i, col in enumerate(seg_colors):
        x = i * 35
        segs.append(f'<rect x="{x}" y="6" width="32" height="8" fill="{col}" shape-rendering="crispEdges"/>')
    needle_x = round(1 + (idx / 100.0) * 170.0, 1)
    needle = (
        f'<line x1="{needle_x}" y1="2" x2="{needle_x}" y2="18" stroke="#181715" stroke-width="2.2"/>'
        f'<polygon points="{needle_x-3.2},0 {needle_x+3.2},0 {needle_x},4" fill="#181715"/>'
    )
    return (
        f'<svg width="176" height="20" viewBox="0 0 176 20" aria-label="Pulse gauge {idx} of 100">'
        + "".join(segs)
        + needle
        + "</svg>"
    )


def render_category_pulse_bar_svg(pillars: list[dict[str, Any]]) -> str:
    total_w = 1832
    gap = 2
    active = [p for p in pillars if int(p.get("share_pct", 0)) > 0]
    usable = total_w - gap * max(0, len(active) - 1)
    parts = []
    cursor = 0.0
    for i, p in enumerate(active):
        pct = int(p["share_pct"])
        cnt = int(p.get("trend_count", 0))
        if i == len(active) - 1:
            w = max(4.0, total_w - cursor)
        else:
            w = max(4.0, round(usable * (pct / 100.0), 1))
        col = CAT_COLORS[p["id"]]["bar"]
        parts.append(
            f'<g class="pillar-chip pulse-seg" data-cat="{E(p["id"])}" style="cursor:pointer" role="button" tabindex="0" aria-label="Filter {E(p["label"])}">'
            f'<rect x="{cursor:.1f}" y="0" width="{w:.1f}" height="24" fill="{col}" shape-rendering="crispEdges"/>'
        )
        if w >= 190:
            lbl = f'{p["label"].upper()} · {pct}% ({cnt})'
        elif w >= 115:
            lbl = f'{p["label"].split()[0].upper()} · {pct}% ({cnt})'
        elif w >= 55:
            lbl = f'{pct}% ({cnt})'
        else:
            lbl = f'{pct}%'
        parts.append(
            f'<text x="{cursor + w / 2.0:.1f}" y="15.5" text-anchor="middle" '
            f'font-family="SF Mono,ui-monospace,Menlo,monospace" font-size="10.5" font-weight="700" '
            f'fill="#FFFDF9" pointer-events="none">{E(lbl)}</text></g>'
        )
        cursor += w + gap
    return (
        f'<svg width="1832" height="24" viewBox="0 0 1832 24" style="display:block">'
        + "".join(parts)
        + "</svg>"
    )


def render_heat_bar_svg(heat: int, color: str, width: int = 100, height: int = 11) -> str:
    val = max(0, min(100, int(heat)))
    fill_w = round(width * (val / 100.0), 1)
    ticks = "".join(
        f'<line x1="{round(width * frac, 1)}" y1="0" x2="{round(width * frac, 1)}" y2="{height}" '
        f'stroke="#FAF7F2" stroke-width="1"/>'
        for frac in (0.25, 0.50, 0.75)
    )
    return (
        f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" style="display:block;flex-shrink:0">'
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#E3DACB" shape-rendering="crispEdges"/>'
        f'<rect x="0" y="0" width="{fill_w}" height="{height}" fill="{color}" shape-rendering="crispEdges"/>'
        f"{ticks}</svg>"
    )


def render_landscape_svg(
    nodes: list[dict[str, Any]],
    ambient_nodes: list[dict[str, Any]],
    pillars: list[dict[str, Any]],
) -> str:
    parts: list[str] = []

    # Uniform monotonic thermal band fills (no fake column shading!)
    parts.append(
        f'<rect x="{Y_RAIL_W}" y="{PLOT_TOP}" width="{PLOT_W - Y_RAIL_W}" height="{Y_SURGE_END - PLOT_TOP:.1f}" '
        f'fill="#EFE7DA"/>'
    )
    parts.append(
        f'<rect x="{Y_RAIL_W}" y="{Y_SURGE_END}" width="{PLOT_W - Y_RAIL_W}" height="{Y_HEAT_END - Y_SURGE_END:.1f}" '
        f'fill="#F7F3EC"/>'
    )
    parts.append(
        f'<rect x="{Y_RAIL_W}" y="{Y_HEAT_END}" width="{PLOT_W - Y_RAIL_W}" height="{PLOT_BOTTOM - Y_HEAT_END:.1f}" '
        f'fill="#FAF7F2"/>'
    )

    # Per-pillar transparent non-ranked cluster count inside bottom-right of each SIMMER lane
    # Explicitly clarifies that plotted runner-ups are a subset of the remaining (non-ranked) clusters!
    pillar_map = {p["id"]: p for p in pillars}
    ranked_by_lane: dict[int, int] = {}
    for nd in nodes:
        ranked_by_lane[nd["lane"]] = ranked_by_lane.get(nd["lane"], 0) + 1
    shown_by_lane: dict[int, int] = {}
    for amb in ambient_nodes:
        shown_by_lane[amb["lane"]] = shown_by_lane.get(amb["lane"], 0) + 1
    for li, pid in enumerate(PILLAR_ORDER):
        sc = int((pillar_map.get(pid) or {}).get("signal_count", 0))
        rn = ranked_by_lane.get(li, 0)
        rem = max(0, sc - rn)
        plotted = shown_by_lane.get(li, 0)
        if rem > 0:
            cx_lane = Y_RAIL_W + li * LANE_W + LANE_W / 2.0
            parts.append(
                f'<text x="{cx_lane:.1f}" y="{PLOT_BOTTOM - 9}" text-anchor="middle" '
                f'font-family="SF Mono,ui-monospace,Menlo,monospace" font-size="9" font-weight="600" '
                f'fill="#524B43">{rem} other ({plotted} shown)</text>'
            )

    # Outer plot horizontal boundaries & band dividers (solid hairline separates compact SIMMER tray)
    parts.append(f'<line x1="{Y_RAIL_W}" y1="{PLOT_TOP}" x2="{PLOT_W}" y2="{PLOT_TOP}" stroke="#BFB4A1" stroke-width="1"/>')
    parts.append(
        f'<line x1="{Y_RAIL_W}" y1="{Y_SURGE_END}" x2="{PLOT_W}" y2="{Y_SURGE_END}" '
        f'stroke="#C9BEA9" stroke-width="1" stroke-dasharray="4 4"/>'
    )
    parts.append(
        f'<line x1="{Y_RAIL_W}" y1="{Y_HEAT_END}" x2="{PLOT_W}" y2="{Y_HEAT_END}" '
        f'stroke="#BFB4A1" stroke-width="1.2"/>'
    )
    parts.append(f'<line x1="{Y_RAIL_W}" y1="{PLOT_BOTTOM}" x2="{PLOT_W}" y2="{PLOT_BOTTOM}" stroke="#BFB4A1" stroke-width="1"/>')

    # Y-axis altitude labels (left 60px rail — high-contrast print legibility)
    bands = [
        ("SURGING", "70–100", "", (PLOT_TOP + Y_SURGE_END) / 2.0, "#9E1F28"),
        ("HEATING", "35–69", "", (Y_SURGE_END + Y_HEAT_END) / 2.0, "#6E3E1F"),
        ("SIMMER", "0–34", "COMPACT", (Y_HEAT_END + PLOT_BOTTOM) / 2.0, "#4E4840"),
    ]
    for title, rng, sub, mid_y, col in bands:
        y_off = -7.0 if sub else -3.0
        parts.append(
            f'<text x="2" y="{mid_y + y_off:.1f}" font-family="Avenir Next,-apple-system,sans-serif" '
            f'font-size="9.5" font-weight="700" letter-spacing="0.08em" fill="{col}">{title}</text>'
        )
        parts.append(
            f'<text x="2" y="{mid_y + y_off + 12.5:.1f}" font-family="SF Mono,ui-monospace,Menlo,monospace" '
            f'font-size="9.5" font-weight="600" fill="#433E38">{rng}</text>'
        )
        if sub:
            parts.append(
                f'<text x="2" y="{mid_y + y_off + 23.0:.1f}" font-family="SF Mono,ui-monospace,Menlo,monospace" '
                f'font-size="7.8" font-weight="600" letter-spacing="0.05em" fill="#665E54">{sub}</text>'
            )

    # Vertical 5-lane hairlines
    for k in range(1, 5):
        lx = Y_RAIL_W + k * LANE_W
        parts.append(f'<line x1="{lx}" y1="{PLOT_TOP}" x2="{lx}" y2="{PLOT_BOTTOM}" stroke="#DDD4C3" stroke-width="1"/>')

    # Empty lane subtle italic notice
    occupied = {nd["lane"] for nd in nodes}
    for li, pid in enumerate(PILLAR_ORDER):
        if li not in occupied:
            cx = Y_RAIL_W + li * LANE_W + LANE_W / 2.0
            cy = (Y_SURGE_END + Y_HEAT_END) / 2.0
            parts.append(
                f'<text x="{cx:.1f}" y="{cy:.1f}" text-anchor="middle" font-family="Charter,Georgia,serif" '
                f'font-style="italic" font-size="11.5" fill="#615A51" fill-opacity="0.75">No breakout</text>'
            )

    # Ambient background density dots (r=5px, stronger mineral tint, unlabeled in PNG)
    for amb in ambient_nodes:
        item = amb["item"]
        cat = item.get("category", "industry")
        col = CAT_COLORS.get(cat, CAT_COLORS["industry"])["bar"]
        parts.append(
            f'<circle class="ambient-dot" data-cat="{E(cat)}" data-amb-id="{E(item["id"])}" '
            f'cx="{amb["x"]}" cy="{amb["y"]}" r="5.0" fill="{col}" fill-opacity="0.38" '
            f'stroke="{col}" stroke-opacity="0.62" stroke-width="0.9"/>'
        )

    # Ranked bubbles & Day 2+ comet stems
    for nd in sorted(nodes, key=lambda n: -n["rank"]):
        t = nd["trend"]
        rank = nd["rank"]
        heat = int(t["heat"])
        cat = t["category"]
        is_hero = rank == 1
        col_ink = "#9E1F28" if is_hero else CAT_COLORS[cat]["ink"]
        col_bar = "#B8292F" if is_hero else CAT_COLORS[cat]["bar"]
        col_wash = "#B8292F" if is_hero else CAT_COLORS[cat]["wash"]
        cx, cy, r, fc = round(nd["x"], 1), round(nd["y"], 1), round(nd["r"], 1), nd["fc"]
        sid = E(t["id"])

        g_parts = [f'<g class="bubble-node" data-story-id="{sid}" data-cat="{E(cat)}" tabindex="0" role="button" aria-label="Rank {rank}: {E(t["headline"])}">']

        # Optional Day 2+ comet tail (ONLY when delta.heat_delta >= 8 and days_active >= 2)
        delta = t.get("delta") or {}
        h_delta = delta.get("heat_delta")
        if isinstance(h_delta, (int, float)) and h_delta >= 8 and int(delta.get("days_active", 1)) >= 2:
            stem_len = min(32.0, 10.0 + float(h_delta))
            y2 = min(PLOT_BOTTOM - 4.0, cy + nd["outer_r"] + stem_len)
            g_parts.append(
                f'<line x1="{cx}" y1="{cy + nd["outer_r"] + 1:.1f}" x2="{cx}" y2="{y2:.1f}" '
                f'stroke="{col_bar}" stroke-width="2.2" stroke-opacity="0.6"/>'
            )

        # Main circle (outer diameter strictly proportional to Heat; consensus ring drawn INSIDE)
        if is_hero:
            g_parts.append(
                f'<circle class="bubble-core" cx="{cx}" cy="{cy}" r="{r}" fill="#B8292F" stroke="#8C1A22" stroke-width="2"/>'
            )
            if fc >= 4:
                g_parts.append(
                    f'<circle class="bubble-halo" cx="{cx}" cy="{cy}" r="{r - 4.5:.1f}" fill="none" '
                    f'stroke="#FFFDF9" stroke-width="1.8" stroke-opacity="0.92"/>'
                )
            elif fc >= 2:
                g_parts.append(
                    f'<circle class="bubble-halo" cx="{cx}" cy="{cy}" r="{r - 4.5:.1f}" fill="none" '
                    f'stroke="#FFFDF9" stroke-width="1.75" stroke-dasharray="4 2.5" stroke-opacity="0.92"/>'
                )
            num_fill = "#FFFDF9"
            sub_fill = "#FBE6E7"
            num_size = 23
        else:
            g_parts.append(
                f'<circle class="bubble-core" cx="{cx}" cy="{cy}" r="{r}" fill="{col_wash}" stroke="{col_bar}" stroke-width="2.4"/>'
            )
            if fc >= 4:
                g_parts.append(
                    f'<circle class="bubble-halo" cx="{cx}" cy="{cy}" r="{r - 4.5:.1f}" fill="none" '
                    f'stroke="{col_ink}" stroke-width="1.75" stroke-opacity="0.92"/>'
                )
            elif fc >= 2:
                g_parts.append(
                    f'<circle class="bubble-halo" cx="{cx}" cy="{cy}" r="{r - 4.5:.1f}" fill="none" '
                    f'stroke="{col_ink}" stroke-width="1.75" stroke-dasharray="4 2.5" stroke-opacity="0.92"/>'
                )
            num_fill = col_ink
            sub_fill = col_ink
            num_size = max(14, min(20, int(round(r * 0.54))))

        # Two-tier interior label: bold rank numeral + tabular 24h velocity (directly verifies Y-axis band!)
        vel = int(t["velocity"])
        if r >= 24.0:
            g_parts.append(
                f'<text x="{cx}" y="{cy + 2:.1f}" text-anchor="middle" '
                f'font-family="Charter,Iowan Old Style,Georgia,serif" font-weight="700" '
                f'font-size="{num_size}" fill="{num_fill}">{rank}</text>'
            )
            g_parts.append(
                f'<text x="{cx}" y="{cy + num_size * 0.60 + 2.5:.1f}" text-anchor="middle" '
                f'font-family="SF Mono,ui-monospace,Menlo,monospace" font-weight="700" '
                f'font-size="9.2" fill="{sub_fill}" fill-opacity="0.88">v{vel}</text>'
            )
        else:
            g_parts.append(
                f'<text x="{cx}" y="{cy + num_size * 0.34:.1f}" text-anchor="middle" '
                f'font-family="Charter,Iowan Old Style,Georgia,serif" font-weight="700" '
                f'font-size="{num_size}" fill="{num_fill}">{rank}</text>'
            )

        # Callout leader line (if displaced > 13px)
        lbl = nd["label"]
        if lbl["needs_leader"]:
            ang = math.atan2(lbl["ly2"] - cy, lbl["lx2"] - cx)
            sx = cx + math.cos(ang) * (nd["outer_r"] + 2.0)
            sy = cy + math.sin(ang) * (nd["outer_r"] + 2.0)
            g_parts.append(
                f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{lbl["lx2"]}" y2="{lbl["ly2"]}" '
                f'stroke="#B0A491" stroke-width="1.1"/>'
            )

        # Crisp opaque paper knockout pill behind 2-line callout label (zero gridline strike-through!)
        tx = lbl["tx"]
        ly1 = round(lbl["y"] + 12.5, 1)
        ly2 = round(lbl["y"] + 25.5, 1)
        anchor = lbl["anchor"]
        l1_fill = "#181715" if not is_hero else "#9E1F28"
        g_parts.append(
            f'<g class="bubble-callout" data-box="{lbl["x"]},{lbl["y"]},{lbl["w"]},{lbl["h"]}">'
            f'<rect x="{lbl["x"]}" y="{lbl["y"]}" width="{lbl["w"]}" height="{lbl["h"]}" '
            f'rx="2" fill="{lbl["bg"]}" fill-opacity="0.94"/>'
            f'<text x="{tx}" y="{ly1}" text-anchor="{anchor}" '
            f'font-family="-apple-system,Avenir Next,Helvetica Neue,sans-serif" font-size="12.5" font-weight="700" '
            f'fill="{l1_fill}">{E(t["bubble_label"])}</text>'
            f'<text x="{tx}" y="{ly2}" text-anchor="{anchor}" '
            f'font-family="SF Mono,ui-monospace,Menlo,monospace" font-size="10.2" font-weight="500" '
            f'fill="#4E4840">{E(t["bubble_meta"])}</text>'
            f"</g>"
        )
        g_parts.append("</g>")
        parts.append("".join(g_parts))

    return (
        f'<svg id="landscape-svg" width="{PLOT_W}" height="{PLOT_H}" viewBox="0 0 {PLOT_W} {PLOT_H}" '
        f'style="display:block;overflow:visible">{"".join(parts)}</svg>'
    )


def format_display_date(edition_date: str) -> str:
    try:
        d = dt.date.fromisoformat(edition_date)
        return f"{d.strftime('%A')}, {d.day} {d.strftime('%B %Y')}".upper()
    except Exception:
        return edition_date.upper()


def format_local_timestamp(generated_at: str, tz_name: str) -> str:
    ts = parse_iso(generated_at)
    if ts is None:
        return f"{generated_at} ({tz_name})"
    try:
        tz = ZoneInfo(tz_name)
        loc = ts.astimezone(tz)
        return f"{loc.strftime('%H:%M %Z')} · {tz_name}"
    except Exception:
        return f"{ts.strftime('%H:%M UTC')}"


CSS = """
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
  --ink-subtle: #665E54;
  --ink-inverted: #FFFDF9;

  --accent-hero-ink: #9E1F28;
  --accent-hero-bar: #B8292F;
  --accent-hero-wash: #F5E2E4;

  --font-serif: "Charter", "Iowan Old Style", "Georgia", serif;
  --font-sans: -apple-system, BlinkMacSystemFont, "Avenir Next", "Helvetica Neue", sans-serif;
  --font-kicker: "Avenir Next", -apple-system, "Helvetica Neue", sans-serif;
  --font-mono: "SF Mono", ui-monospace, "Menlo", monospace;
}

*, *::before, *::after { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  background: var(--bg-canvas-frame);
  color: var(--ink-primary);
  font-family: var(--font-sans);
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}

.stage-wrap {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 18px;
}

.poster-scale-box {
  width: 1920px;
  height: 1080px;
  transform-origin: top center;
}

.poster {
  width: 1920px;
  height: 1080px;
  background: var(--bg-paper);
  padding: 28px 44px 24px 44px;
  overflow: hidden;
  position: relative;
  display: flex;
  flex-direction: column;
  font-variant-numeric: tabular-nums lining-nums;
}

/* Top vermilion editorial notch */
.top-notch-bar {
  position: absolute;
  top: 23px;
  left: 44px;
  width: 64px;
  height: 5px;
  background: var(--accent-hero-bar);
}

/* BAND 1: Masthead & Mood Gauge — snapped cleanly to the exact 1080 | 32 | 720 grid! */
.band-masthead {
  height: 86px;
  border-top: 2px solid var(--rule-heavy);
  border-bottom: 2px solid var(--rule-heavy);
  position: relative;
  display: grid;
  grid-template-columns: 1080px 32px 720px;
  align-items: center;
  padding: 4px 0 6px 0;
}
.band-masthead::after {
  content: "";
  position: absolute;
  left: 0;
  right: 0;
  bottom: -5px;
  height: 1px;
  background: var(--rule-heavy);
}
.mast-left {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 2px;
  min-width: 0;
}
.mast-top-row {
  display: flex;
  align-items: baseline;
  justify-content: flex-start;
  gap: 14px;
}
.mast-kicker {
  font-family: var(--font-kicker);
  font-size: 10.5px;
  line-height: 13px;
  font-weight: 700;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--accent-hero-ink);
}
.mast-meta {
  font-family: var(--font-mono);
  font-size: 10.8px;
  line-height: 14px;
  font-weight: 600;
  letter-spacing: 0.03em;
  color: var(--ink-muted);
  white-space: nowrap;
  padding-left: 12px;
  border-left: 1px solid var(--rule-medium);
}
.mast-title-row {
  display: flex;
  align-items: baseline;
  gap: 18px;
  min-width: 0;
}
.mast-title {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 36px;
  line-height: 38px;
  font-weight: 700;
  letter-spacing: -0.025em;
  color: var(--ink-primary);
  white-space: nowrap;
}
.mast-deck {
  font-family: var(--font-sans);
  font-size: 13px;
  line-height: 17px;
  font-weight: 500;
  color: var(--ink-secondary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  border-left: 1.5px solid var(--rule-medium);
  padding-left: 14px;
}

.mast-right {
  display: grid;
  grid-template-columns: 286px 1fr;
  gap: 14px;
  align-items: stretch;
  height: 64px;
}
.mood-stamp, .mast-gauge {
  position: relative;
  border: 1px solid var(--rule-medium);
  background: var(--bg-surface);
  padding: 9px 14px 7px 14px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
}
.mood-stamp::before, .mast-gauge::before {
  content: "";
  position: absolute;
  top: -1px;
  left: -1px;
  right: -1px;
  height: 3px;
  background: var(--rule-heavy);
}
.mood-stamp-eye {
  font-family: var(--font-kicker);
  font-size: 9.5px;
  line-height: 12px;
  font-weight: 700;
  letter-spacing: 0.14em;
  color: var(--ink-muted);
  text-transform: uppercase;
}
.mood-stamp-val {
  font-family: var(--font-sans);
  font-size: 15px;
  line-height: 20px;
  font-weight: 800;
  letter-spacing: 0.045em;
  color: var(--accent-hero-ink);
  text-transform: uppercase;
  white-space: nowrap;
}
.gauge-eye-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}
.gauge-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  height: 20px;
}
.gauge-score-wrap { display: flex; align-items: baseline; gap: 7px; }
.gauge-num {
  font-family: var(--font-mono);
  font-size: 19px;
  line-height: 19px;
  font-weight: 700;
  color: var(--ink-primary);
}
.gauge-band {
  font-family: var(--font-kicker);
  font-size: 11px;
  line-height: 14px;
  font-weight: 700;
  letter-spacing: 0.10em;
  color: var(--accent-hero-ink);
  text-transform: uppercase;
}
.gauge-sub {
  font-family: var(--font-mono);
  font-size: 9.8px;
  line-height: 12px;
  color: var(--ink-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.gap-1 { height: 14px; flex-shrink: 0; }

/* BAND 2: Category Pulse Distribution — single compact labeled ribbon (1832 x 42px) */
.band-pulse {
  height: 42px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  flex-shrink: 0;
}
.pulse-hdr {
  height: 14px;
  display: flex;
  align-items: baseline;
  justify-content: space-between;
}
.pulse-legend-title {
  font-family: var(--font-kicker);
  font-size: 10px;
  line-height: 13px;
  font-weight: 700;
  letter-spacing: 0.11em;
  color: var(--ink-muted);
  text-transform: uppercase;
  white-space: nowrap;
}
.pulse-hdr-sub {
  font-family: var(--font-mono);
  font-size: 9.8px;
  line-height: 13px;
  color: var(--ink-muted);
  white-space: nowrap;
}
.pillar-chip.active-filter rect { stroke: var(--rule-heavy); stroke-width: 2px; }
.pillar-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: transparent;
  border: 0;
  padding: 2px 4px;
  margin: 0;
  cursor: pointer;
  color: var(--ink-primary);
  font-family: var(--font-sans);
  font-size: 12px;
  line-height: 16px;
}
.pillar-chip .p-name { font-weight: 600; color: var(--ink-secondary); }
.pillar-chip .p-pct { font-family: var(--font-mono); font-weight: 700; font-size: 12px; }
.pillar-chip .p-cnt { font-family: var(--font-mono); font-size: 10.5px; color: var(--ink-subtle); }
.pillar-chip.active-filter { background: var(--bg-surface); outline: 1px solid var(--rule-heavy); }

.gap-2 {
  height: 12px;
  border-bottom: 1px solid var(--rule-medium);
  flex-shrink: 0;
}

/* BAND 3: Main Workspace (1832 x 720px) */
.band-main {
  height: 720px;
  display: grid;
  grid-template-columns: 1080px 32px 720px;
  flex-shrink: 0;
}

.main-gutter {
  position: relative;
  height: 100%;
}
.main-gutter::before {
  content: "";
  position: absolute;
  left: 15.5px;
  top: 10px;
  bottom: 6px;
  width: 1px;
  background: var(--rule-medium);
}

/* ZONE 2: 5-Lane Signal Landscape (1080 x 720px) */
.zone-landscape {
  width: 1080px;
  height: 720px;
  display: flex;
  flex-direction: column;
}
.z2-header {
  height: 36px;
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 16px;
  padding-top: 10px;
}
.section-kicker {
  font-family: var(--font-kicker);
  font-size: 11.5px;
  line-height: 14px;
  font-weight: 700;
  letter-spacing: 0.11em;
  text-transform: uppercase;
  color: var(--ink-primary);
  white-space: nowrap;
}
.z2-deck {
  font-family: var(--font-mono);
  font-size: 10.2px;
  line-height: 14px;
  letter-spacing: 0.04em;
  color: var(--ink-muted);
  white-space: nowrap;
}

.z2-lanes {
  height: 32px;
  display: grid;
  grid-template-columns: 60px repeat(5, 204px);
  align-items: stretch;
}
.z2-rail-hdr {
  display: flex;
  align-items: flex-end;
  padding-bottom: 6px;
  border-bottom: 2px solid var(--rule-medium);
  font-family: var(--font-mono);
  font-size: 9.5px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--ink-muted);
  text-transform: uppercase;
}
.lane-hdr {
  display: flex;
  align-items: flex-end;
  justify-content: center;
  gap: 6px;
  padding-bottom: 5px;
  border-bottom: 2px solid transparent;
  font-family: var(--font-kicker);
  font-size: 11px;
  line-height: 14px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.z2-plot { height: 618px; width: 1080px; position: relative; }

.z2-key {
  height: 34px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-left: 60px;
  font-family: var(--font-mono);
  font-size: 10px;
  line-height: 14px;
  color: var(--ink-muted);
}
.key-group { display: inline-flex; align-items: center; gap: 15px; }
.key-item { display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }

/* ZONE 3: Right Editorial Column (720 x 720px) */
.zone-editorial {
  width: 720px;
  height: 720px;
  display: flex;
  flex-direction: column;
  padding-top: 10px;
}

/* ZONE 3A: #1 Hero Lede — tight print newsprint card, zero vertical void */
.hero-card {
  height: 156px;
  background: var(--bg-surface);
  border: 1px solid var(--rule-medium);
  border-left: 5px solid var(--accent-hero-bar);
  padding: 11px 18px 10px 18px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  cursor: pointer;
}
.hero-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.hero-badges { display: flex; align-items: center; gap: 8px; }
.hero-rank-pill {
  background: var(--accent-hero-bar);
  color: var(--ink-inverted);
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.06em;
  padding: 2px 7px;
  border-radius: 2px;
}
.hero-kicker {
  font-family: var(--font-kicker);
  font-size: 10.5px;
  font-weight: 700;
  letter-spacing: 0.11em;
  text-transform: uppercase;
  color: var(--accent-hero-ink);
}
.hero-body {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.hero-headline {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 29px;
  line-height: 33px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--ink-primary);
  text-wrap: balance;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.hero-why {
  margin: 0;
  font-family: var(--font-sans);
  font-size: 14.5px;
  line-height: 19.5px;
  color: var(--ink-secondary);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.hero-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-top: 8px;
  border-top: 1px solid var(--rule-medium);
}
.hero-heat-wrap { display: flex; align-items: center; gap: 9px; }
.hero-heat-num {
  font-family: var(--font-mono);
  font-size: 14px;
  font-weight: 700;
  color: var(--accent-hero-ink);
}
.hero-metric {
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 600;
  color: var(--ink-muted);
  white-space: nowrap;
}
.family-pips-wrap {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.fam-lbl {
  font-family: var(--font-kicker);
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--ink-muted);
  text-transform: uppercase;
}
.family-pips { display: inline-flex; align-items: center; gap: 3px; }
.fam-pip {
  padding: 2px 5.5px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-mono);
  font-size: 8.8px;
  font-weight: 700;
  border-radius: 1px;
  border: 1px dashed #8C8376;
  color: var(--ink-muted);
  background: transparent;
  opacity: 0.78;
}
.fam-pip.on {
  border-style: solid;
  opacity: 1;
}

.z3-divider {
  height: 16px;
  display: flex;
  align-items: center;
  flex-shrink: 0;
}
.z3-divider::after {
  content: "";
  width: 100%;
  height: 2px;
  background: var(--rule-heavy);
}

/* ZONE 3B: Ranked Heat Matrix (720 x 538px) */
.zone-matrix {
  height: 538px;
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
}
.matrix-hdr {
  height: 22px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid var(--rule-medium);
  padding-bottom: 4px;
}
.matrix-hdr-right {
  font-family: var(--font-kicker);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.11em;
  color: var(--ink-muted);
  text-transform: uppercase;
}
.matrix-rows {
  height: 516px;
  display: flex;
  flex-direction: column;
}
.matrix-row {
  flex: 1 1 0;
  min-height: 0;
  display: grid;
  grid-template-columns: 36px 1fr 164px;
  gap: 12px;
  align-items: center;
  border-bottom: 1px solid var(--rule-subtle);
  padding: 4px 4px;
  cursor: pointer;
}
.matrix-row:last-child { border-bottom: 0; }

.m-rank-col {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
}
.m-rank-num {
  font-family: var(--font-serif);
  font-size: 21px;
  line-height: 22px;
  font-weight: 700;
  letter-spacing: -0.02em;
}
.m-cat-dot {
  width: 18px;
  height: 3px;
}

.m-copy-col {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2.5px;
}
.m-meta-line {
  display: flex;
  align-items: center;
  gap: 7px;
  font-family: var(--font-mono);
  font-size: 10px;
  line-height: 13px;
  color: var(--ink-muted);
  white-space: nowrap;
  overflow: hidden;
}
.m-cat-tag {
  font-family: var(--font-kicker);
  font-size: 9.5px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.m-headline {
  font-family: var(--font-serif);
  font-size: 17px;
  line-height: 21px;
  font-weight: 700;
  letter-spacing: -0.01em;
  color: var(--ink-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.m-why {
  font-family: var(--font-sans);
  font-size: 13px;
  line-height: 17.5px;
  color: var(--ink-secondary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.m-stat-col {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  justify-content: center;
  gap: 6px;
}
.m-bar-line {
  display: flex;
  align-items: center;
  gap: 8px;
}
.m-heat-val {
  font-family: var(--font-mono);
  font-size: 13.5px;
  line-height: 15px;
  font-weight: 700;
  min-width: 22px;
  text-align: right;
  color: var(--ink-primary);
}
.m-stage-line {
  display: flex;
  align-items: center;
  gap: 6px;
}
.stage-pill {
  font-family: var(--font-kicker);
  font-size: 9.5px;
  line-height: 12px;
  font-weight: 700;
  letter-spacing: 0.07em;
  padding: 2px 6px;
  width: 78px;
  min-width: 78px;
  border-radius: 2px;
  white-space: nowrap;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.m-fam-ratio {
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 600;
  color: var(--ink-muted);
}

.gap-3 {
  height: 14px;
  display: flex;
  align-items: center;
  flex-shrink: 0;
}
.gap-3::after {
  content: "";
  width: 100%;
  height: 2px;
  background: var(--rule-heavy);
}

/* BAND 4: Grounded 4-Slot Radar Strip (1832 x 110px) — even vertical rhythm, crisp 90-degree top accent */
.band-radar {
  height: 110px;
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 14px;
  flex-shrink: 0;
  padding: 6px 0 8px 0;
}
.radar-slot {
  position: relative;
  background: var(--bg-surface);
  border: 1px solid var(--rule-medium);
  padding: 12px 14px 10px 14px;
  display: grid;
  grid-template-rows: 16px 26px 34px;
  align-content: space-between;
  align-items: center;
  min-width: 0;
  cursor: pointer;
}
.radar-slot::before {
  content: "";
  position: absolute;
  top: -1px;
  left: -1px;
  right: -1px;
  height: 3px;
  background: var(--slot-accent, var(--rule-medium));
}
.radar-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.radar-kicker {
  font-family: var(--font-kicker);
  font-size: 10px;
  line-height: 13px;
  font-weight: 700;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--ink-muted);
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.radar-metric {
  font-family: var(--font-mono);
  font-size: 10px;
  line-height: 13px;
  font-weight: 600;
  color: var(--ink-muted);
  white-space: nowrap;
}
.radar-copy {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.radar-title {
  font-family: var(--font-serif);
  font-size: 18px;
  line-height: 24px;
  height: 24px;
  font-weight: 700;
  letter-spacing: -0.015em;
  color: var(--ink-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.radar-note {
  font-family: var(--font-sans);
  font-size: 12.5px;
  line-height: 16px;
  color: var(--ink-secondary);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.radar-figure-row {
  display: flex;
  align-items: center;
  height: 24px;
  gap: 10px;
}
.radar-big-figure {
  font-family: var(--font-serif);
  font-size: 27px;
  line-height: 24px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: #313B46;
  white-space: nowrap;
}

/* BAND 5: Colophon & Source-Health Footer (1832 x 30px) */
.band-footer {
  height: 30px;
  border-top: 1px solid var(--rule-medium);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  font-family: var(--font-mono);
  font-size: 10.2px;
  line-height: 14px;
  color: var(--ink-muted);
  flex-shrink: 0;
  padding-top: 4px;
}
.footer-left, .footer-right {
  display: flex;
  align-items: center;
  gap: 10px;
  white-space: nowrap;
}
.footer-lemma {
  font-family: var(--font-serif);
  font-style: italic;
  font-size: 12.5px;
  line-height: 15px;
  font-weight: 400;
  color: var(--ink-secondary);
  white-space: nowrap;
}
.health-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  display: inline-block;
  background: #237356;
}
.health-dot.warn { background: #A35A0D; }

/* Interactive Highlight & Drawer (Browser Only) */
.bubble-node { cursor: pointer; }
.matrix-row:hover, .hero-card:hover, .radar-slot:hover,
.matrix-row.is-active, .hero-card.is-active {
  background: var(--bg-surface-hover);
}
.bubble-node.is-dim, .matrix-row.is-dim, .hero-card.is-dim, .ambient-dot.is-dim {
  opacity: 0.22;
}
.bubble-node.is-active .bubble-core { stroke-width: 3.6px; }

.interactive-bar {
  width: 1920px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 4px 8px 4px;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--ink-muted);
}
.interactive-bar a {
  color: var(--ink-primary);
  background: var(--bg-surface);
  border: 1px solid var(--rule-medium);
  padding: 3px 9px;
  font: inherit;
  text-decoration: none;
}

.amb-tooltip {
  position: fixed;
  z-index: 40;
  max-width: 280px;
  background: #FFFDF9;
  border: 1px solid var(--rule-heavy);
  padding: 8px 10px;
  font-size: 12px;
  color: var(--ink-primary);
  pointer-events: none;
  display: none;
}
.amb-tooltip .at-meta {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--ink-muted);
  margin-top: 3px;
}

.drawer-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(24, 23, 21, 0.26);
  z-index: 50;
  display: none;
}
.drawer-backdrop.open { display: block; }
.evidence-drawer {
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
  width: 440px;
  max-width: 92vw;
  background: #FFFDF9;
  border-left: 2px solid var(--rule-heavy);
  z-index: 60;
  padding: 24px 24px 28px 24px;
  display: none;
  flex-direction: column;
  gap: 14px;
  overflow-y: auto;
}
.evidence-drawer.open { display: flex; }
.drawer-close {
  align-self: flex-end;
  background: transparent;
  border: 1px solid var(--rule-medium);
  padding: 4px 10px;
  font-family: var(--font-mono);
  font-size: 11px;
  cursor: pointer;
  color: var(--ink-primary);
}
.drawer-kicker {
  font-family: var(--font-kicker);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--accent-hero-ink);
}
.drawer-title {
  margin: 0;
  font-family: var(--font-serif);
  font-size: 24px;
  line-height: 29px;
  font-weight: 700;
  color: var(--ink-primary);
}
.drawer-why {
  margin: 0;
  font-size: 14.5px;
  line-height: 21px;
  color: var(--ink-primary);
  font-weight: 500;
  padding-left: 12px;
  border-left: 3px solid var(--rule-heavy);
}
.drawer-detail {
  margin: 0;
  font-size: 14px;
  line-height: 21px;
  color: var(--ink-secondary);
}
.drawer-sources {
  display: flex;
  flex-direction: column;
  gap: 8px;
  border-top: 1px solid var(--rule-medium);
  padding-top: 12px;
}
.drawer-src-link {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 10px;
  border: 1px solid var(--rule-medium);
  background: var(--bg-paper);
  text-decoration: none;
  color: var(--ink-primary);
}
.drawer-src-link:hover { background: var(--bg-surface-hover); }
.drawer-src-lbl { font-size: 13px; font-weight: 600; }
.drawer-src-meta { font-family: var(--font-mono); font-size: 10.5px; color: var(--ink-muted); }

/* PURE PNG EXPORT MODE */
html.export-png, html.export-png body {
  background: var(--bg-paper) !important;
  overflow: hidden !important;
}
html.export-png .stage-wrap {
  padding: 0 !important;
  min-height: 0 !important;
  display: block !important;
}
html.export-png .poster-scale-box {
  transform: none !important;
  width: 1920px !important;
  height: 1080px !important;
}
html.export-png .interactive-only,
html.export-png .evidence-drawer,
html.export-png .drawer-backdrop,
html.export-png .amb-tooltip {
  display: none !important;
}
"""

JS = """
(function() {
  var dataEl = document.getElementById('edition-data');
  if (!dataEl) return;
  var DATA = JSON.parse(dataEl.textContent || '{}');
  var trendsById = {};
  (DATA.trends || []).forEach(function(t) { trendsById[t.id] = t; });
  var radarBySlot = {};
  (DATA.radar || []).forEach(function(r) { radarBySlot[r.slot] = r; });
  var ambById = {};
  (DATA.ambient_signals || []).forEach(function(a) { ambById[a.id] = a; });

  function fitPoster() {
    if (document.documentElement.classList.contains('export-png')) return;
    var box = document.querySelector('.poster-scale-box');
    var bar = document.querySelector('.interactive-bar');
    if (!box) return;
    var availW = Math.max(320, window.innerWidth - 36);
    var availH = Math.max(240, window.innerHeight - 64);
    var s = Math.min(1, availW / 1920, availH / 1080);
    box.style.transform = s < 1 ? ('scale(' + s.toFixed(4) + ')') : 'none';
    box.style.height = Math.round(1080 * s) + 'px';
    box.style.width = Math.round(1920 * s) + 'px';
    if (bar) bar.style.width = Math.round(1920 * s) + 'px';
  }
  window.addEventListener('resize', fitPoster);
  fitPoster();

  function setHover(id) {
    document.querySelectorAll('[data-story-id]').forEach(function(el) {
      el.classList.toggle('is-active', !!id && el.getAttribute('data-story-id') === id);
    });
  }
  document.querySelectorAll('[data-story-id]').forEach(function(el) {
    var id = el.getAttribute('data-story-id');
    el.addEventListener('mouseenter', function() { setHover(id); });
    el.addEventListener('mouseleave', function() { setHover(null); });
    el.addEventListener('click', function() { openTrendDrawer(id); });
    el.addEventListener('keydown', function(ev) {
      if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); openTrendDrawer(id); }
    });
  });

  document.querySelectorAll('[data-radar-slot]').forEach(function(el) {
    var slot = el.getAttribute('data-radar-slot');
    el.addEventListener('click', function() { openRadarDrawer(slot); });
  });

  var activeCat = null;
  document.querySelectorAll('.pillar-chip').forEach(function(btn) {
    btn.addEventListener('click', function() {
      var c = btn.getAttribute('data-cat');
      activeCat = (activeCat === c) ? null : c;
      document.querySelectorAll('.pillar-chip').forEach(function(b) {
        b.classList.toggle('active-filter', b.getAttribute('data-cat') === activeCat);
      });
      document.querySelectorAll('.bubble-node,.matrix-row,.hero-card,.ambient-dot').forEach(function(el) {
        var ec = el.getAttribute('data-cat');
        el.classList.toggle('is-dim', !!activeCat && ec !== activeCat);
      });
    });
  });

  var tip = document.getElementById('amb-tooltip');
  document.querySelectorAll('.ambient-dot').forEach(function(dot) {
    var aid = dot.getAttribute('data-amb-id');
    var item = ambById[aid];
    if (!item || !tip) return;
    dot.style.cursor = 'pointer';
    dot.addEventListener('mouseenter', function(ev) {
      tip.innerHTML = '';
      var h = document.createElement('div');
      h.textContent = item.headline || '';
      var m = document.createElement('div');
      m.className = 'at-meta';
      m.textContent = 'Heat ' + item.heat + ' · ' + (item.metric_label || '');
      tip.appendChild(h);
      tip.appendChild(m);
      tip.style.display = 'block';
      tip.style.left = Math.min(window.innerWidth - 300, ev.clientX + 14) + 'px';
      tip.style.top = Math.max(12, ev.clientY - 12) + 'px';
    });
    dot.addEventListener('mouseleave', function() { tip.style.display = 'none'; });
    dot.addEventListener('click', function() {
      if (item.url && item.url.indexOf('https://') === 0) window.open(item.url, '_blank', 'noopener,noreferrer');
    });
  });

  var backdrop = document.getElementById('drawer-backdrop');
  var drawer = document.getElementById('evidence-drawer');
  var bodyEl = document.getElementById('drawer-body');
  function closeDrawer() {
    if (backdrop) backdrop.classList.remove('open');
    if (drawer) drawer.classList.remove('open');
  }
  if (backdrop) backdrop.addEventListener('click', closeDrawer);
  var closeBtn = document.getElementById('drawer-close');
  if (closeBtn) closeBtn.addEventListener('click', closeDrawer);
  document.addEventListener('keydown', function(ev) { if (ev.key === 'Escape') closeDrawer(); });

  function renderLinks(sources) {
    var box = document.createElement('div');
    box.className = 'drawer-sources';
    (sources || []).forEach(function(s) {
      if (!s.url || s.url.indexOf('https://') !== 0) return;
      var a = document.createElement('a');
      a.className = 'drawer-src-link';
      a.href = s.url;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      var l = document.createElement('span');
      l.className = 'drawer-src-lbl';
      l.textContent = s.label || s.publisher || 'Source';
      var m = document.createElement('span');
      m.className = 'drawer-src-meta';
      m.textContent = [s.publisher, s.metric_label].filter(Boolean).join(' · ');
      a.appendChild(l);
      a.appendChild(m);
      box.appendChild(a);
    });
    return box;
  }

  function openTrendDrawer(id) {
    var t = trendsById[id];
    if (!t || !bodyEl) return;
    bodyEl.innerHTML = '';
    var k = document.createElement('div');
    k.className = 'drawer-kicker';
    k.textContent = 'RANK #' + t.rank + ' · ' + (t.category || '').toUpperCase() + ' · HEAT ' + t.heat + ' · VELOCITY ' + t.velocity;
    var h = document.createElement('h2');
    h.className = 'drawer-title';
    h.textContent = t.headline;
    var w = document.createElement('p');
    w.className = 'drawer-why';
    w.textContent = t.why_it_matters;
    var d = document.createElement('p');
    d.className = 'drawer-detail';
    d.textContent = t.detail || '';
    bodyEl.appendChild(k);
    bodyEl.appendChild(h);
    bodyEl.appendChild(w);
    bodyEl.appendChild(d);
    bodyEl.appendChild(renderLinks(t.sources || []));
    backdrop.classList.add('open');
    drawer.classList.add('open');
  }

  function openRadarDrawer(slot) {
    var r = radarBySlot[slot];
    if (!r || !bodyEl) return;
    bodyEl.innerHTML = '';
    var k = document.createElement('div');
    k.className = 'drawer-kicker';
    k.textContent = (r.kicker || slot.toUpperCase()) + ' · ' + (r.metric || r.source_label || '');
    var h = document.createElement('h2');
    h.className = 'drawer-title';
    h.textContent = r.big_figure ? (r.big_figure + ' — ' + r.note) : r.title;
    var d = document.createElement('p');
    d.className = 'drawer-detail';
    d.textContent = r.detail || r.note || '';
    bodyEl.appendChild(k);
    bodyEl.appendChild(h);
    bodyEl.appendChild(d);
    if (r.url) bodyEl.appendChild(renderLinks([{label: r.title || r.source_label || 'Open Primary Source', publisher: r.kicker, url: r.url, metric_label: r.metric || ''}]));
    backdrop.classList.add('open');
    drawer.classList.add('open');
  }
})();
"""


def render_html(edition: dict[str, Any]) -> str:
    mh = edition["masthead"]
    sh = edition["source_health"]
    pillars = edition["pillars"]
    trends = sorted(edition["trends"], key=lambda t: int(t["rank"]))
    ambient = edition.get("ambient_signals") or []
    radar = edition["radar"]

    hero = trends[0]
    matrix_trends = trends[1:]

    nodes, ambient_nodes = compute_landscape_layout(trends, ambient)
    landscape_svg = render_landscape_svg(nodes, ambient_nodes, pillars)
    mood_svg = render_mood_gauge_svg(int(mh["pulse_index"]))
    pulse_bar_svg = render_category_pulse_bar_svg(pillars)

    # Band 2 legend chips
    pillar_chips = []
    for p in pillars:
        pid = p["id"]
        col_ink = CAT_COLORS[pid]["ink"]
        col_bar = CAT_COLORS[pid]["bar"]
        pillar_chips.append(
            f'<button type="button" class="pillar-chip" data-cat="{E(pid)}" title="Filter {E(p["label"])}">'
            f'{cat_glyph_svg(pid, 12, col_bar)}'
            f'<span class="p-name">{E(p["label"])}</span>'
            f'<span class="p-pct" style="color:{col_ink}">{int(p["share_pct"])}%</span>'
            f'<span class="p-cnt">({int(p["trend_count"])})</span>'
            f"</button>"
        )

    # Zone 2b lane headers (baseline aligned with VELOC.)
    lane_hdrs = ['<div class="z2-rail-hdr">VELOC.</div>']
    for p in pillars:
        pid = p["id"]
        col_ink = CAT_COLORS[pid]["ink"]
        col_bar = CAT_COLORS[pid]["bar"]
        lane_hdrs.append(
            f'<div class="lane-hdr" style="color:{col_ink};border-bottom-color:{col_bar}">'
            f'{cat_glyph_svg(pid, 12, col_bar)}<span>{E(p["label"])}</span></div>'
        )

    # Zone 3A #1 Hero
    h_cat = hero["category"]
    h_stage_lbl, h_stage_fg, h_stage_bg = STAGE_META.get(hero["stage"], ("BREAKING", "#9E1F28", "#F4DDE0"))
    h_fams = set((hero.get("cross_source") or {}).get("families") or [])
    h_fc = int((hero.get("cross_source") or {}).get("family_count", len(h_fams)))
    pips_html = []
    for fam in FAMILIES:
        on = fam in h_fams
        style = (
            'background:#3D3832;border-color:#3D3832;color:#FFFDF9'
            if on
            else ""
        )
        pips_html.append(f'<span class="fam-pip{" on" if on else ""}" style="{style}" title="{E(fam)}">{FAMILY_SHORT_LABELS[fam]}</span>')

    hero_html = f"""
    <article class="hero-card" data-story-id="{E(hero['id'])}" data-cat="{E(h_cat)}" tabindex="0">
      <div class="hero-top">
        <div class="hero-badges">
          <span class="hero-rank-pill">#1 LEAD</span>
          <span class="hero-kicker">{E(hero['kicker'])}</span>
        </div>
        <div class="hero-badges">
          <span class="m-cat-tag" style="color:{CAT_COLORS[h_cat]['ink']}">{cat_glyph_svg(h_cat, 11, CAT_COLORS[h_cat]['bar'])}{E(PILLAR_LABELS[h_cat])}</span>
          <span class="stage-pill" style="color:{h_stage_fg};background:{h_stage_bg}">{stage_glyph_svg(hero['stage'], h_stage_fg)}{E(h_stage_lbl)}</span>
        </div>
      </div>
      <div class="hero-body">
        <h2 class="hero-headline">{E(hero['headline'])}</h2>
        <p class="hero-why">{E(hero['why_it_matters'])}</p>
      </div>
      <div class="hero-foot">
        <div class="hero-heat-wrap">
          {render_heat_bar_svg(int(hero['heat']), '#B8292F', width=152, height=11)}
          <span class="hero-heat-num">{int(hero['heat'])}</span>
          <span class="hero-metric">{E(hero['key_metric'])}</span>
        </div>
        <div class="family-pips-wrap" aria-label="Source channels">
          <span class="fam-lbl">CHANNELS {h_fc}/5</span>
          <div class="family-pips">{"".join(pips_html)}</div>
        </div>
      </div>
    </article>
    """

    # Zone 3B Ranked Matrix (#2..#N)
    rows_html = []
    for t in matrix_trends:
        cat = t["category"]
        c_ink = CAT_COLORS[cat]["ink"]
        c_bar = CAT_COLORS[cat]["bar"]
        st_lbl, st_fg, st_bg = STAGE_META.get(t["stage"], ("HEATING", "#144B37", "#DCECE5"))
        fc = int((t.get("cross_source") or {}).get("family_count", 1))
        days_act = int((t.get("delta") or {}).get("days_active", 1))
        day_bit = f"<span>·</span><span>DAY {days_act}</span>" if days_act >= 2 else ""
        rows_html.append(
            f"""
            <article class="matrix-row" data-story-id="{E(t['id'])}" data-cat="{E(cat)}" tabindex="0">
              <div class="m-rank-col">
                <span class="m-rank-num" style="color:{c_ink}">{int(t['rank']):02d}</span>
                <span class="m-cat-dot" style="background:{c_bar}"></span>
              </div>
              <div class="m-copy-col">
                <div class="m-meta-line">
                  <span class="m-cat-tag" style="color:{c_ink}">{cat_glyph_svg(cat, 10, c_bar)}{E(PILLAR_LABELS[cat])}</span>
                  <span>·</span>
                  <span>{E(t['key_metric'])}</span>
                  {day_bit}
                </div>
                <div class="m-headline">{E(t['headline'])}</div>
                <div class="m-why">{E(t['why_it_matters'])}</div>
              </div>
              <div class="m-stat-col">
                <div class="m-bar-line">
                  {render_heat_bar_svg(int(t['heat']), c_bar, width=102, height=11)}
                  <span class="m-heat-val">{int(t['heat'])}</span>
                </div>
                <div class="m-stage-line">
                  <span class="m-fam-ratio">{fc}/5 ch</span>
                  <span class="stage-pill" style="color:{st_fg};background:{st_bg}">{stage_glyph_svg(t['stage'], st_fg)}{E(st_lbl)}</span>
                </div>
              </div>
            </article>
            """
        )

    # Band 4: Compact 4-Slot Grounded Radar Strip (all 4 top bars encode pillar color; crisp 90-deg via --slot-accent)
    radar_html = []
    for r in radar:
        slot = r["slot"]
        cat = r.get("category", "industry")
        c_bar = CAT_COLORS.get(cat, CAT_COLORS["industry"])["bar"]
        kicker = r.get("kicker") or RADAR_KICKERS.get(slot, slot.upper())
        if slot == "figure":
            radar_html.append(
                f"""
                <article class="radar-slot" data-radar-slot="{E(slot)}" style="--slot-accent:{c_bar}" tabindex="0">
                  <div class="radar-top">
                    <span class="radar-kicker">{cat_glyph_svg(cat, 10, c_bar)}{E(kicker)}</span>
                    <span class="radar-metric">{E(r.get('source_label', ''))}</span>
                  </div>
                  <div class="radar-figure-row"><span class="radar-big-figure">{E(r.get('big_figure', ''))}</span></div>
                  <div class="radar-note">{E(r.get('note', ''))}</div>
                </article>
                """
            )
        else:
            radar_html.append(
                f"""
                <article class="radar-slot" data-radar-slot="{E(slot)}" style="--slot-accent:{c_bar}" tabindex="0">
                  <div class="radar-top">
                    <span class="radar-kicker">{cat_glyph_svg(cat, 10, c_bar)}{E(kicker)}</span>
                    <span class="radar-metric">{E(r.get('metric', ''))}</span>
                  </div>
                  <div class="radar-title">{E(r.get('title', ''))}</div>
                  <div class="radar-note">{E(r.get('note', ''))}</div>
                </article>
                """
            )

    total_feeds = int(sh["ok"]) + int(sh["degraded"]) + int(sh["unavailable"])
    health_warn = int(sh["unavailable"]) > 0 or int(sh["degraded"]) > 0
    unavail_note = ""
    if int(sh["unavailable"]) > 0:
        unavail_note = f" ({int(sh['unavailable'])} offline)"
    elif int(sh["degraded"]) > 0:
        unavail_note = f" ({int(sh['degraded'])} degraded)"

    disp_date = format_display_date(edition["edition_date"])
    loc_ts = format_local_timestamp(edition["generated_at"], edition.get("timezone", "UTC"))
    ed_num = int(edition.get("edition_number", 1))
    win_h = int(edition.get("window_hours", 48))
    min_h = min(int(t["heat"]) for t in trends)
    max_h = max(int(t["heat"]) for t in trends)
    r_min_px = bubble_radius(min_h)
    r_max_px = bubble_radius(max_h)
    key_r_max = 7.4
    key_r_min = round(key_r_max * (r_min_px / r_max_px), 2)

    lemma_txt = str(load_config().get("lemma") or "").strip()
    lemma_html = f'<span class="footer-lemma">{E(lemma_txt)}</span>' if lemma_txt else ""
    sources_str = str(sh.get("source_label") or "HN · HUGGINGFACE · GITHUB · ARXIV · LAB & TECH RSS")
    feed_mode = "ARCHIVES" if sh.get("mode") == "historical_backfill" else "FEEDS LIVE"
    safe_json = json.dumps(edition, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:;">
<title>{E(mh['title'])} — {E(edition['edition_date'])}</title>
<style>{CSS}</style>
</head>
<body>
<div class="stage-wrap">
  <div class="interactive-bar interactive-only">
    <span>INTERACTIVE EDITION · Click any bubble, headline, or radar card for source links · Click a pillar to filter</span>
    <span><a href="../../../../README.md">Archive</a></span>
  </div>
  <div class="poster-scale-box">
    <main class="poster" id="poster">
      <div class="top-notch-bar" aria-hidden="true"></div>

      <header class="band-masthead">
        <div class="mast-left">
          <div class="mast-top-row">
            <span class="mast-kicker">{E(mh['kicker'])}</span>
            <span class="mast-meta">{E(disp_date)} · ED. #{ed_num:03d} · {win_h}H WINDOW</span>
          </div>
          <div class="mast-title-row">
            <h1 class="mast-title">{E(mh['title'])}</h1>
            <span class="mast-deck">{E(mh['tagline'])}</span>
          </div>
        </div>
        <div aria-hidden="true"></div>
        <div class="mast-right">
          <div class="mood-stamp">
            <span class="mood-stamp-eye">DAY'S THEME</span>
            <span class="mood-stamp-val">{E(mh['mood_label'])}</span>
          </div>
          <div class="mast-gauge">
            <div class="gauge-eye-row">
              <span class="mood-stamp-eye">AI PULSE INDEX</span>
              <span class="gauge-sub">{E(mh['pulse_delta_label'])}</span>
            </div>
            <div class="gauge-top">
              <div class="gauge-score-wrap">
                <span class="gauge-num">{int(mh['pulse_index'])}</span>
                <span class="gauge-band">{E(mh['pulse_band'])}</span>
              </div>
              {mood_svg}
            </div>
          </div>
        </div>
      </header>

      <div class="gap-1"></div>

      <section class="band-pulse" aria-label="Category pulse distribution">
        <div class="pulse-hdr">
          <span class="pulse-legend-title">TOP-{len(trends)} HEAT SHARE BY PILLAR · (N) = RANKED STORIES</span>
          <span class="pulse-hdr-sub">TOTAL TOP-{len(trends)} HEAT = {sum(int(t['heat']) for t in trends)} · 5 STACK PILLARS</span>
        </div>
        {pulse_bar_svg}
      </section>

      <div class="gap-2"></div>

      <section class="band-main">
        <div class="zone-landscape">
          <div class="z2-header">
            <span class="section-kicker">SIGNAL LANDSCAPE · PILLAR × 24H VELOCITY</span>
            <span class="z2-deck">H = HEAT · v = 24H VELOCITY · INNER RING = SOURCE CHANNELS</span>
          </div>
          <div class="z2-lanes">{"".join(lane_hdrs)}</div>
          <div class="z2-plot">{landscape_svg}</div>
          <div class="z2-key">
            <div class="key-group">
              <span class="key-item">
                <svg width="38" height="18" viewBox="0 0 38 18" aria-hidden="true">
                  <circle cx="8" cy="9" r="{key_r_min}" fill="#E3DACB" stroke="#585148" stroke-width="1.3"/>
                  <circle cx="27" cy="9" r="{key_r_max}" fill="#E3DACB" stroke="#585148" stroke-width="1.3"/>
                </svg>
                AREA ∝ HEAT ({min_h} vs {max_h})
              </span>
              <span class="key-item">
                <svg width="17" height="17" viewBox="0 0 17 17" aria-hidden="true">
                  <circle cx="8.5" cy="8.5" r="7" fill="#E3DACB" stroke="#585148" stroke-width="1.3"/>
                </svg>
                1 CH
              </span>
              <span class="key-item">
                <svg width="17" height="17" viewBox="0 0 17 17" aria-hidden="true">
                  <circle cx="8.5" cy="8.5" r="7" fill="#E3DACB" stroke="#585148" stroke-width="1.3"/>
                  <circle cx="8.5" cy="8.5" r="4.4" fill="none" stroke="#2F2B26" stroke-width="1.35" stroke-dasharray="2.5 1.8"/>
                </svg>
                2–3 CH
              </span>
              <span class="key-item">
                <svg width="17" height="17" viewBox="0 0 17 17" aria-hidden="true">
                  <circle cx="8.5" cy="8.5" r="7" fill="#E3DACB" stroke="#585148" stroke-width="1.3"/>
                  <circle cx="8.5" cy="8.5" r="4.4" fill="none" stroke="#2F2B26" stroke-width="1.35"/>
                </svg>
                4–5 CH
              </span>
              <span class="key-item">
                <svg width="13" height="13" viewBox="0 0 13 13" aria-hidden="true">
                  <circle cx="6.5" cy="6.5" r="4.2" fill="#585148" fill-opacity="0.38" stroke="#585148" stroke-width="0.9"/>
                </svg>
                {len(ambient_nodes)} RUNNER-UPS
              </span>
            </div>
            <span>COLOR = PILLAR · VERMILION = EDITORIAL FOCUS</span>
          </div>
        </div>

        <div class="main-gutter" aria-hidden="true"></div>

        <div class="zone-editorial">
          {hero_html}
          <div class="z3-divider" aria-hidden="true"></div>
          <div class="zone-matrix">
            <div class="matrix-hdr">
              <span class="section-kicker">RANKED SIGNALS · #2–#{len(trends)}</span>
              <span class="matrix-hdr-right">HEAT SCORE · CHANNELS · STAGE</span>
            </div>
            <div class="matrix-rows">{"".join(rows_html)}</div>
          </div>
        </div>
      </section>

      <div class="gap-3" aria-hidden="true"></div>

      <section class="band-radar" aria-label="Daily builder radar">{"".join(radar_html)}</section>

      <footer class="band-footer">
        <div class="footer-left">
          <span class="health-dot{' warn' if health_warn else ''}" aria-hidden="true"></span>
          <span>{int(sh['ok'])}/{total_feeds} {feed_mode}{E(unavail_note)}</span>
          <span>·</span>
          <span>{int(sh['web_search_queries'])} WEB CHECKS</span>
          <span>·</span>
          <span>{int(sh['total_raw_signals'])} SIGNALS → {int(sh['total_clusters'])} CLUSTERS</span>
        </div>
        {lemma_html}
        <div class="footer-right">
          <span>SOURCES: {E(sources_str)}</span>
          <span>·</span>
          <span>{E(loc_ts)}</span>
        </div>
      </footer>
    </main>
  </div>
</div>

<div class="amb-tooltip interactive-only" id="amb-tooltip" role="tooltip"></div>
<div class="drawer-backdrop interactive-only" id="drawer-backdrop"></div>
<aside class="evidence-drawer interactive-only" id="evidence-drawer" aria-label="Story evidence drawer">
  <button type="button" class="drawer-close" id="drawer-close">ESC · CLOSE</button>
  <div id="drawer-body"></div>
</aside>

<script id="edition-data" type="application/json">{safe_json}</script>
<script>{JS}</script>
</body>
</html>
"""


def export_png(html_path: Path, png_path: Path, browser: Any | None = None) -> None:
    if browser is not None:
        page = browser.new_page(viewport={"width": 1920, "height": 1080}, device_scale_factor=2)
        page.goto(html_path.resolve().as_uri(), wait_until="load")
        page.evaluate("() => document.documentElement.classList.add('export-png')")
        page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
        page.screenshot(path=str(png_path), full_page=False, clip={"x": 0, "y": 0, "width": 1920, "height": 1080})
        page.close()
        return

    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        br = p.chromium.launch()
        try:
            export_png(html_path, png_path, browser=br)
        finally:
            br.close()


def render_edition_day(
    edition: dict[str, Any],
    force: bool = False,
    skip_png: bool = False,
    browser: Any | None = None,
) -> tuple[Path, Path, Path]:
    """Render 16:9 broadsheet directly into editions/YYYY/MM/DD/ (+ lightweight thumbnail)."""
    day = edition["edition_date"]
    day_dir = edition_dir(day)
    day_dir.mkdir(parents=True, exist_ok=True)

    ed_json_out = day_dir / "edition.json"
    html_out = day_dir / "edition.html"
    png_out = day_dir / "edition.png"
    thumb_out = day_dir / "thumbs" / "edition.jpg"

    if html_out.exists() and not force:
        raise FileExistsError(f"Edition already exists: {html_out} (pass --force to re-render)")

    write_json(ed_json_out, edition)
    html_text = render_html(edition)
    html_out.write_text(html_text, encoding="utf-8")

    if not skip_png:
        export_png(html_out, png_out, browser=browser)
        make_thumbnail(png_out, thumb_out, width=480, height=270, quality=82, browser=browser)

    return ed_json_out, html_out, png_out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render edition.json to editions/YYYY/MM/DD/ (16:9 + LinkedIn 4:5).")
    parser.add_argument("input_path", help="Directory containing edition.json, or path to edition.json")
    parser.add_argument("--force", action="store_true", help="Overwrite existing edition artifacts for that date")
    parser.add_argument("--no-png", action="store_true", help="Skip Playwright PNG export (HTML only)")
    parser.add_argument("--no-linkedin", action="store_true", help="Skip 4:5 LinkedIn portrait variant")
    parser.add_argument("--no-readme", action="store_true", help="Skip automatic README hierarchy rebuild")
    args = parser.parse_args(argv)

    inp = Path(args.input_path).expanduser().resolve()
    ed_path = inp if inp.is_file() else (inp / "edition.json")
    if not ed_path.is_file():
        print(f"ERROR: missing {ed_path}", file=sys.stderr)
        return 1

    edition = json.loads(ed_path.read_text(encoding="utf-8"))
    day = edition["edition_date"]
    rdir = run_dir_for_date(day)
    rdir.mkdir(parents=True, exist_ok=True)

    _, html_out, png_out = render_edition_day(edition, force=args.force, skip_png=args.no_png)

    li_png_out: Path | None = None
    if not args.no_linkedin:
        import render_linkedin  # local sibling module

        _, li_png_out, _ = render_linkedin.render_linkedin_day(
            edition, run_dir=rdir, force=args.force, skip_png=args.no_png
        )

    if not args.no_readme:
        try:
            import build_readmes  # local sibling module

            build_readmes.build_all_readmes()
        except Exception as exc:
            print(f"WARN: README rebuild skipped: {exc}", file=sys.stderr)

    print(f"EDITION_DIR={edition_dir(day)}")
    print(f"HTML={html_out}")
    if not args.no_png:
        print(f"PNG={png_out}")
        if li_png_out:
            print(f"LINKEDIN_PNG={li_png_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
