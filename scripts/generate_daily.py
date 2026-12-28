#!/usr/bin/env python3
"""One-command end-to-end daily AI Trends graphics generator.

Pipeline:
  1. Fetch live signals from all 23 configured public feeds (scripts/fetch.py -> .runs/YYYY/MM/DD/)
  2. Curate a schema-v1.0, provenance-verified edition.json (zero-key deterministic curator,
     with optional Gemini API editorial headline polish when GEMINI_API_KEY is set)
  3. Render both publication-grade graphics in one Playwright Chromium session:
       - editions/YYYY/MM/DD/edition.png       (3840x2160 16:9 broadsheet + edition.html + thumbs/edition.jpg)
       - editions/YYYY/MM/DD/linkedin.png      (2160x2700 4:5 #03 Swiss Monolith + linkedin-caption.txt + thumbs/linkedin.jpg)
  4. Verify all 14 automated visual, mobile-typography, and provenance gates (G1-G7 + L1-L7)
  5. Rebuild the hierarchical GitHub README archive and run scripts/audit_repo.py
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import math
import os
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
import audit_repo  # noqa: E402
import backfill  # noqa: E402
import build_readmes  # noqa: E402
import fetch as fetch_mod  # noqa: E402
import render as render_mod  # noqa: E402
import render_linkedin as render_li_mod  # noqa: E402
import verify as verify_mod  # noqa: E402
from common import (  # noqa: E402
    PILLAR_LABELS,
    PILLAR_ORDER,
    RADAR_KICKERS,
    edition_dir,
    format_iso_utc,
    is_safe_https_url,
    list_committed_editions,
    load_config,
    load_history,
    local_now,
    next_edition_number,
    now_utc,
    run_dir_for_date,
    slugify,
    write_json,
)


def _norm_url(url: str) -> str:
    """Normalize a URL for dedup (case-insensitive scheme/host, no trailing slash or fragment)."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        p = urllib.parse.urlsplit(raw)
    except ValueError:
        return raw
    if not p.scheme or not p.netloc:
        return raw
    return urllib.parse.urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), p.query, ""))


def _featured_keys(doc: dict[str, Any]) -> tuple[set[str], set[str]]:
    """Collect (normalized_urls, cluster_ids) featured in an edition's trends, radar, and ambient."""
    cids: set[str] = set()
    urls: set[str] = set()
    for t in doc.get("trends") or []:
        for cid in (t.get("provenance") or {}).get("cluster_ids") or []:
            if cid:
                cids.add(str(cid))
        for s in t.get("sources") or []:
            u = _norm_url(s.get("url") or "")
            if u:
                urls.add(u)
        u = _norm_url(t.get("url") or "")
        if u:
            urls.add(u)
    for r in doc.get("radar") or []:
        for cid in (r.get("provenance") or {}).get("cluster_ids") or []:
            if cid:
                cids.add(str(cid))
        u = _norm_url(r.get("url") or "")
        if u:
            urls.add(u)
    for a in doc.get("ambient_signals") or []:
        cid = str(a.get("cluster_id") or "")
        if cid:
            cids.add(cid)
        for cid in (a.get("provenance") or {}).get("cluster_ids") or []:
            if cid:
                cids.add(str(cid))
        u = _norm_url(a.get("url") or "")
        if u:
            urls.add(u)
    return urls, cids


def _recent_featured(before_date: str, lookback_days: int = 10) -> tuple[set[str], set[str]]:
    """Return (normalized_urls, cluster_ids) already featured in recent committed editions."""
    urls: set[str] = set()
    cids: set[str] = set()
    cutoff = (dt.date.fromisoformat(before_date) - dt.timedelta(days=lookback_days)).isoformat()
    for day, path in list_committed_editions():
        if cutoff <= day < before_date:
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            u, c = _featured_keys(doc)
            urls |= u
            cids |= c
    return urls, cids


def _live_sig_metric(sig: dict[str, Any]) -> tuple[str, str]:
    """Return (short_bubble_metric, ledger_key_metric) for any live signal source."""
    src = str(sig.get("source") or "")
    m = sig.get("metrics") or {}
    if src in ("hn_top", "hn_recent", "hn_archive"):
        pts = int(m.get("points") or 0)
        cmts = int(m.get("comments") or 0)
        return f"{pts} HN", backfill.smart_trim(f"{pts} HN · {cmts} cmt", 22)
    if src == "hf_papers":
        up = int(m.get("upvotes") or 0)
        return f"{up} HF", backfill.smart_trim(f"{up} HF upvotes", 22)
    if src in ("hf_models", "hf_trending"):
        likes = int(m.get("likes") or 0)
        return f"{backfill._fmt_k(likes)} HF", backfill.smart_trim(f"{backfill._fmt_k(likes)} HF likes", 22)
    if src in ("gh_repos", "gh_archive"):
        stars = int(m.get("stars") or 0)
        return f"{backfill._fmt_k(stars)} GH", backfill.smart_trim(f"{backfill._fmt_k(stars)} GH stars", 22)
    pub = backfill._domain_publisher(str(sig.get("url") or ""))
    ml = backfill.clean_text(str(sig.get("metric_label") or pub))
    return backfill.smart_trim(pub, 10), backfill.smart_trim(ml or pub, 22)


