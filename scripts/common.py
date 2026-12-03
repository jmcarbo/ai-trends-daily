#!/usr/bin/env python3
"""Shared constants, repo-relative paths, config loading, and schema utilities for ai-trends-daily."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PAGES_BASE_URL = "https://jmcarbo.github.io/ai-trends-daily"

PILLAR_ORDER = ("models", "agents", "opensource", "research", "industry")
PILLAR_LABELS = {
    "models": "Frontier Models",
    "agents": "Agents & Dev",
    "opensource": "Open-Source",
    "research": "Research",
    "industry": "Industry",
}
FAMILIES = ("community", "research", "code", "lab", "press")
FAMILY_CODES = {
    "community": "CM",
    "research": "RS",
    "code": "CD",
    "lab": "LB",
    "press": "PR",
}
STAGES = ("breaking", "surging", "heating", "sustained", "emerging")
MOOD_LABELS = (
    "FRONTIER RELEASE DAY",
    "AGENT TOOLING SURGE",
    "OPEN-WEIGHTS WAVE",
    "RESEARCH BREAKTHROUGH",
    "POLICY & INFRA SHIFT",
    "BROAD BUILDER PULSE",
    "QUIET CYCLE",
)
PULSE_BANDS = ("QUIET", "STEADY", "ACTIVE", "HEATED", "SEISMIC")
RADAR_SLOTS = ("repo", "paper", "model", "figure")
RADAR_KICKERS = {
    "repo": "TOP REPO",
    "paper": "STANDOUT PAPER",
    "model": "TRENDING MODEL",
    "figure": "BY THE NUMBERS",
}


def repo_root() -> Path:
    """Return active repository root (overridable via AI_TRENDS_REPO_ROOT for tests)."""
    raw = os.environ.get("AI_TRENDS_REPO_ROOT")
    return Path(raw).expanduser().resolve() if raw else REPO_ROOT


def editions_root() -> Path:
    return repo_root() / "editions"


def runs_root() -> Path:
    return repo_root() / ".runs"


def site_root() -> Path:
    """Return generated static site output root (_site/)."""
    return repo_root() / "_site"


def edition_dir(edition_date: str) -> Path:
    """Return committed archive path editions/YYYY/MM/DD for an ISO date string."""
    y, m, d = edition_date.split("-")
    return editions_root() / y / m / d


def run_dir_for_date(edition_date: str) -> Path:
    """Return ephemeral (gitignored) run directory .runs/YYYY/MM/DD for an ISO date string."""
    y, m, d = edition_date.split("-")
    return runs_root() / y / m / d


def pages_base_url() -> str:
    """Return configured GitHub Pages base URL without a trailing slash."""
    raw = str(load_config().get("pages_base_url") or DEFAULT_PAGES_BASE_URL).strip()
    return raw.rstrip("/") or DEFAULT_PAGES_BASE_URL


def edition_pages_url(edition_date: str) -> str:
    """Return canonical GitHub Pages URL for a daily edition (editions/YYYY/MM/DD/)."""
    y, m, d = edition_date.split("-")
    return f"{pages_base_url()}/editions/{int(y):04d}/{int(m):02d}/{int(d):02d}/"


def month_pages_url(year: int, month: int) -> str:
    """Return canonical GitHub Pages URL for a monthly archive gallery (editions/YYYY/MM/)."""
    return f"{pages_base_url()}/editions/{year:04d}/{month:02d}/"


def year_pages_url(year: int) -> str:
    """Return canonical GitHub Pages URL for a yearly archive index (editions/YYYY/)."""
    return f"{pages_base_url()}/editions/{year:04d}/"


def load_config() -> dict[str, Any]:
    """Load config.json from the repository root (falling back to package root)."""
    cfg_path = repo_root() / "config.json"
    if not cfg_path.is_file():
        cfg_path = REPO_ROOT / "config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    local = repo_root() / ".runs" / "config.local.json"
    if local.is_file():
        override = json.loads(local.read_text(encoding="utf-8"))
        for k, v in override.items():
            if k == "sources" and isinstance(v, dict):
                cfg.setdefault("sources", {}).update(v)
            else:
                cfg[k] = v
    return cfg


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def format_iso_utc(ts: dt.datetime) -> str:
    return ts.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    s = value.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(s)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except ValueError:
        return None


def local_now(tz_name: str) -> dt.datetime:
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = dt.timezone.utc
    return dt.datetime.now(tz)


def make_run_dir(tz_name: str, when: dt.datetime | None = None) -> Path:
    """Ensure and return the date-keyed ephemeral run directory .runs/YYYY/MM/DD."""
    t = when or local_now(tz_name)
    rdir = run_dir_for_date(t.strftime("%Y-%m-%d"))
    rdir.mkdir(parents=True, exist_ok=True)
    return rdir


def is_safe_https_url(url: str | None) -> bool:
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False
    return parsed.scheme == "https" and bool(parsed.netloc)


def word_count(text: str | None) -> int:
    if not text:
        return 0
    return len(re.findall(r"[A-Za-z0-9]+(?:['’./-][A-Za-z0-9]+)*", text))


def slugify(text: str, max_len: int = 40) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:max_len].strip("-") or "trend"


def list_committed_editions() -> list[tuple[str, Path]]:
    """Return sorted [(edition_date, edition_json_path), ...] from committed editions/YYYY/MM/DD/."""
    root = editions_root()
    if not root.is_dir():
        return []
    found: list[tuple[str, Path]] = []
    for p in root.glob("*/*/*/edition.json"):
        rel = p.relative_to(root).parts
        if len(rel) == 4 and re.match(r"^\d{4}$", rel[0]) and re.match(r"^\d{2}$", rel[1]) and re.match(r"^\d{2}$", rel[2]):
            found.append((f"{rel[0]}-{rel[1]}-{rel[2]}", p))
    found.sort(key=lambda x: x[0])
    return found


def load_history(before_date: str | None = None, window_days: int = 14) -> dict[str, Any]:
    """Derive rolling trend history deterministically from committed editions/YYYY/MM/DD/edition.json."""
    editions = list_committed_editions()
    if before_date:
        editions = [(d, p) for d, p in editions if d < before_date]
        cutoff = (dt.date.fromisoformat(before_date) - dt.timedelta(days=window_days)).isoformat()
    elif editions:
        cutoff = (dt.date.fromisoformat(editions[-1][0]) - dt.timedelta(days=window_days)).isoformat()
    else:
        return {"editions": [], "trends": {}}

    trends_map: dict[str, dict[str, Any]] = {}
    ed_summary: list[dict[str, Any]] = []
    for day, path in editions:
        if day < cutoff:
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        ed_summary.append(
            {
                "edition_date": day,
                "edition_number": int(doc.get("edition_number", 1)),
                "pulse_index": int((doc.get("masthead") or {}).get("pulse_index", 50)),
            }
        )
        for t in doc.get("trends") or []:
            tid = str(t.get("id", ""))
            if not tid:
                continue
            prev = trends_map.get(tid)
            days_active = 1
            if isinstance(prev, dict):
                days_active = int(prev.get("days_active", 1)) + (0 if prev.get("last_date") == day else 1)
            entry = {
                "id": tid,
                "heat": int(t.get("heat", 50)),
                "velocity": int(t.get("velocity", 50)),
                "category": t.get("category", "industry"),
                "last_date": day,
                "days_active": days_active,
            }
            trends_map[tid] = entry
            for cid in (t.get("provenance") or {}).get("cluster_ids") or []:
                trends_map[cid] = entry
    return {"editions": ed_summary, "trends": trends_map}


def next_edition_number(for_date: str | None = None) -> int:
    """Compute deterministic sequential edition number from committed editions."""
    editions = list_committed_editions()
    if for_date:
        prior = [d for d, _ in editions if d < for_date]
        return len(prior) + 1
    return len(editions) + 1


def make_thumbnail(
    src_png: Path,
    dst_jpg: Path,
    width: int,
    height: int,
    quality: int = 82,
    browser: Any | None = None,
) -> bool:
    """Generate a lightweight JPEG thumbnail (uses macOS sips; falls back to Playwright Chromium on Linux/Windows)."""
    if not src_png.is_file():
        return False
    dst_jpg.parent.mkdir(parents=True, exist_ok=True)
    sips_bin = shutil.which("sips")
    if sips_bin:
        res = subprocess.run(
            [
                sips_bin,
                "-z",
                str(height),
                str(width),
                "-s",
                "format",
                "jpeg",
                "-s",
                "formatOptions",
                str(quality),
                str(src_png),
                "--out",
                str(dst_jpg),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0 and dst_jpg.is_file():
            return True

    # Cross-platform fallback via Playwright Chromium (reuses existing browser when called inside a batch session)
    try:
        import base64

        b64 = base64.b64encode(src_png.read_bytes()).decode("ascii")
        html_doc = (
            f"<!DOCTYPE html><html><body style='margin:0;overflow:hidden'>"
            f"<img src='data:image/png;base64,{b64}' style='width:{width}px;height:{height}px;display:block'/>"
            f"</body></html>"
        )
        if browser is not None:
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
            try:
                page.set_content(html_doc, wait_until="load")
                page.screenshot(path=str(dst_jpg), type="jpeg", quality=quality, full_page=False)
            finally:
                page.close()
            return dst_jpg.is_file()

        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            br = p.chromium.launch()
            try:
                return make_thumbnail(src_png, dst_jpg, width, height, quality=quality, browser=br)
            finally:
                br.close()
    except Exception:
        return False


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
