#!/usr/bin/env python3
"""Zero-dependency static site auditor for ai-trends-daily (_site/)."""
from __future__ import annotations

import argparse
import json
import os
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from common import (  # noqa: E402
    list_committed_editions,
    pages_base_url,
    site_root,
)

REQUIRED_ROOT_FILES = (
    ".nojekyll",
    "index.html",
    "404.html",
    "privacy.html",
    "feed.xml",
    "sitemap.xml",
    "robots.txt",
    "assets/site.css",
    "assets/site.js",
    "assets/ontology.json",
    "assets/items-index.json",
    "ontology/index.html",
    "archive/index.html",
    "archive/search-index.json",
)

REQUIRED_DAY_FILES = (
    "index.html",
    "edition.html",
    "edition.png",
    "linkedin.png",
    "edition.json",
    "linkedin-caption.txt",
    "thumbs/edition.jpg",
    "thumbs/linkedin.jpg",
)


def _exists_exact_case(root: Path, target: Path) -> bool:
    """Verify target exists under root with exact filename case on macOS/Linux."""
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


class _PageInspector(HTMLParser):
    """Lightweight HTML5 parser capturing links, SEO metadata, landmarks, and inline JSON blocks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.html_attrs: dict[str, str] = {}
        self.h1_count = 0
        self.landmarks: set[str] = set()
        self.nav_classes: set[str] = set()
        self.main_id: str | None = None
        self.skip_links: list[str] = []
        self.links: list[dict[str, str]] = []
        self.scripts: list[dict[str, str]] = []
        self.imgs: list[dict[str, str]] = []
        self.anchors: list[dict[str, str]] = []
        self.all_url_attrs: list[tuple[str, str, str]] = []
        self.data_img_attrs: list[tuple[str, str, str]] = []
        self.metas: list[dict[str, str]] = []
        self.json_ld_blocks: list[str] = []
        self.inline_json_blocks: list[tuple[str, str]] = []
        self._capture_json_kind: str | None = None
        self._capture_json_id: str = ""
        self._json_buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        amap = {k.lower(): (v or "") for k, v in attrs}

        if t == "html":
            self.html_attrs = amap
        elif t == "h1":
            self.h1_count += 1
        elif t in ("header", "nav", "main", "footer"):
            self.landmarks.add(t)
            if t == "main":
                self.main_id = amap.get("id")
            elif t == "nav":
                self.nav_classes.update(amap.get("class", "").split())
        elif t == "link":
            self.links.append(amap)
        elif t == "script":
            self.scripts.append(amap)
            stype = amap.get("type", "").lower()
            if "src" not in amap:
                if stype == "application/ld+json":
                    self._capture_json_kind = "ld"
                    self._capture_json_id = amap.get("id", "ld+json")
                    self._json_buf = []
                elif stype == "application/json":
                    self._capture_json_kind = "json"
                    self._capture_json_id = amap.get("id", "application/json")
                    self._json_buf = []
        elif t == "img":
            self.imgs.append(amap)
        elif t == "a":
            self.anchors.append(amap)
            if amap.get("href") == "#main-content":
                self.skip_links.append(amap.get("href", ""))
        elif t == "meta":
            self.metas.append(amap)

        for attr_name in ("href", "src"):
            if attr_name in amap:
                self.all_url_attrs.append((t, attr_name, amap[attr_name]))
        for attr_name in ("data-img-edition", "data-img-linkedin"):
            if attr_name in amap and amap[attr_name].strip():
                self.data_img_attrs.append((t, attr_name, amap[attr_name].strip()))

    def handle_data(self, data: str) -> None:
        if self._capture_json_kind is not None:
            self._json_buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._capture_json_kind is not None:
            raw_json = "".join(self._json_buf)
            if self._capture_json_kind == "ld":
                self.json_ld_blocks.append(raw_json)
            else:
                self.inline_json_blocks.append((self._capture_json_id, raw_json))
            self._capture_json_kind = None
            self._capture_json_id = ""
            self._json_buf = []


def _is_forbidden_scheme(raw: str) -> bool:
    low = raw.lstrip().lower()
    return low.startswith(("javascript:", "vbscript:", "data:text/html"))


def _is_external_scheme(raw: str) -> bool:
    low = raw.lstrip().lower()
    return low.startswith(("http://", "https://", "//", "mailto:", "tel:", "data:"))


def _check_html_file(
    html_path: Path,
    site_dir: Path,
    base_url: str,
    is_shell_page: bool,
    is_404: bool,
) -> tuple[list[str], int, _PageInspector]:
    errors: list[str] = []
    rel_name = html_path.relative_to(site_dir).as_posix()
    raw_text = html_path.read_text(encoding="utf-8")

    parser = _PageInspector()
    parser.feed(raw_text)
    parser.close()

    checked_links = 0

    # Verify zero root-relative/unsafe internal paths and resolve all relative href/src exact-case
    for tag, attr, val in parser.all_url_attrs:
        s = val.strip()
        if not s:
            continue
        if _is_forbidden_scheme(s):
            errors.append(f"{rel_name}: unsafe URI scheme forbidden in <{tag} {attr}> -> {s}")
            continue
        if s.startswith("//"):
            errors.append(f"{rel_name}: protocol-relative URL forbidden in <{tag} {attr}> -> {s}")
            continue
        if s.startswith("/"):
            errors.append(f"{rel_name}: root-relative URL forbidden in <{tag} {attr}> -> {s}")
            continue
        if _is_external_scheme(s) or s.startswith("#"):
            continue
        path_part = s.split("#", 1)[0].split("?", 1)[0]
        if not path_part:
            continue
        resolved = (html_path.parent / path_part).resolve()
        checked_links += 1
        if not _exists_exact_case(site_dir, resolved):
            errors.append(f"{rel_name}: broken or wrong-case relative target in <{tag} {attr}> -> {s}")

    # Verify lightbox data-img-* site-relative targets exist exact-case
    for tag, attr, val in parser.data_img_attrs:
        if val.startswith("/") or _is_forbidden_scheme(val):
            errors.append(f"{rel_name}: invalid {attr} in <{tag}> -> {val}")
            continue
        checked_links += 1
        if not _exists_exact_case(site_dir, (site_dir / val).resolve()):
            errors.append(f"{rel_name}: broken or wrong-case target in <{tag} {attr}> -> {val}")

    # Verify inline <script type="application/json"> payloads parse cleanly
    for block_id, raw_block in parser.inline_json_blocks:
        try:
            json.loads(raw_block)
        except json.JSONDecodeError as exc:
            errors.append(f"{rel_name}: invalid inline JSON script #{block_id}: {exc}")

    # Verify zero external CDNs on <link>, <script>, <img>
    for link in parser.links:
        rels = {r.lower() for r in link.get("rel", "").split()}
        href = link.get("href", "").strip()
        if "canonical" in rels:
            continue
        if href.startswith(("http://", "https://", "//")):
            errors.append(f"{rel_name}: external <link rel={link.get('rel')!r}> forbidden -> {href}")

    for sc in parser.scripts:
        src = sc.get("src", "").strip()
        if src and src.startswith(("http://", "https://", "//")):
            errors.append(f"{rel_name}: external <script src> forbidden -> {src}")

    for im in parser.imgs:
        src = im.get("src", "").strip()
        if src.startswith(("http://", "https://", "//")):
            errors.append(f"{rel_name}: external <img src> forbidden -> {src}")

    if is_shell_page:
        if parser.html_attrs.get("lang") != "en":
            errors.append(f"{rel_name}: missing <html lang='en'>")
        if "data-root" not in parser.html_attrs:
            errors.append(f"{rel_name}: missing data-root attribute on <html>")
        if parser.h1_count != 1:
            errors.append(f"{rel_name}: expected single <h1>, found {parser.h1_count}")
        req_landmarks = {"header", "main", "footer"} if is_404 else {"header", "nav", "main", "footer"}
        missing_lm = sorted(req_landmarks - parser.landmarks)
        if missing_lm:
            errors.append(f"{rel_name}: missing semantic landmarks {missing_lm}")
        if parser.main_id != "main-content":
            errors.append(f"{rel_name}: <main> missing id='main-content'")
        if not parser.skip_links:
            errors.append(f"{rel_name}: missing skip link to #main-content")

        has_favicon = any(
            "icon" in link.get("rel", "").lower().split()
            and link.get("href", "").startswith("data:image/svg+xml,")
            for link in parser.links
        )
        if not has_favicon:
            errors.append(f"{rel_name}: missing inline SVG favicon data URI")

        canon_links = [
            link.get("href", "").strip()
            for link in parser.links
            if "canonical" in link.get("rel", "").lower().split()
        ]
        if not canon_links or not canon_links[0].startswith(base_url):
            errors.append(f"{rel_name}: missing or invalid <link rel='canonical'> ({canon_links})")

        meta_props = {m.get("property", "").lower(): m.get("content", "") for m in parser.metas if m.get("property")}
        meta_names = {m.get("name", "").lower(): m.get("content", "") for m in parser.metas if m.get("name")}
        for prop in ("og:type", "og:title", "og:description", "og:url", "og:image"):
            if not meta_props.get(prop):
                errors.append(f"{rel_name}: missing meta property='{prop}'")
        if meta_props.get("og:url") and not meta_props["og:url"].startswith(base_url):
            errors.append(f"{rel_name}: og:url does not match base_url -> {meta_props['og:url']}")
        if meta_props.get("og:image") and not meta_props["og:image"].startswith(base_url):
            errors.append(f"{rel_name}: og:image does not match base_url -> {meta_props['og:image']}")
        if meta_names.get("twitter:card") != "summary_large_image":
            errors.append(f"{rel_name}: missing twitter:card='summary_large_image'")

        if not parser.json_ld_blocks:
            errors.append(f"{rel_name}: missing JSON-LD script block")
        else:
            for block in parser.json_ld_blocks:
                try:
                    json.loads(block)
                except json.JSONDecodeError as exc:
                    errors.append(f"{rel_name}: invalid JSON-LD block: {exc}")

    return errors, checked_links, parser


def audit_site(
    site_dir: Path | None = None,
    base_url: str | None = None,
) -> tuple[bool, list[str], dict[str, Any]]:
    """Audit generated static site under _site/ for completeness, links, SEO, and XML validity."""
    sdir = (site_dir or site_root()).resolve()
    eff_base = (base_url or pages_base_url()).strip().rstrip("/")
    errors: list[str] = []

    if not sdir.is_dir():
        return False, [f"Site directory does not exist: {sdir}"], {}

    committed = list_committed_editions()
    if not committed:
        return False, ["No committed editions found under editions/YYYY/MM/DD/"], {}

    # 1. Check required root & asset files
    for rel_p in REQUIRED_ROOT_FILES:
        target = sdir / rel_p
        if not _exists_exact_case(sdir, target) or not target.is_file():
            errors.append(f"Missing required site file: {rel_p}")

    # Defensive check on site.js: zero unsafe DOM HTML / eval sinks
    js_path = sdir / "assets" / "site.js"
    if js_path.is_file():
        js_text = js_path.read_text(encoding="utf-8")
        for forbidden_sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            if forbidden_sink in js_text:
                errors.append(f"assets/site.js must not use {forbidden_sink}")

    # Robots check
    robots_path = sdir / "robots.txt"
    if robots_path.is_file():
        robots_txt = robots_path.read_text(encoding="utf-8")
        expected_sitemap_line = f"Sitemap: {eff_base}/sitemap.xml"
        if expected_sitemap_line not in robots_txt:
            errors.append(f"robots.txt missing '{expected_sitemap_line}'")

    # 2. Check every committed edition's directory, assets, and year/month parents
    years_seen: set[int] = set()
    months_seen: set[tuple[int, int]] = set()
    for day, _ in committed:
        y_s, m_s, d_s = day.split("-")
        y, m = int(y_s), int(m_s)
        years_seen.add(y)
        months_seen.add((y, m))
        day_dir = sdir / "editions" / y_s / m_s / d_s
        for fname in REQUIRED_DAY_FILES:
            fpath = day_dir / fname
            if not _exists_exact_case(sdir, fpath) or not fpath.is_file():
                errors.append(f"Missing day site artifact: editions/{y_s}/{m_s}/{d_s}/{fname}")

    for y in sorted(years_seen):
        yp = sdir / "editions" / f"{y:04d}" / "index.html"
        if not _exists_exact_case(sdir, yp) or not yp.is_file():
            errors.append(f"Missing year index: editions/{y:04d}/index.html")
    for y, m in sorted(months_seen):
        mp = sdir / "editions" / f"{y:04d}" / f"{m:02d}" / "index.html"
        if not _exists_exact_case(sdir, mp) or not mp.is_file():
            errors.append(f"Missing month gallery: editions/{y:04d}/{m:02d}/index.html")

    # 3. Parse and verify all HTML files under _site/
    html_files = sorted(sdir.rglob("*.html"))
    total_links = 0
    inspectors: dict[Path, _PageInspector] = {}
    for hp in html_files:
        is_interactive = hp.name == "edition.html"
        is_404 = hp.relative_to(sdir).as_posix() == "404.html"
        errs, link_cnt, insp = _check_html_file(
            hp, sdir, eff_base, is_shell_page=(not is_interactive), is_404=is_404
        )
        errors.extend(errs)
        total_links += link_cnt
        inspectors[hp.resolve()] = insp

    # 3b. Verify interactive edition.html navigation, skip link, favicon, and rewritten anchors
    for day, _ in committed:
        y_s, m_s, d_s = day.split("-")
        ed_html_resolved = (sdir / "editions" / y_s / m_s / d_s / "edition.html").resolve()
        ed_insp = inspectors.get(ed_html_resolved)
        if ed_insp is None:
            continue
        if any("README.md" in a.get("href", "") for a in ed_insp.anchors):
            errors.append(f"editions/{y_s}/{m_s}/{d_s}/edition.html still links to README.md")
        if "nav" not in ed_insp.landmarks or "interactive-nav" not in ed_insp.nav_classes:
            errors.append(f"editions/{y_s}/{m_s}/{d_s}/edition.html missing semantic nav.interactive-nav")
        if not any(
            a.get("href") == "#poster" and "skip-link" in a.get("class", "").split()
            for a in ed_insp.anchors
        ):
            errors.append(f"editions/{y_s}/{m_s}/{d_s}/edition.html missing .skip-link to #poster")
        if not any(
            "icon" in link.get("rel", "").lower().split()
            and link.get("href", "").startswith("data:image/svg+xml,")
            for link in ed_insp.links
        ):
            errors.append(f"editions/{y_s}/{m_s}/{d_s}/edition.html missing inline SVG favicon")

    # 4. Symmetric Prev/Next day link verification
    for idx, (day, _) in enumerate(committed):
        y_s, m_s, d_s = day.split("-")
        day_index = (sdir / "editions" / y_s / m_s / d_s / "index.html").resolve()
        insp = inspectors.get(day_index)
        if insp is None:
            continue
        link_rels = {
            r.lower(): link.get("href", "")
            for link in insp.links
            for r in link.get("rel", "").split()
        }
        anchor_resolved = {
            (day_index.parent / a["href"].split("#", 1)[0].split("?", 1)[0]).resolve()
            for a in insp.anchors
            if a.get("href") and not _is_external_scheme(a["href"]) and not a["href"].startswith(("#", "/"))
        }

        if idx > 0:
            py, pm, pd = committed[idx - 1][0].split("-")
            prev_target = (sdir / "editions" / py / pm / pd / "index.html").resolve()
            if "prev" not in link_rels or (day_index.parent / link_rels["prev"]).resolve() != prev_target:
                errors.append(f"editions/{y_s}/{m_s}/{d_s}/index.html missing valid <link rel='prev'> to {committed[idx - 1][0]}")
            if prev_target not in anchor_resolved:
                errors.append(f"editions/{y_s}/{m_s}/{d_s}/index.html missing Prev Day <a> link to {committed[idx - 1][0]}")

        if idx + 1 < len(committed):
            ny, nm, nd = committed[idx + 1][0].split("-")
            next_target = (sdir / "editions" / ny / nm / nd / "index.html").resolve()
            if "next" not in link_rels or (day_index.parent / link_rels["next"]).resolve() != next_target:
                errors.append(f"editions/{y_s}/{m_s}/{d_s}/index.html missing valid <link rel='next'> to {committed[idx + 1][0]}")
            if next_target not in anchor_resolved:
                errors.append(f"editions/{y_s}/{m_s}/{d_s}/index.html missing Next Day <a> link to {committed[idx + 1][0]}")

    # 5. Validate feed.xml
    feed_items = 0
    feed_path = sdir / "feed.xml"
    if feed_path.is_file():
        try:
            root_xml = ET.fromstring(feed_path.read_text(encoding="utf-8"))
            if root_xml.tag != "rss" or root_xml.attrib.get("version") != "2.0":
                errors.append("feed.xml root element must be <rss version='2.0'>")
            channel = root_xml.find("channel")
            if channel is None:
                errors.append("feed.xml missing <channel>")
            else:
                items = channel.findall("item")
                feed_items = len(items)
                expected_feed = min(30, len(committed))
                if feed_items != expected_feed:
                    errors.append(f"feed.xml item count={feed_items} != expected {expected_feed}")
                for it in items:
                    link_el = it.find("link")
                    guid_el = it.find("guid")
                    pub_el = it.find("pubDate")
                    if link_el is None or not (link_el.text or "").startswith(eff_base):
                        errors.append("feed.xml item missing valid <link> starting with base_url")
                    if guid_el is None or not (guid_el.text or "").startswith(eff_base):
                        errors.append("feed.xml item missing valid <guid>")
                    if pub_el is None or not (pub_el.text or "").strip():
                        errors.append("feed.xml item missing <pubDate>")
        except ET.ParseError as exc:
            errors.append(f"feed.xml XML parse error: {exc}")

    # 6. Validate sitemap.xml
    sitemap_urls = 0
    sitemap_path = sdir / "sitemap.xml"
    if sitemap_path.is_file():
        try:
            sm_xml = ET.fromstring(sitemap_path.read_text(encoding="utf-8"))
            ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
            locs = [
                (el.text or "").strip()
                for el in sm_xml.findall("sm:url/sm:loc", ns)
            ]
            if not locs:
                locs = [(el.text or "").strip() for el in sm_xml.findall(".//loc")]
            sitemap_urls = len(locs)
            expected_urls = 4 + len(years_seen) + len(months_seen) + len(committed)
            if sitemap_urls != expected_urls:
                errors.append(f"sitemap.xml url count={sitemap_urls} != expected {expected_urls}")
            for loc in locs:
                if not loc.startswith(eff_base):
                    errors.append(f"sitemap.xml loc does not start with base_url: {loc}")
        except ET.ParseError as exc:
            errors.append(f"sitemap.xml XML parse error: {exc}")

    # 7. Validate archive/search-index.json
    idx_path = sdir / "archive" / "search-index.json"
    if idx_path.is_file():
        try:
            idx_doc = json.loads(idx_path.read_text(encoding="utf-8"))
            eds = idx_doc.get("editions") or []
            if int(idx_doc.get("count", -1)) != len(committed) or len(eds) != len(committed):
                errors.append(f"search-index.json count mismatch: {idx_doc.get('count')}/{len(eds)} != {len(committed)}")
            for row in eds:
                for key in ("path", "interactive_path", "edition_png", "linkedin_png", "thumb_edition", "thumb_linkedin"):
                    rel_val = str(row.get(key) or "")
                    if not rel_val or not _exists_exact_case(sdir, sdir / rel_val):
                        errors.append(f"search-index.json {row.get('date')} broken {key}: {rel_val}")
        except Exception as exc:
            errors.append(f"archive/search-index.json invalid JSON: {exc}")

    # 8. Validate assets/ontology.json & assets/items-index.json referential integrity
    ont_doc: dict[str, Any] | None = None
    ont_path = sdir / "assets" / "ontology.json"
    if ont_path.is_file():
        try:
            ont_doc = json.loads(ont_path.read_text(encoding="utf-8"))
            if len(ont_doc.get("editions") or []) != len(committed):
                errors.append(f"assets/ontology.json editions count mismatch != {len(committed)}")
            if not (ont_doc.get("domains") or []) or not (ont_doc.get("concepts") or []):
                errors.append("assets/ontology.json missing domains or concepts")
            for shard in ont_doc.get("item_shards") or []:
                rel_shard = str(shard or "").strip()
                if not rel_shard or rel_shard.startswith("/") or not _exists_exact_case(sdir, sdir / rel_shard):
                    errors.append(f"assets/ontology.json broken item_shard: {rel_shard}")
        except Exception as exc:
            errors.append(f"assets/ontology.json invalid JSON: {exc}")

    items_path = sdir / "assets" / "items-index.json"
    if items_path.is_file():
        try:
            it_doc = json.loads(items_path.read_text(encoding="utf-8"))
            items_list = it_doc.get("items") or []
            if not items_list:
                errors.append("assets/items-index.json contains zero items")
            c_keys = it_doc.get("concept_keys") or []
            e_keys = it_doc.get("entity_keys") or []
            cl_keys = it_doc.get("cluster_keys") or []
            if ont_doc is not None:
                valid_c = {c.get("id") for c in (ont_doc.get("concepts") or [])}
                valid_e = {e.get("id") for e in (ont_doc.get("entities") or [])}
                valid_cl = {cl.get("id") for cl in (ont_doc.get("clusters") or [])}
                bad_c = [k for k in c_keys if k not in valid_c]
                bad_e = [k for k in e_keys if k not in valid_e]
                bad_cl = [k for k in cl_keys if k not in valid_cl]
                if bad_c:
                    errors.append(f"assets/items-index.json unknown concept_keys: {bad_c[:5]}")
                if bad_e:
                    errors.append(f"assets/items-index.json unknown entity_keys: {bad_e[:5]}")
                if bad_cl:
                    errors.append(f"assets/items-index.json unknown cluster_keys: {bad_cl[:5]}")
            for idx_i, row in enumerate(items_list):
                for ci in row.get("c") or []:
                    if not isinstance(ci, int) or ci < 0 or ci >= len(c_keys):
                        errors.append(f"assets/items-index.json item[{idx_i}] out-of-range concept index: {ci}")
                        break
                for ei in row.get("e") or []:
                    if not isinstance(ei, int) or ei < 0 or ei >= len(e_keys):
                        errors.append(f"assets/items-index.json item[{idx_i}] out-of-range entity index: {ei}")
                        break
                cli = row.get("cl")
                if cli is not None and (not isinstance(cli, int) or cli < 0 or cli >= len(cl_keys)):
                    errors.append(f"assets/items-index.json item[{idx_i}] out-of-range cluster index: {cli}")
        except Exception as exc:
            errors.append(f"assets/items-index.json invalid JSON: {exc}")

    stats = {
        "editions": len(committed),
        "html_pages": len(html_files),
        "links": total_links,
        "feed_items": feed_items,
        "sitemap_urls": sitemap_urls,
    }
    return len(errors) == 0, errors, stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit static GitHub Pages output (_site/).")
    parser.add_argument("--site-dir", help="Site directory to audit (defaults to _site/)")
    parser.add_argument("--base-url", help="Expected canonical base URL")
    args = parser.parse_args(argv)

    sdir = Path(args.site_dir).expanduser().resolve() if args.site_dir else None
    ok, errors, stats = audit_site(site_dir=sdir, base_url=args.base_url)
    print(
        f"PAGES_AUDIT_STATS: editions={stats.get('editions', 0)} html_pages={stats.get('html_pages', 0)} "
        f"links={stats.get('links', 0)} feed_items={stats.get('feed_items', 0)} "
        f"sitemap_urls={stats.get('sitemap_urls', 0)}"
    )
    for err in errors:
        print(f"  [PAGES AUDIT FAIL] {err}")
    print("PAGES_AUDIT: PASS" if ok else "PAGES_AUDIT: FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