def _live_why_it_matters(cluster: dict[str, Any], is_hero: bool) -> str:
    max_c, max_w = (82, 13) if is_hero else (60, 9)
    sig0 = cluster["signals"][0]
    desc = backfill._sig_desc(sig0)
    pub = backfill._domain_publisher(sig0["url"])
    src = str(sig0.get("source") or "")
    m = sig0.get("metrics") or {}

    if desc and len(desc) >= 26 and backfill.is_mostly_english(desc):
        first_sent = re.split(r"(?<=[.!?])\s+", desc)[0].strip()
        if len(first_sent) >= 22:
            trimmed = backfill.smart_trim(first_sent, max_c - 1, max_w)
            if trimmed and not trimmed.endswith((".", "!", "?")):
                trimmed += "."
            return trimmed

    if src in ("hn_top", "hn_recent", "hn_archive"):
        pts = int(m.get("points") or 0)
        cmts = int(m.get("comments") or 0)
        base = f"Drew {pts} points and {cmts} comments across {pub} and Hacker News." if is_hero else f"{pts} HN pts and {cmts} replies via {pub}."
    elif src == "hf_papers":
        up = int(m.get("upvotes") or 0)
        base = f"Top-voted research paper on Hugging Face with {up} community upvotes." if is_hero else f"Featured Hugging Face paper with {up} upvotes."
    elif src in ("hf_models", "hf_trending"):
        likes = int(m.get("likes") or 0)
        base = f"Trending Hugging Face release reaching {backfill._fmt_k(likes)} community likes." if is_hero else f"Trending on Hugging Face with {backfill._fmt_k(likes)} likes."
    elif src in ("gh_repos", "gh_archive"):
        stars = int(m.get("stars") or 0)
        base = f"Fast-rising open-source AI repo reaching {backfill._fmt_k(stars)} GitHub stars." if is_hero else f"Open-source AI repo at {backfill._fmt_k(stars)} GitHub stars."
    else:
        fams = len(set(cluster.get("families") or ["press"]))
        base = f"Reported by {pub} across {fams} independent AI source channels." if is_hero else f"Covered by {pub} in today's AI briefing."

    out = backfill.smart_trim(base, max_c, max_w)
    if out and not out.endswith((".", "!", "?")):
        out += "."
    return out


