#!/usr/bin/env python3
"""Zero-dependency repository, README link, case-sensitivity, and binary asset auditor."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import (  # noqa: E402
    editions_root,
    list_committed_editions,
    load_config,
    repo_root,
)

HREF_RE = re.compile(r'(?:href|src)\s*=\s*"([^"]+)"')
MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)")
ALLOWED_DAY_FILES = {
    "README.md",
    "edition.json",
    "edition.html",
    "edition.png",
    "linkedin.png",
    "linkedin-caption.txt",
    "thumbs",
}
OPTIONAL_DAY_FILES = {"linkedin-post.json"}
ALLOWED_THUMB_FILES = {"edition.jpg", "linkedin.jpg"}


def _png_dims(path: Path) -> tuple[int, int] | None:
    if not path.is_file():
        return None
    data = path.read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    w, h = struct.unpack(">II", data[16:24])
    return int(w), int(h)


def _jpeg_dims(path: Path) -> tuple[int, int] | None:
    if not path.is_file():
        return None
    data = path.read_bytes()
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        while i < len(data) and data[i] == 0xFF:
            i += 1
        if i >= len(data):
            break
        marker = data[i]
        i += 1
        if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
            continue
        if i + 2 > len(data):
            break
        seg_len = struct.unpack(">H", data[i : i + 2])[0]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3):
            if i + 7 <= len(data):
                h, w = struct.unpack(">HH", data[i + 3 : i + 7])
                return int(w), int(h)
        i += seg_len
    return None


def _exists_exact_case(root: Path, target: Path) -> bool:
    """Verify target exists under root with exact filename case on case-insensitive filesystems (macOS)."""
    try:
        rel = target.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    cur = root.resolve()
    for part in rel.parts:
        try:
            entries = os.listdir(cur)
        except OSError:
            return False
        if part not in entries:
            return False
        cur = cur / part
    return cur.exists()


def _extract_relative_targets(md_text: str) -> list[str]:
    targets: list[str] = []
    # Strip fenced code blocks so example commands/URLs aren't treated as README links
    cleaned = re.sub(r"```.*?```", "", md_text, flags=re.DOTALL)
    for rx in (HREF_RE, MD_LINK_RE):
        for m in rx.finditer(cleaned):
            raw = m.group(1).strip()
            if not raw or raw.startswith(("#", "http://", "https://", "mailto:")):
                continue
            path_part = raw.split("#", 1)[0].split("?", 1)[0]
            if path_part:
                targets.append(path_part)
    return targets


def audit_repository(expect_start: str | None = None, expect_end: str | None = None) -> tuple[bool, list[str], dict]:
    root = repo_root()
    ed_root = editions_root()
    errors: list[str] = []
    lemma = str(load_config().get("lemma") or "").strip()

    committed = list_committed_editions()
    dates = [d for d, _ in committed]
    if not dates:
        errors.append("No committed editions found under editions/YYYY/MM/DD/")
        return False, errors, {}

    # 1. Check continuous date coverage if requested
    if expect_start and expect_end:
        cur = dt.date.fromisoformat(expect_start)
        end = dt.date.fromisoformat(expect_end)
        expected: list[str] = []
        while cur <= end:
            expected.append(cur.isoformat())
            cur += dt.timedelta(days=1)
        missing = sorted(set(expected) - set(dates))
        extra = sorted(set(dates) - set(expected))
        if missing:
            errors.append(f"Missing expected dates ({len(missing)}): {missing[:5]}")
        if extra:
            errors.append(f"Unexpected extra dates ({len(extra)}): {extra[:5]}")

    # 2. Check every day directory's exact file set, binary dimensions, JSON schema, and lemma
    total_png_bytes = 0
    total_thumb_bytes = 0
    for idx, (day, json_path) in enumerate(committed, start=1):
        ddir = json_path.parent
        entries = set(os.listdir(ddir))
        missing_files = ALLOWED_DAY_FILES - entries
        extra_files = entries - ALLOWED_DAY_FILES - OPTIONAL_DAY_FILES
        if missing_files:
            errors.append(f"{day}: missing files {sorted(missing_files)}")
        if extra_files:
            errors.append(f"{day}: unexpected extra files {sorted(extra_files)}")

        thumbs_dir = ddir / "thumbs"
        if thumbs_dir.is_dir():
            t_entries = set(os.listdir(thumbs_dir))
            if t_entries != ALLOWED_THUMB_FILES:
                errors.append(f"{day}/thumbs: expected {sorted(ALLOWED_THUMB_FILES)}, got {sorted(t_entries)}")

        ed_dims = _png_dims(ddir / "edition.png")
        if ed_dims != (3840, 2160):
            errors.append(f"{day}/edition.png dims={ed_dims} != (3840, 2160)")
        li_dims = _png_dims(ddir / "linkedin.png")
        if li_dims != (2160, 2700):
            errors.append(f"{day}/linkedin.png dims={li_dims} != (2160, 2700)")

        ed_th_dims = _jpeg_dims(thumbs_dir / "edition.jpg")
        if ed_th_dims != (480, 270):
            errors.append(f"{day}/thumbs/edition.jpg dims={ed_th_dims} != (480, 270)")
        li_th_dims = _jpeg_dims(thumbs_dir / "linkedin.jpg")
        if li_th_dims != (320, 400):
            errors.append(f"{day}/thumbs/linkedin.jpg dims={li_th_dims} != (320, 400)")

        for p in (ddir / "edition.png", ddir / "linkedin.png"):
            if p.is_file():
                total_png_bytes += p.stat().st_size
        for p in (thumbs_dir / "edition.jpg", thumbs_dir / "linkedin.jpg"):
            if p.is_file():
                total_thumb_bytes += p.stat().st_size

        doc = json.loads(json_path.read_text(encoding="utf-8"))
        if doc.get("edition_date") != day:
            errors.append(f"{day}/edition.json edition_date mismatch: {doc.get('edition_date')!r}")
        if int(doc.get("edition_number", -1)) != idx:
            errors.append(f"{day}/edition.json edition_number={doc.get('edition_number')} != {idx}")

        cap_path = ddir / "linkedin-caption.txt"
        if cap_path.is_file() and lemma and lemma not in cap_path.read_text(encoding="utf-8"):
            errors.append(f"{day}/linkedin-caption.txt missing colophon lemma")

        html_path = ddir / "edition.html"
        if html_path.is_file() and lemma and lemma not in html_path.read_text(encoding="utf-8"):
            errors.append(f"{day}/edition.html missing colophon lemma")

    # 3. Audit every README.md for exact-case relative links, forbidden HTML attrs, and payload budgets
    readmes = [root / "README.md"] + sorted(ed_root.rglob("README.md"))
    checked_links = 0
    for md_path in readmes:
        if not md_path.is_file():
            errors.append(f"Missing README: {md_path}")
            continue
        text = md_path.read_text(encoding="utf-8")
        if 'loading="' in text or 'style="' in text:
            errors.append(f"{md_path.relative_to(root)}: contains stripped HTML attribute (loading= or style=)")
        for target in _extract_relative_targets(text):
            resolved = (md_path.parent / target).resolve()
            checked_links += 1
            if not _exists_exact_case(root, resolved):
                errors.append(f"{md_path.relative_to(root)}: broken or wrong-case link -> {target}")

    # 4. Check Root README size & total embedded image bytes (GitHub renders all <img> even inside collapsed <details>)
    root_readme = root / "README.md"
    root_bytes = root_readme.stat().st_size if root_readme.is_file() else 0
    if root_bytes > 120 * 1024:
        errors.append(f"Root README.md is {root_bytes}B (> 120 KiB safety cap)")

    root_img_bytes = 0
    if root_readme.is_file():
        img_srcs = set(re.findall(r'<img\b[^>]*\bsrc="([^"]+)"', root_readme.read_text(encoding="utf-8")))
        for src in img_srcs:
            p = (root / src).resolve()
            if p.is_file():
                root_img_bytes += p.stat().st_size
    if root_img_bytes > 4 * 1024 * 1024:
        errors.append(f"Root README embedded image payload is {root_img_bytes / (1024*1024):.2f} MiB (> 4.0 MiB cap)")

    # 5. Check symmetric Prev/Next navigation on every day README
    for idx, (day, json_path) in enumerate(committed):
        md = (json_path.parent / "README.md").read_text(encoding="utf-8")
        if idx > 0:
            prev_day = committed[idx - 1][0]
            if prev_day not in md:
                errors.append(f"{day}/README.md missing Prev Day link to {prev_day}")
        if idx + 1 < len(committed):
            next_day = committed[idx + 1][0]
            if next_day not in md:
                errors.append(f"{day}/README.md missing Next Day link to {next_day}")

    stats = {
        "editions": len(committed),
        "readmes": len(readmes),
        "links_checked": checked_links,
        "root_readme_bytes": root_bytes,
        "root_embedded_img_kb": round(root_img_bytes / 1024, 1),
        "total_png_mb": round(total_png_bytes / (1024 * 1024), 2),
        "total_thumb_mb": round(total_thumb_bytes / (1024 * 1024), 2),
    }
    return len(errors) == 0, errors, stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit ai-trends-daily repository integrity.")
    parser.add_argument("--expect-start", help="Optional expected start date YYYY-MM-DD")
    parser.add_argument("--expect-end", help="Optional expected end date YYYY-MM-DD")
    args = parser.parse_args(argv)

    ok, errors, stats = audit_repository(args.expect_start, args.expect_end)
    print(
        f"AUDIT_STATS: editions={stats.get('editions', 0)} readmes={stats.get('readmes', 0)} "
        f"links={stats.get('links_checked', 0)} root_md={stats.get('root_readme_bytes', 0)}B "
        f"root_imgs={stats.get('root_embedded_img_kb', 0)}KB "
        f"pngs={stats.get('total_png_mb', 0)}MB thumbs={stats.get('total_thumb_mb', 0)}MB"
    )
    for err in errors:
        print(f"  [AUDIT FAIL] {err}")
    print("AUDIT: PASS" if ok else "AUDIT: FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
