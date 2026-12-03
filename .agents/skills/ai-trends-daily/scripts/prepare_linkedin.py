#!/usr/bin/env python3
"""Validate a daily AI Trends edition and prepare LinkedIn post payload (image + GitHub Pages link).

Uses Python 3 stdlib only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import struct
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

DEFAULT_GITHUB_REPO = "https://github.com/jmcarbo/ai-trends-daily"
DEFAULT_PAGES_BASE_URL = "https://jmcarbo.github.io/ai-trends-daily"
REQUIRED_FILES = (
    "edition.json",
    "linkedin.png",
    "edition.png",
    "linkedin-caption.txt",
    "README.md",
)
EXPECTED_LINKEDIN_DIMS = (2160, 2700)


def find_repo_root() -> Path:
    """Locate the ai-trends-daily repository root from AI_TRENDS_REPO_ROOT, this script, or cwd."""
    env_root = os.environ.get("AI_TRENDS_REPO_ROOT")
    if env_root:
        p = Path(env_root).expanduser().resolve()
        if p.is_dir():
            return p
    candidates = [Path(__file__).resolve().parent, Path.cwd().resolve()]
    for base in candidates:
        for parent in (base, *base.parents):
            if (parent / "config.json").is_file() and (parent / "editions").is_dir():
                return parent
    raise FileNotFoundError("Could not locate ai-trends-daily repo root (config.json + editions/).")


def detect_github_repo_url(repo_root: Path) -> str:
    """Derive the HTTPS GitHub repository URL from `git remote get-url origin`."""
    try:
        raw = subprocess.check_output(
            ["git", "-C", str(repo_root), "remote", "get-url", "origin"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except Exception:
        return DEFAULT_GITHUB_REPO

    if raw.startswith("git@github.com:"):
        slug = raw[len("git@github.com:") :].removesuffix(".git").strip("/")
        return f"https://github.com/{slug}" if slug else DEFAULT_GITHUB_REPO
    if raw.startswith("https://github.com/") or raw.startswith("http://github.com/"):
        cleaned = raw.replace("http://", "https://", 1).removesuffix(".git").rstrip("/")
        return cleaned or DEFAULT_GITHUB_REPO
    return DEFAULT_GITHUB_REPO


def detect_pages_base_url(repo_root: Path) -> str:
    """Resolve GitHub Pages base URL from config.json, git origin remote, or default."""
    cfg_path = repo_root / "config.json"
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            raw = str(cfg.get("pages_base_url") or "").strip().rstrip("/")
            if raw:
                return raw
        except Exception:
            pass

    repo_url = detect_github_repo_url(repo_root)
    match = re.match(r"^https://github\.com/([^/]+)/([^/]+)$", repo_url)
    if match:
        owner, repo = match.group(1), match.group(2)
        return f"https://{owner}.github.io/{repo}"
    return DEFAULT_PAGES_BASE_URL


def default_date(repo_root: Path) -> str:
    """Resolve today's YYYY-MM-DD date in config.json's configured timezone."""
    cfg_path = repo_root / "config.json"
    tz_name = "Europe/Madrid"
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            tz_name = str(cfg.get("timezone") or tz_name)
        except Exception:
            pass
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = dt.timezone.utc
    return dt.datetime.now(tz).strftime("%Y-%m-%d")


def format_short_date(edition_date: str) -> str:
    """Match render_linkedin.py short date header format (e.g., '2 DEC 2026')."""
    d = dt.date.fromisoformat(edition_date)
    return f"{d.day} {d.strftime('%b %Y')}".upper()


def read_png_dimensions(png_path: Path) -> tuple[int, int] | None:
    """Read PNG width/height directly from IHDR chunk."""
    if not png_path.is_file():
        return None
    data = png_path.read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", data[16:24])
    return int(w), int(h)


def check_url_live(url: str, timeout: float = 10.0) -> tuple[bool, int | None, str]:
    """Verify via HEAD (falling back to GET on 405/501) that a published HTTPS URL returns HTTP 200."""
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme != "https" or not parsed.netloc:
        return False, None, f"Refusing non-HTTPS URL: {url!r}"
    headers = {"User-Agent": "ai-trends-daily-publisher/1.0"}
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                code = getattr(resp, "status", None) or resp.getcode()
                if code == 200:
                    return True, 200, "OK"
                return False, code, f"Unexpected HTTP status {code}"
        except urllib.error.HTTPError as exc:
            code = exc.code
            reason = exc.reason
            exc.close()
            if code in (405, 501) and method == "HEAD":
                continue
            return False, code, f"HTTP {code}: {reason}"
        except Exception as exc:
            return False, None, str(exc)
    return False, None, "Request failed"


def build_payload(repo_root: Path, edition_date: str) -> dict[str, Any]:
    """Validate daily artifacts and return LinkedIn image + GitHub Pages briefing link payload."""
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", edition_date):
        raise ValueError(f"Invalid --date format {edition_date!r}; expected YYYY-MM-DD.")

    year, month, day = edition_date.split("-")
    ed_dir = repo_root / "editions" / year / month / day
    if not ed_dir.is_dir():
        raise FileNotFoundError(f"Edition directory does not exist: {ed_dir}")

    missing = [name for name in REQUIRED_FILES if not (ed_dir / name).is_file()]
    if missing:
        raise FileNotFoundError(f"Missing required files in {ed_dir}: {', '.join(missing)}")

    li_png = ed_dir / "linkedin.png"
    dims = read_png_dimensions(li_png)
    if dims != EXPECTED_LINKEDIN_DIMS:
        raise ValueError(
            f"linkedin.png dimensions {dims} != expected {EXPECTED_LINKEDIN_DIMS} at {li_png}"
        )

    edition = json.loads((ed_dir / "edition.json").read_text(encoding="utf-8"))
    edition_number = int(edition.get("edition_number") or 0)
    short_date = format_short_date(edition_date)
    mh = edition.get("masthead") or {}
    trends = sorted(edition.get("trends") or [], key=lambda t: int(t.get("rank", 99)))
    lead_headline = str(trends[0].get("headline", "")) if trends else ""

    repo_web_url = detect_github_repo_url(repo_root)
    github_url = f"{repo_web_url}/blob/main/editions/{year}/{month}/{day}/README.md"
    pages_base = detect_pages_base_url(repo_root)
    pages_url = f"{pages_base}/editions/{year}/{month}/{day}/"
    post_body = f"Full briefing & broadsheet ({short_date}): {pages_url}"

    return {
        "edition_date": edition_date,
        "edition_number": edition_number,
        "short_date": short_date,
        "headline": lead_headline,
        "pulse_index": int(mh.get("pulse_index") or 0),
        "pulse_band": str(mh.get("pulse_band") or ""),
        "image_path": str(li_png.resolve()),
        "pages_url": pages_url,
        "url": pages_url,
        "github_url": github_url,
        "post_body": post_body,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate daily AI Trends edition and prepare LinkedIn post payload (image + GitHub Pages link)."
    )
    parser.add_argument(
        "--date",
        help="Edition date YYYY-MM-DD (defaults to today in config.json timezone)",
    )
    parser.add_argument(
        "--format",
        choices=("json", "post", "url"),
        default="json",
        help="Output format (default: json)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate edition artifacts and print a single-line status summary",
    )
    parser.add_argument(
        "--check-live",
        action="store_true",
        help="Verify over HTTPS that payload['pages_url'] responds with HTTP 200 before exiting 0",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="Timeout in seconds for --check-live HTTP request (default: 10)",
    )
    args = parser.parse_args(argv)

    try:
        repo_root = find_repo_root()
        target_date = args.date or default_date(repo_root)
        payload = build_payload(repo_root, target_date)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.check_live:
        ok_live, status, detail = check_url_live(payload["pages_url"], timeout=args.timeout)
        if not ok_live:
            print(
                f"ERROR: Live Pages URL is not ready ({payload['pages_url']}): {detail}",
                file=sys.stderr,
            )
            return 1

    if args.check:
        live_tag = " | live=200" if args.check_live else ""
        print(
            f"OK: {payload['edition_date']} (Ed. #{payload['edition_number']:03d}) | "
            f"Pulse {payload['pulse_index']} {payload['pulse_band']} | "
            f"url={payload['pages_url']} | github_url={payload['github_url']}{live_tag} | "
            f"image={payload['image_path']}"
        )
        return 0

    if args.format == "post":
        print(payload["post_body"])
    elif args.format == "url":
        print(payload["pages_url"])
    else:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