def _extract_live_figure(
    clusters: list[dict[str, Any]],
    day: str,
    used_urls: set[str],
    used_cids: set[str] | None = None,
    recent_urls: set[str] | None = None,
    recent_cids: set[str] | None = None,
) -> dict[str, Any]:
    d = dt.date.fromisoformat(day)
    day_lbl = f"{d.strftime('%b')} {d.day}"
    money_re = re.compile(r"\$\d+(?:\.\d+)?[BMKT]\b")
    used_urls_norm = {_norm_url(u) for u in used_urls}
    excluded_cids = {str(c) for c in (used_cids or set())}
    excluded_cids |= {str(c) for c in (recent_cids or set())}
    excluded_urls = used_urls_norm | {_norm_url(u) for u in (recent_urls or set())}

    def _skip(c: dict[str, Any]) -> bool:
        if str(c.get("cluster_id") or "") in excluded_cids:
            return True
        return any(_norm_url(s.get("url") or "") in excluded_urls for s in (c.get("signals") or []))

    # 1. Real monetary figure from lab/press/HN clusters
    for c in clusters[:20]:
        sig0 = c["signals"][0]
        if sig0["source"] in ("gh_repos", "gh_archive") or _skip(c):
            continue
        title = backfill.strip_hn_chrome(c["canonical_title"])
        m = money_re.search(title)
        if m and len(m.group(0)) <= 10:
            pub = backfill._domain_publisher(sig0["url"])
            note = backfill.smart_trim(title, 54, 9)
            if note and not note.endswith("."):
                note += "."
            pnote = backfill.smart_trim(title, 44, 7)
            if pnote and not pnote.endswith("."):
                pnote += "."
            return {
                "slot": "figure",
                "kicker": RADAR_KICKERS["figure"],
                "big_figure": m.group(0),
                "note": note,
                "plain_note": pnote,
                "source_label": backfill.smart_trim(f"{pub} · {day_lbl}", 22),
                "category": c["suggested_category"],
                "url": sig0["url"],
                "detail": backfill.clean_text(title),
                "provenance": {"origin": "feeds", "cluster_ids": [c["cluster_id"]]},
            }

    # 2. Highest-scored HN story of the day
    hn_clusters = [c for c in clusters if not _skip(c) and any(s["source"] in ("hn_top", "hn_recent") for s in c["signals"])]
    if hn_clusters:
        top_hn = max(hn_clusters, key=lambda c: int((c["signals"][0].get("metrics") or {}).get("points") or 0))
        sig = top_hn["signals"][0]
        pts = int((sig.get("metrics") or {}).get("points") or 0)
        if pts >= 150:
            title = backfill.strip_hn_chrome(top_hn["canonical_title"])
            fig = f"{pts} pts" if pts < 1000 else f"{pts / 1000:.1f}k pts"
            note = backfill.smart_trim(f"Hacker News points on {backfill.smart_trim(title, 30, 5)}.", 54, 9)
            pnote = backfill.smart_trim(f"Top AI discussion: {backfill.smart_trim(title, 26, 4)}.", 44, 7)
            return {
                "slot": "figure",
                "kicker": RADAR_KICKERS["figure"],
                "big_figure": fig,
                "note": note,
                "plain_note": pnote,
                "source_label": f"HN · {day_lbl}",
                "category": top_hn["suggested_category"],
                "url": sig["url"],
                "detail": f"Reached {pts} points on Hacker News: {title}",
                "provenance": {"origin": "feeds", "cluster_ids": [top_hn["cluster_id"]]},
            }

    # 3. Highest-liked Hugging Face model/space or GitHub repo
    hf_models = [c for c in clusters if not _skip(c) and any(s["source"] in ("hf_models", "hf_trending") for s in c["signals"])]
    if hf_models:
        top_m = max(hf_models, key=lambda c: int((c["signals"][0].get("metrics") or {}).get("likes") or 0))
        sig = top_m["signals"][0]
        likes = int((sig.get("metrics") or {}).get("likes") or 0)
        name = backfill.strip_hn_chrome(top_m["canonical_title"]).split(":")[0].split("/")[-1]
        return {
            "slot": "figure",
            "kicker": RADAR_KICKERS["figure"],
            "big_figure": f"{backfill._fmt_k(likes)}",
            "note": backfill.smart_trim(f"Hugging Face likes for {name}.", 54, 9),
            "plain_note": backfill.smart_trim(f"Hugging Face likes on {name}.", 44, 7),
            "source_label": f"HF · {day_lbl}",
            "category": top_m["suggested_category"],
            "url": sig["url"],
            "detail": f"{name} reached {likes:,} likes on Hugging Face.",
            "provenance": {"origin": "feeds", "cluster_ids": [top_m["cluster_id"]]},
        }

    c0 = next((c for c in clusters if not _skip(c)), clusters[0])
    sig0 = c0["signals"][0]
    return {
        "slot": "figure",
        "kicker": RADAR_KICKERS["figure"],
        "big_figure": f"{len(clusters)}",
        "note": "Distinct AI topic clusters tracked across live feeds.",
        "plain_note": f"{len(clusters)} distinct AI developments tracked today.",
        "source_label": f"Live · {day_lbl}",
        "category": c0["suggested_category"],
        "url": sig0["url"],
        "detail": f"{len(clusters)} AI topic clusters identified.",
        "provenance": {"origin": "feeds", "cluster_ids": [c0["cluster_id"]]},
    }


