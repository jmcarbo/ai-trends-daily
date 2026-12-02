#!/usr/bin/env python3
"""Validate a daily AI Trends edition and prepare LinkedIn post + first-comment payloads.

Uses Python 3 stdlib only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import struct
import sys
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

COMMENT_DELIMITER = "--- FIRST COMMENT (PRIMARY SOURCES) ---"
REQUIRED_FILES = (
    "edition.json",
    "linkedin.png",
    "edition.png",
    "linkedin-caption.txt",
    "README.md",
)
EXPECTED_LINKEDIN_DIMS = (2160, 2700)


def find_repo_root() -> Path:
    """Locate the ai-trends-daily repository root from this script or cwd."""
    candidates = [Path(__file__).resolve().parent, Path.cwd().resolve()]
    for base in candidates:
        for parent in (base, *base.parents):
            if (parent / "config.json").is_file() and (parent / "editions").is_dir():
                return parent
    raise FileNotFoundError("Could not locate ai-trends-daily repo root (config.json + editions/).")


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


def build_payload(repo_root: Path, edition_date: str) -> dict[str, Any]:
    """Validate daily artifacts and return structured LinkedIn publishing payload."""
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

    caption_path = ed_dir / "linkedin-caption.txt"
    caption_raw = caption_path.read_text(encoding="utf-8")
    if COMMENT_DELIMITER not in caption_raw:
        raise ValueError(f"Missing delimiter {COMMENT_DELIMITER!r} in {caption_path}")

    before, after = caption_raw.split(COMMENT_DELIMITER, 1)
    post_body = before.strip()
    sources_block = after.strip()
    if not post_body:
        raise ValueError(f"Empty LinkedIn post body before delimiter in {caption_path}")
    if not sources_block:
        raise ValueError(f"Empty primary sources block after delimiter in {caption_path}")

    edition = json.loads((ed_dir / "edition.json").read_text(encoding="utf-8"))
    edition_number = int(edition.get("edition_number") or 0)
    short_date = format_short_date(edition_date)
    mh = edition.get("masthead") or {}
    trends = sorted(edition.get("trends") or [], key=lambda t: int(t.get("rank", 99)))
    lead_headline = str(trends[0].get("headline", "")) if trends else ""

    first_comment = (
        f"Primary sources for today's AI Trends Daily ({short_date}, Ed. #{edition_number:03d}):\n\n"
        f"{sources_block}"
    )

    return {
        "edition_date": edition_date,
        "edition_number": edition_number,
        "short_date": short_date,
        "headline": lead_headline,
        "pulse_index": int(mh.get("pulse_index") or 0),
        "pulse_band": str(mh.get("pulse_band") or ""),
        "image_path": str(li_png.resolve()),
        "post_body": post_body,
        "first_comment": first_comment,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate daily AI Trends edition and prepare LinkedIn post + first-comment text."
    )
    parser.add_argument(
        "--date",
        help="Edition date YYYY-MM-DD (defaults to today in config.json timezone)",
    )
    parser.add_argument(
        "--format",
        choices=("json", "post", "comment"),
        default="json",
        help="Output format (default: json)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate edition artifacts and print a single-line status summary",
    )
    args = parser.parse_args(argv)

    try:
        repo_root = find_repo_root()
        target_date = args.date or default_date(repo_root)
        payload = build_payload(repo_root, target_date)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.check:
        print(
            f"OK: {payload['edition_date']} (Ed. #{payload['edition_number']:03d}) | "
            f"Pulse {payload['pulse_index']} {payload['pulse_band']} | "
            f"image={payload['image_path']}"
        )
        return 0

    if args.format == "post":
        print(payload["post_body"])
    elif args.format == "comment":
        print(payload["first_comment"])
    else:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