def curate_live_edition(
    raw_doc: dict[str, Any],
    fetch_log: dict[str, Any],
    edition_date: str,
    edition_number: int | None = None,
) -> dict[str, Any]:
    """Deterministically curate a schema-v1.0 edition.json from live 23-feed fetch.py output."""
    cfg = load_config()
    tz_name = str(cfg.get("timezone", "Europe/Madrid"))
    ed_num = edition_number if edition_number is not None else next_edition_number(edition_date)

    # Filter to valid HTTPS, mostly-English clusters
    clusters = [
        c
        for c in (raw_doc.get("clusters") or [])
        if c.get("signals")
        and is_safe_https_url(c["signals"][0].get("url"))
        and backfill.is_mostly_english(str(c.get("canonical_title") or ""))
    ]
    if len(clusters) < 5:
        raise RuntimeError(f"Insufficient English HTTPS clusters to curate edition ({len(clusters)} < 5)")

    # Deduplicate near-identical titles
    candidates: list[dict[str, Any]] = []
    seen_norm: set[str] = set()
    for c in clusters:
        norm = re.sub(r"[^a-z0-9]+", "", backfill.strip_hn_chrome(c["canonical_title"]).lower())[:28]
        if norm in seen_norm:
            continue
        seen_norm.add(norm)
        candidates.append(c)

    # Rank prioritizing cross-source consensus, lab announcements, and strong community engagement
    def _rank_key(c: dict[str, Any]) -> tuple[float, int]:
        fams = set(c.get("families") or [])
        bonus = 0.0
        if "lab" in fams:
            bonus += 14.0
        if "community" in fams:
            bonus += 10.0
        if "press" in fams:
            bonus += 6.0
        if len(fams) >= 2:
            bonus += 14.0 * (len(fams) - 1)
        return (float(c.get("raw_heat", 50)) + bonus, int(c.get("signal_count", 1)))

    ranked_pool = sorted(candidates, key=_rank_key, reverse=True)

    recent_urls, recent_cids = _recent_featured(edition_date)

    def _cluster_urls(c: dict[str, Any]) -> set[str]:
        return {
            u
            for u in (_norm_url(s.get("url") or "") for s in (c.get("signals") or []))
            if u
        }

    def _cluster_is_recent(c: dict[str, Any]) -> bool:
        if str(c.get("cluster_id") or "") in recent_cids:
            return True
        return bool(_cluster_urls(c) & recent_urls)

    # Select up to 7 diverse trends (cap any single pillar at 2 when pool is broad),
    # preferring stories not already featured in the last few editions.
    selected: list[dict[str, Any]] = []
    cat_counts: Counter[str] = Counter()
    used_cids: set[str] = set()
    used_urls_today: set[str] = set()

    def _fill_trends(pool: list[dict[str, Any]]) -> None:
        nonlocal used_urls_today
        for cap in (2, 3, 7):
            for c in pool:
                if len(selected) >= 7:
                    break
                if c["cluster_id"] in used_cids:
                    continue
                cu = _cluster_urls(c)
                if cu & used_urls_today:
                    continue
                cat = c["suggested_category"]
                if cat_counts[cat] >= cap:
                    continue
                selected.append(c)
                cat_counts[cat] += 1
                used_cids.add(c["cluster_id"])
                used_urls_today |= cu
            if len(selected) >= 7:
                break

    fresh_pool = [c for c in ranked_pool if not _cluster_is_recent(c)]
    _fill_trends(fresh_pool)
    if len(selected) < 7:
        _fill_trends(ranked_pool)

    # Descending heat curve
    lead_raw = float(selected[0].get("raw_heat", 82))
    lead_heat = min(96, max(82, int(round(lead_raw + 6))))
    heats: list[int] = []
    cur_h = lead_heat
    for idx in range(len(selected)):
        if idx == 0:
            heats.append(cur_h)
        else:
            cur_h = max(48, cur_h - (4 + (idx % 3)))
            heats.append(cur_h)

    history = load_history(before_date=edition_date, window_days=int(cfg.get("history_days", 14)))
    hist_trends = history.get("trends") or {}
    trends: list[dict[str, Any]] = []
    high_vel_count = 0

    for idx, (c, heat) in enumerate(zip(selected, heats), start=1):
        sig0 = c["signals"][0]
        raw_title = backfill.strip_hn_chrome(c["canonical_title"])
        rname = backfill._sig_repo_name(sig0)
        if sig0["source"] in ("gh_repos", "gh_archive") and rname:
            desc = backfill._sig_desc(sig0)
            hl_src = f"{rname.split('/')[-1]}: {desc}" if desc else rname
        else:
            hl_src = raw_title

        is_hero = idx == 1
        hl = backfill.smart_trim(hl_src, 56 if is_hero else 42, 9 if is_hero else 7)
        why = _live_why_it_matters(c, is_hero=is_hero)
        plain_hl = backfill._make_plain_headline(hl_src, is_hero=is_hero)
        plain_sum = backfill.smart_trim(why, 96, 15) if is_hero else backfill.smart_trim(why, 72, 11)
        bl = backfill._make_bubble_label(raw_title, sig0)

        raw_vel = int(c.get("raw_velocity", 65))
        if idx <= 2:
            vel = max(76, min(94, raw_vel if raw_vel >= 72 else 88 - idx * 4))
        elif idx <= 4:
            vel = max(60, min(86, raw_vel))
        else:
            vel = max(40, min(68, raw_vel if raw_vel <= 68 else 64 - (idx - 4) * 5))
        cat_now = c["suggested_category"]
        same_cat_vels = [int(pt["velocity"]) for pt in trends if pt["category"] == cat_now]
        for _ in range(4):
            if any(abs(vel - pv) < 11 for pv in same_cat_vels):
                vel = min(92, vel + 12) if vel < 62 else max(40, vel - 12)
        if vel >= 70:
            high_vel_count += 1

        if vel >= 84 and idx <= 2:
            stage = "breaking" if idx == 1 and heat >= 90 else "surging"
        elif vel >= 70:
            stage = "surging"
        elif vel >= 52:
            stage = "heating"
        else:
            stage = "emerging"

        tid = slugify(bl or hl, max_len=36)
        if any(t["id"] == tid for t in trends):
            tid = f"{tid}-{idx}"
        prev = hist_trends.get(tid) or hist_trends.get(c["cluster_id"])
        if isinstance(prev, dict) and prev.get("last_date") != edition_date:
            days_active = int(prev.get("days_active", 1)) + 1
            h_delta = int(heat) - int(prev.get("heat", heat))
            direction = "up" if h_delta > 2 else ("down" if h_delta < -2 else "flat")
            if days_active >= 2 and abs(h_delta) <= 4:
                stage = "sustained"
        else:
            days_active = 1
            h_delta = None
            direction = "new"

        bm_short, km = _live_sig_metric(sig0)
        fams = sorted(set(c["families"]))
        bm = backfill.smart_trim(f"H{heat} · {bm_short} · {len(fams)}/5", 21)

        sources_list = []
        seen_urls: set[str] = set()
        for s in c["signals"][:3]:
            u = s["url"]
            if u in seen_urls or not is_safe_https_url(u):
                continue
            seen_urls.add(u)
            sources_list.append(
                {
                    "label": backfill.smart_trim(backfill.strip_hn_chrome(s["title"]), 48, 8),
                    "publisher": backfill._domain_publisher(u),
                    "family": s["family"],
                    "url": u,
                    "metric_label": backfill.smart_trim(s.get("metric_label") or "", 24),
                }
            )

        t_obj: dict[str, Any] = {
            "id": tid,
            "rank": idx,
            "category": cat_now,
            "heat": heat,
            "velocity": vel,
            "raw_heat": int(c.get("raw_heat", heat)),
            "stage": stage,
            "delta": {"direction": direction, "heat_delta": h_delta, "days_active": days_active},
            "kicker": backfill._kicker_for(cat_now, sig0["source"]),
            "bubble_label": bl,
            "bubble_meta": bm,
            "headline": hl,
            "why_it_matters": why,
            "plain_headline": plain_hl,
            "key_metric": km,
            "detail": backfill._sig_desc(sig0) or raw_title,
            "cross_source": {
                "family_count": len(fams),
                "families": fams,
                "signal_count": int(c.get("signal_count", len(c["signals"]))),
            },
            "provenance": {"origin": "feeds", "cluster_ids": [c["cluster_id"]]},
            "sources": sources_list,
        }
        if plain_sum:
            t_obj["plain_summary"] = plain_sum
        trends.append(t_obj)

    # Ambient signals (up to 11 runner-ups), also preferring fresh stories
    fresh_ids = {c["cluster_id"] for c in fresh_pool}
    ambient_pool = fresh_pool + [c for c in ranked_pool if c["cluster_id"] not in fresh_ids]
    ambient: list[dict[str, Any]] = []
    for c in ambient_pool:
        if len(ambient) >= 11:
            break
        if c["cluster_id"] in used_cids:
            continue
        sig0 = c["signals"][0]
        if not is_safe_https_url(sig0["url"]):
            continue
        ambient.append(
            {
                "id": f"amb-{slugify(c['canonical_title'], 20)}-{len(ambient) + 1}",
                "category": c["suggested_category"],
                "velocity": max(10, min(32, int(round(c.get("raw_velocity", 40) * 0.35)))),
                "heat": max(38, min(74, int(c.get("raw_heat", 50)))),
                "headline": backfill.smart_trim(backfill.strip_hn_chrome(c["canonical_title"]), 58, 9),
                "metric_label": backfill.smart_trim(sig0.get("metric_label") or "", 22),
                "url": sig0["url"],
                "cluster_id": c["cluster_id"],
            }
        )
        used_cids.add(c["cluster_id"])
        used_urls_today |= _cluster_urls(c)

    # Builder Radar: 4 distinct slots ['repo', 'paper', 'model', 'figure'], never
    # repeating an item already shown in today's trends/ambient or recent editions.
    used_today: set[str] = set(used_urls_today)
    used_cids_today: set[str] = set(used_cids)

    def _pick(sources_pref: tuple[str, ...]) -> dict[str, Any]:
        def _ok(c: dict[str, Any], avoid_recent: bool) -> bool:
            if str(c.get("cluster_id") or "") in used_cids_today:
                return False
            cu = _cluster_urls(c)
            if cu & used_today:
                return False
            if avoid_recent and (str(c.get("cluster_id") or "") in recent_cids or (cu & recent_urls)):
                return False
            return True

        for c in clusters:
            if _ok(c, True) and any(s["source"] in sources_pref for s in c["signals"]):
                return c
        for c in clusters:
            if _ok(c, True):
                return c
        for c in clusters:
            if _ok(c, False) and any(s["source"] in sources_pref for s in c["signals"]):
                return c
        for c in clusters:
            if _ok(c, False):
                return c
        return clusters[0]

    def _mark_radar(c: dict[str, Any], s: dict[str, Any]) -> None:
        nonlocal used_today
        used_cids_today.add(str(c.get("cluster_id") or ""))
        used_today |= _cluster_urls(c)
        u = _norm_url(s.get("url") or "")
        if u:
            used_today.add(u)

    def _clean_title(name: str, fallback: str) -> str:
        n = (name or "").strip()
        if n:
            if len(n) <= 30:
                return n
            short = n.split("/")[-1]
            if len(short) <= 30:
                return short
        return backfill.smart_trim(fallback, 30, 5)

    c_repo = _pick(("gh_repos", "gh_archive"))
    s_repo = next((s for s in c_repo["signals"] if s["source"] in ("gh_repos", "gh_archive")), c_repo["signals"][0])
    _mark_radar(c_repo, s_repo)
    repo_note = backfill.smart_trim(backfill._sig_desc(s_repo) or backfill.strip_hn_chrome(c_repo["canonical_title"]), 54, 9)
    if repo_note and not repo_note.endswith("."):
        repo_note += "."

    c_paper = _pick(("hf_papers", "arxiv_rss"))
    s_paper = next((s for s in c_paper["signals"] if s["source"] in ("hf_papers", "arxiv_rss")), c_paper["signals"][0])
    _mark_radar(c_paper, s_paper)
    paper_note = backfill.smart_trim(backfill._sig_desc(s_paper) or "Highlighted research paper on Hugging Face.", 54, 9)
    if paper_note and not paper_note.endswith("."):
        paper_note += "."

    c_model = _pick(("hf_models", "hf_trending"))
    s_model = next((s for s in c_model["signals"] if s["source"] in ("hf_models", "hf_trending")), c_model["signals"][0])
    _mark_radar(c_model, s_model)
    model_name = backfill.strip_hn_chrome(s_model["title"]).split(":", 1)[0].replace("HF Model ", "").replace("HF Space ", "").strip()
    model_note = backfill.smart_trim(_live_why_it_matters(c_model, is_hero=False), 54, 9)

    fig_card = _extract_live_figure(
        clusters, edition_date, used_today, used_cids_today, recent_urls, recent_cids
    )

    radar = [
        {
            "slot": "repo",
            "kicker": RADAR_KICKERS["repo"],
            "title": _clean_title(backfill._sig_repo_name(s_repo), backfill.strip_hn_chrome(c_repo["canonical_title"])),
            "note": repo_note,
            "metric": _live_sig_metric(s_repo)[1],
            "category": "opensource",
            "url": s_repo["url"],
            "detail": backfill._sig_desc(s_repo) or s_repo["title"],
            "provenance": {"origin": "feeds", "cluster_ids": [c_repo["cluster_id"]]},
        },
        {
            "slot": "paper",
            "kicker": RADAR_KICKERS["paper"],
            "title": backfill.smart_trim(backfill.strip_hn_chrome(s_paper["title"]), 30, 5),
            "note": paper_note,
            "metric": _live_sig_metric(s_paper)[1],
            "category": "research",
            "url": s_paper["url"],
            "detail": backfill._sig_desc(s_paper) or s_paper["title"],
            "provenance": {"origin": "feeds", "cluster_ids": [c_paper["cluster_id"]]},
        },
        {
            "slot": "model",
            "kicker": RADAR_KICKERS["model"],
            "title": _clean_title(model_name, backfill.strip_hn_chrome(c_model["canonical_title"])),
            "note": model_note,
            "metric": _live_sig_metric(s_model)[1],
            "category": c_model["suggested_category"],
            "url": s_model["url"],
            "detail": backfill._sig_desc(s_model) or s_model["title"],
            "provenance": {"origin": "feeds", "cluster_ids": [c_model["cluster_id"]]},
        },
        fig_card,
    ]

    # Pillar shares summing strictly to 100
    sig_by_pillar = Counter(c["suggested_category"] for c in clusters)
    heat_by_pillar: Counter[str] = Counter()
    cnt_by_pillar: Counter[str] = Counter()
    for t in trends:
        heat_by_pillar[t["category"]] += int(t["heat"])
        cnt_by_pillar[t["category"]] += 1

    total_heat = sum(heat_by_pillar.values()) or 1
    raw_shares = {p: (heat_by_pillar[p] / total_heat) * 100.0 for p in PILLAR_ORDER}
    shares = {p: int(math.floor(raw_shares[p])) for p in PILLAR_ORDER}
    rem = 100 - sum(shares.values())
    for p in sorted(PILLAR_ORDER, key=lambda x: (raw_shares[x] - shares[x], heat_by_pillar[x]), reverse=True)[:rem]:
        shares[p] += 1

    pillars = [
        {
            "id": p,
            "label": PILLAR_LABELS[p],
            "share_pct": shares[p],
            "trend_count": cnt_by_pillar[p],
            "signal_count": max(cnt_by_pillar[p], sig_by_pillar[p]),
        }
        for p in PILLAR_ORDER
    ]
    dominant_pillar = max(PILLAR_ORDER, key=lambda p: (shares[p], cnt_by_pillar[p], sig_by_pillar[p]))

    avg_top = sum(int(t["heat"]) for t in trends[:5]) / max(1, min(5, len(trends)))
    pulse_idx = max(58, min(94, int(round(avg_top * 0.96 + min(8, len(clusters) / 10.0)))))
    mood_label, pulse_band = backfill._select_mood_and_band(pulse_idx, dominant_pillar)

    prev_eds = history.get("editions") or []
    if prev_eds:
        prev_p = int(prev_eds[-1].get("pulse_index", pulse_idx))
        diff = pulse_idx - prev_p
        sign = "+" if diff > 0 else ""
        pulse_delta_label = f"{sign}{diff} vs prior day · {high_vel_count} surging"
    else:
        pulse_delta_label = f"Live baseline · {high_vel_count} surging"

    tagline = backfill.smart_trim(
        f"{trends[0]['bubble_label']}, {trends[1]['bubble_label']}, and {trends[2]['bubble_label']} lead today.",
        74,
        11,
    )

    summ = fetch_log.get("summary") or {}
    return {
        "schema_version": "1.0",
        "edition_date": edition_date,
        "edition_number": ed_num,
        "generated_at": str(raw_doc.get("generated_at") or format_iso_utc(now_utc())),
        "timezone": tz_name,
        "window_hours": int(raw_doc.get("window_hours") or cfg.get("window_hours", 48)),
        "masthead": {
            "title": "AI TRENDS DAILY",
            "kicker": "DAILY SIGNAL BRIEFING",
            "mood_label": mood_label,
            "tagline": tagline,
            "pulse_index": pulse_idx,
            "pulse_band": pulse_band,
            "pulse_delta_label": backfill.smart_trim(pulse_delta_label, 35),
            "dominant_pillar": dominant_pillar,
        },
        "source_health": {
            "ok": int(summ.get("ok", 0)),
            "degraded": int(summ.get("degraded", 0)),
            "unavailable": int(summ.get("unavailable", 0)),
            "unavailable_names": list(summ.get("unavailable_names") or []),
            "web_search_queries": 0,
            "total_raw_signals": int(summ.get("total_raw_signals", 0)),
            "total_clusters": int(summ.get("total_clusters", len(clusters))),
        },
        "pillars": pillars,
        "trends": trends,
        "ambient_signals": ambient,
        "radar": radar,
    }


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"Refused redirect ({code})", headers, fp)


def _validate_gemini_api_base(raw: str) -> str:
    base = raw.strip().rstrip("/")
    parsed = urllib.parse.urlsplit(base)
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("GEMINI_API_BASE must not contain credentials, query, or fragment")
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https" and host == "api.sprites.dev" and parsed.path.startswith("/v1/gateway/"):
        return base
    if parsed.scheme == "http" and host == "sprite.internal" and parsed.path.startswith("/v1/gateway/"):
        return base
    if parsed.scheme == "http" and host in ("127.0.0.1", "localhost"):
        return base
    raise ValueError("GEMINI_API_BASE must be a Fly Sprites connector gateway or loopback URL")


def polish_with_gemini(
    edition: dict[str, Any],
    raw_doc: dict[str, Any],
    api_key: str = "",
    model: str = "gemini-2.5-flash",
    api_base: str = "",
) -> bool:
    """Optional zero-dependency Gemini REST editorial pass polishing headlines and radar notes."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+", model):
        print(f"WARN: Invalid Gemini model identifier ({model!r}); skipping Gemini polish.", file=sys.stderr)
        return False
    cmap = {c["cluster_id"]: c for c in (raw_doc.get("clusters") or [])}
    packet = {
        "date": edition["edition_date"],
        "trends": [
            {
                "rank": t["rank"],
                "full_title": (cmap.get((t.get("provenance") or {}).get("cluster_ids", [""])[0]) or {}).get("canonical_title", t["headline"]),
                "detail": t.get("detail", "")[:220],
                "metric": t.get("key_metric", ""),
            }
            for t in edition["trends"]
        ],
        "radar": [
            {
                "slot": r["slot"],
                "cur_title": r.get("title") or r.get("big_figure"),
                "detail": r.get("detail", "")[:220],
                "metric": r.get("metric") or r.get("source_label", ""),
            }
            for r in edition["radar"]
        ],
    }

    prompt = (
        "Rewrite these daily AI briefing items into crisp, complete Financial Times sentence-case headlines "
        "without fabricating any facts or truncating mid-clause. Return ONLY JSON with keys: "
        "`tagline` (<=70 chars, <=11 words, ends with period), "
        "`trends` (array of {rank, headline (hero<=54c/9w, others<=41c/7w), why_it_matters (hero<=78c/12w, others<=56c/9w, ends with period), "
        "`plain_headline` (hero<=44c/8w ends with period, others<=52c/8w, a full sentence no trailing period), "
        "plain_summary (hero<=96c/16w, others<=72c/11w, actor + action + consequence, ends with period), bubble_label (<=19c/3w)}), "
        "and `radar` ({repo:{title<=28c,note<=52c/8w}, paper:{title<=28c,note<=52c/8w}, model:{title<=28c,note<=52c/8w}, figure:{note<=52c/8w,plain_note<=42c/7w}}). "
        "Zero emojis, pure ASCII punctuation.\n\n"
        + json.dumps(packet, ensure_ascii=False)
    )

    encoded_model = urllib.parse.quote(model, safe="")
    req_headers = {"Content-Type": "application/json"}
    if api_base.strip():
        try:
            base = _validate_gemini_api_base(api_base)
        except ValueError as exc:
            print(f"WARN: {exc}; skipping Gemini polish.", file=sys.stderr)
            return False
        url = f"{base}/v1beta/models/{encoded_model}:generateContent"
    else:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{encoded_model}:generateContent"
        req_headers["x-goog-api-key"] = api_key

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=req_headers,
        method="POST",
    )
    opener = urllib.request.build_opener(_NoRedirectHandler)
    try:
        with opener.open(req, timeout=30) as resp:
            body = json.loads(resp.read(1_048_576).decode("utf-8"))
        text = body["candidates"][0]["content"]["parts"][0]["text"]
        override = json.loads(text)
        if isinstance(override, dict) and override.get("trends"):
            staged = copy.deepcopy(edition)
            backfill.apply_editorial_override(staged, override)
            edition.clear()
            edition.update(staged)
            return True
    except Exception as exc:
        err_msg = str(exc)
        if api_key:
            err_msg = err_msg.replace(api_key, "<redacted>")
        print(f"WARN: Optional Gemini editorial polish skipped ({type(exc).__name__}: {err_msg[:180]}); using deterministic copy.", file=sys.stderr)
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="End-to-end daily AI Trends graphics generator (fetch -> curate -> render -> 14-gate verify -> READMEs -> audit)."
    )
    parser.add_argument("--date", help="Edition date YYYY-MM-DD (defaults to today in config.json timezone)")
    parser.add_argument("--from-run", help="Reuse existing fetch-log.json + raw_signals.json from this directory instead of fetching live")
    parser.add_argument("--force", action="store_true", help="Overwrite existing edition artifacts for that date")
    parser.add_argument("--no-llm", action="store_true", help="Disable optional GEMINI_API_KEY editorial polish")
    parser.add_argument("--gemini-model", default="gemini-2.5-flash", help="Gemini model for optional editorial polish")
    parser.add_argument("--no-readme", action="store_true", help="Skip hierarchical README rebuild")
    parser.add_argument("--no-audit", action="store_true", help="Skip final audit_repo.py check")
    args = parser.parse_args(argv)

    cfg = load_config()
    day = args.date or local_now(str(cfg.get("timezone", "Europe/Madrid"))).strftime("%Y-%m-%d")
    rdir = Path(args.from_run).expanduser().resolve() if args.from_run else run_dir_for_date(day)
    rdir.mkdir(parents=True, exist_ok=True)

    # 1. Fetch 23 live public feeds unless reusing an existing run snapshot
    if not args.from_run:
        print(f"[1/5] Fetching live AI signals for {day} -> {rdir}")
        rc = fetch_mod.main(["--run-dir", str(rdir)])
        if rc == 1:
            print("ERROR: Live signal fetch failed (< min_ok_sources or < min_signals).", file=sys.stderr)
            return 1
    else:
        print(f"[1/5] Reusing existing signals in {rdir}")

    raw_doc = json.loads((rdir / "raw_signals.json").read_text(encoding="utf-8"))
    fetch_log = json.loads((rdir / "fetch-log.json").read_text(encoding="utf-8"))

    # 2. Curate schema-v1.0 edition.json (+ optional Gemini editorial polish)
    print(f"[2/5] Curating edition.json for {day}")
    edition = curate_live_edition(raw_doc, fetch_log, edition_date=day)
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    api_base = os.environ.get("GEMINI_API_BASE", "").strip()
    if (api_key or api_base) and not args.no_llm:
        polished = polish_with_gemini(edition, raw_doc, api_key=api_key, model=args.gemini_model, api_base=api_base)
        if polished:
            print(f"      Applied optional Gemini ({args.gemini_model}) editorial polish")
    write_json(rdir / "edition.json", edition)

    # 3 & 4. Render both graphics + verify all 14 gates in a single Playwright Chromium session
    from playwright.sync_api import sync_playwright

    ed_dir = edition_dir(day)
    print(f"[3/5] Rendering 16:9 broadsheet + #03 Swiss Monolith LinkedIn 4:5 -> {ed_dir}")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            render_mod.render_edition_day(edition, force=args.force, skip_png=False, browser=browser)
            render_li_mod.render_linkedin_day(edition, run_dir=rdir, force=args.force, skip_png=False, browser=browser)

            print("[4/5] Running 14-gate QA verifier (G1-G7 desktop + L1-L7 LinkedIn)")
            ok_d, rep_d = verify_mod.verify_run(ed_dir, skip_browser=False, browser=browser, run_dir=rdir)
            ok_l, rep_l = verify_mod.verify_linkedin_run(ed_dir, skip_browser=False, browser=browser, run_dir=rdir)
        finally:
            browser.close()

    if not (ok_d and ok_l):
        for label, rep in (("DESKTOP", rep_d), ("LINKEDIN", rep_l)):
            for gk, gv in rep["gates"].items():
                if not gv["pass"]:
                    print(f"  [{label} {gk} FAIL] {gv['errors']}", file=sys.stderr)
        print("VERIFY: FAIL", file=sys.stderr)
        return 1

    print(
        f"      VERIFY: PASS | Pulse {edition['masthead']['pulse_index']}/100 ({edition['masthead']['pulse_band']}) | "
        f"min_font={rep_l['gates']['L2'].get('min_font_px')}px"
    )

    # 5. Rebuild hierarchical READMEs + audit repository
    if not args.no_readme:
        print("[5/5] Rebuilding hierarchical READMEs and auditing repository")
        rm_stats = build_readmes.build_all_readmes()
        print(f"      READMES_BUILT: {rm_stats}")
    if not args.no_audit:
        ok_a, errs_a, stats_a = audit_repo.audit_repository()
        print(f"      AUDIT_STATS: {stats_a}")
        if not ok_a:
            for e in errs_a:
                print(f"  [AUDIT FAIL] {e}", file=sys.stderr)
            return 1
        print("      AUDIT: PASS")

    print(f"DONE: {ed_dir / 'linkedin.png'}")
    print(f"DONE: {ed_dir / 'edition.png'}")
    print(f"DONE: {ed_dir / 'linkedin-caption.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
