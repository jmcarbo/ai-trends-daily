#!/usr/bin/env python3
"""Deterministically build the hierarchical GitHub README browser for ai-trends-daily.

Generates:
  README.md                         Root overview, latest edition showcase (thumbnail previews), runnable Quick Start, and lightweight Year -> Month -> Day browser
  editions/YYYY/README.md           Year index linking to month galleries (with top & bottom navigation)
  editions/YYYY/MM/README.md        Month visual thumbnail gallery grouped by calendar-scoped ISO week (with cross-month week notes)
  editions/YYYY/MM/DD/README.md     Day briefing with full-res LinkedIn + Broadsheet PNGs, copyable caption, source table, and symmetric Prev/Next nav

GitHub rendering safety rules enforced throughout:
  - Pure GitHub-sanitized HTML inside <details> (never Markdown pipe tables inside <details>)
  - Zero <blockquote> indentation wrappers and zero interactive <a> nested inside <summary>
  - Zero eager archive thumbnail walls on Root README (Root embeds ONLY Latest Edition thumbnails -> O(1) bandwidth forever)
  - No style=, loading=, or hardcoded height= attributes on <img> tags (preserves aspect ratio on mobile viewports)
  - Minimal relative paths via os.path.relpath, exact lowercase filenames (Linux case-safe)
"""
from __future__ import annotations

import calendar
import datetime as dt
import html
import json
import os
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from common import (  # noqa: E402
    PILLAR_LABELS,
    edition_pages_url,
    editions_root,
    list_committed_editions,
    load_config,
    month_pages_url,
    pages_base_url,
    repo_root,
    year_pages_url,
)

E = html.escape


def _rel(from_dir: Path, target: Path) -> str:
    return Path(os.path.relpath(target, from_dir)).as_posix()


def _plural(n: int, singular: str, plural: str | None = None) -> str:
    return f"{n} {singular if n == 1 else (plural or singular + 's')}"


def _fmt_short_date(d: dt.date) -> str:
    return f"{d.day} {d.strftime('%b %Y')}"


def _fmt_month_day(d: dt.date) -> str:
    return f"{d.strftime('%b')} {d.day}"


def _fmt_long_date(d: dt.date) -> str:
    return f"{d.strftime('%A')}, {d.day} {d.strftime('%B %Y')}"


def _load_all_editions() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for day, path in list_committed_editions():
        doc = json.loads(path.read_text(encoding="utf-8"))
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
                "dir": path.parent,
                "doc": doc,
            }
        )
    records.sort(key=lambda r: r["date"])
    return records


def _week_label(week_items: list[dict[str, Any]], iso_week: int) -> str:
    dates = sorted(r["date_obj"] for r in week_items)
    first, last = dates[0], dates[-1]
    span = _fmt_month_day(first) if first == last else f"{_fmt_month_day(first)} – {_fmt_month_day(last)}"
    return f"Week {iso_week:02d} ({span}) — {_plural(len(week_items), 'edition')}"


def _group_month_by_week(month_items: list[dict[str, Any]]) -> list[tuple[int, list[dict[str, Any]]]]:
    """Group a single calendar month's editions by ISO week, preserving strict calendar-month boundaries."""
    by_wk: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for item in month_items:
        by_wk[item["iso_week"]].append(item)
    groups: list[tuple[int, list[dict[str, Any]]]] = []
    for wk, items in by_wk.items():
        items.sort(key=lambda r: r["date"], reverse=True)
        groups.append((wk, items))
    groups.sort(key=lambda pair: pair[1][0]["date"], reverse=True)
    return groups


def _day_thumb_path(item: dict[str, Any], variant: str, from_dir: Path) -> str:
    thumb = item["dir"] / "thumbs" / f"{variant}.jpg"
    full = item["dir"] / f"{variant}.png"
    return _rel(from_dir, thumb if thumb.is_file() else full)


def _build_day_readme(
    item: dict[str, Any],
    prev_item: dict[str, Any] | None,
    next_item: dict[str, Any] | None,
) -> str:
    doc = item["doc"]
    mh = doc["masthead"]
    sh = doc["source_health"]
    d = item["date_obj"]
    cur_dir = item["dir"]
    month_name = calendar.month_name[d.month]
    ed_num = int(doc.get("edition_number", 1))
    trends = sorted(doc["trends"], key=lambda t: int(t["rank"]))
    radar = doc["radar"]

    root_link = _rel(cur_dir, repo_root() / "README.md")
    year_link = _rel(cur_dir, editions_root() / f"{d.year:04d}" / "README.md")
    month_link = _rel(cur_dir, editions_root() / f"{d.year:04d}" / f"{d.month:02d}" / "README.md")

    prev_link = (
        f"[← {prev_item['date']}]({_rel(cur_dir, prev_item['dir'] / 'README.md')})"
        if prev_item
        else "← First Edition"
    )
    next_link = (
        f"[{next_item['date']} →]({_rel(cur_dir, next_item['dir'] / 'README.md')})"
        if next_item
        else "Latest Edition →"
    )

    caption_path = cur_dir / "linkedin-caption.txt"
    caption_raw = caption_path.read_text(encoding="utf-8").strip() if caption_path.is_file() else ""
    post_body, first_comment = caption_raw, ""
    marker = "--- FIRST COMMENT (PRIMARY SOURCES) ---"
    if marker in caption_raw:
        parts = caption_raw.split(marker, 1)
        post_body = parts[0].strip()
        first_comment = parts[1].strip()

    ledger_rows: list[str] = []
    for t in trends:
        cat_label = PILLAR_LABELS.get(t["category"], t["category"])
        src0 = (t.get("sources") or [{}])[0]
        src_url = src0.get("url", "")
        src_pub = src0.get("publisher") or src0.get("label") or "Source"
        hl_cell = f"[{t['headline']}]({src_url})" if src_url else t["headline"]
        ledger_rows.append(
            f"| #{t['rank']} | {cat_label} | **{t['heat']}** | {t['velocity']} | {hl_cell} — {t['why_it_matters']} | {src_pub} |"
        )

    radar_rows: list[str] = []
    for r in radar:
        url = r.get("url", "")
        if r["slot"] == "figure":
            label = f"**{r['big_figure']}** ({r['source_label']})"
        else:
            label = f"**{r['title']}** ({r['metric']})"
        title_cell = f"[{label}]({url})" if url else label
        radar_rows.append(f"| {r['kicker']} | {title_cell} | {r['note']} |")

    total_feeds = int(sh["ok"]) + int(sh["degraded"]) + int(sh["unavailable"])
    mode_label = "historical archive sources" if sh.get("mode") == "historical_backfill" else "live public feeds"
    lemma = str(load_config().get("lemma") or "Engineered by JM Carbo-Arnau, distilled by Neon.").strip()
    pages_url = edition_pages_url(item["date"])

    lines = [
        f"# AI Trends Daily — {_fmt_long_date(d)}",
        "",
        f"[Home]({root_link}) / [{d.year}]({year_link}) / [{month_name} {d.year}]({month_link}) &nbsp;|&nbsp; {prev_link} &nbsp;·&nbsp; {next_link}",
        "",
        f"**Web Edition (GitHub Pages):** [Read Day Briefing]({pages_url}) · [Open Live Interactive Broadsheet]({pages_url}edition.html)",
        "",
        f"> **Ed. #{ed_num:03d}** · **Pulse {mh['pulse_index']}/100 ({mh['pulse_band']})** · **{mh['mood_label']}**  ",
        f"> {mh['tagline']}",
        "",
        "## Graphics",
        "",
        "<table>",
        "  <thead>",
        "    <tr>",
        '      <th align="center">LinkedIn Poster (4:5 · #03 Swiss Monolith · 2160×2700)</th>',
        '      <th align="center">Daily Broadsheet (16:9 · 3840×2160)</th>',
        "    </tr>",
        "  </thead>",
        "  <tbody>",
        "    <tr>",
        f'      <td align="center"><a href="linkedin.png"><img src="linkedin.png" width="340" alt="LinkedIn 4:5 poster for {item["date"]}"></a><br><a href="linkedin.png">LinkedIn PNG (2160×2700)</a> · <a href="linkedin-caption.txt">LinkedIn Caption</a></td>',
        f'      <td align="center"><a href="edition.png"><img src="edition.png" width="520" alt="16:9 broadsheet for {item["date"]}"></a><br><a href="edition.png">Broadsheet PNG (3840×2160)</a> · <a href="edition.html">HTML Source (edition.html)</a> · <a href="edition.json">JSON Data</a></td>',
        "    </tr>",
        "  </tbody>",
        "</table>",
        "",
        f"## Ranked Signals (#1–#{len(trends)})",
        "",
        "| Rank | Pillar | Heat | Velocity | Signal | Primary Source |",
        "|---:|---|---:|---:|---|---|",
        *ledger_rows,
        "",
        "## Builder Radar",
        "",
        "| Slot | Highlight | Note |",
        "|---|---|---|",
        *radar_rows,
        "",
    ]

    if post_body:
        lines.extend(["## LinkedIn Post Caption", "", "```text", post_body, "```", ""])

    if first_comment:
        lines.extend(
            [
                "<details>",
                "<summary><strong>First Comment — Primary Source Links</strong></summary>",
                "",
                "```text",
                first_comment,
                "```",
                "",
                "</details>",
                "",
            ]
        )

    lines.extend(
        [
            "---",
            "",
            f"*Compiled from {sh['ok']}/{total_feeds} {mode_label} ({sh['total_raw_signals']} signals → {sh['total_clusters']} clusters). {lemma}*",
            "",
            f"{prev_link} &nbsp;·&nbsp; [{month_name} {d.year}]({month_link}) &nbsp;·&nbsp; {next_link}",
            "",
        ]
    )
    return "\n".join(lines)


def _build_month_readme(
    year: int,
    month: int,
    month_items: list[dict[str, Any]],
    prev_month: tuple[int, int] | None,
    next_month: tuple[int, int] | None,
    iso_week_months: dict[tuple[int, int], list[tuple[int, int]]],
) -> str:
    month_dir = editions_root() / f"{year:04d}" / f"{month:02d}"
    month_name = calendar.month_name[month]
    week_groups = _group_month_by_week(month_items)

    root_link = _rel(month_dir, repo_root() / "README.md")
    year_link = _rel(month_dir, editions_root() / f"{year:04d}" / "README.md")

    prev_link = (
        f"[← {calendar.month_name[prev_month[1]]} {prev_month[0]}]({_rel(month_dir, editions_root() / f'{prev_month[0]:04d}' / f'{prev_month[1]:02d}' / 'README.md')})"
        if prev_month
        else "← Earliest Month"
    )
    next_link = (
        f"[{calendar.month_name[next_month[1]]} {next_month[0]} →]({_rel(month_dir, editions_root() / f'{next_month[0]:04d}' / f'{next_month[1]:02d}' / 'README.md')})"
        if next_month
        else "Latest Month →"
    )

    month_pages = month_pages_url(year, month)

    lines = [
        f"# AI Trends Daily — {month_name} {year}",
        "",
        f"[Home]({root_link}) / [{year}]({year_link}) / **{month_name} {year}** &nbsp;|&nbsp; {prev_link} &nbsp;·&nbsp; {next_link}",
        "",
        f"**Web Gallery (GitHub Pages):** [Open {month_name} {year} Gallery]({month_pages})",
        "",
        f"**{_plural(len(month_items), 'daily edition')}** archived for {month_name} {year}. Click any thumbnail or date to open full-resolution graphics, source tables, and LinkedIn captions.",
        "",
    ]

    for wk, wk_items in week_groups:
        iso_y = wk_items[0]["iso_year"]
        lines.append(f"## {_week_label(wk_items, wk)}")
        lines.append("")

        # Cross-month week continuation note when an ISO week spans two calendar months (e.g. Week 49: Nov 30 & Dec 1)
        peers = [ym for ym in iso_week_months.get((iso_y, wk), []) if ym != (year, month)]
        if peers:
            notes = []
            for py, pm in peers:
                pm_name = calendar.month_name[pm]
                pm_rel = _rel(month_dir, editions_root() / f"{py:04d}" / f"{pm:02d}" / "README.md")
                direction = "continues from" if (py, pm) < (year, month) else "continues in"
                notes.append(f"{direction} [{pm_name} {py}]({pm_rel})")
            lines.append(f"*ISO Week {wk:02d} {' and '.join(notes)}.*")
            lines.append("")

        lines.append("<table>")
        lines.append("  <thead>")
        lines.append("    <tr>")
        lines.append('      <th align="left">Date</th>')
        lines.append('      <th align="center">LinkedIn (4:5)</th>')
        lines.append('      <th align="center">Broadsheet (16:9)</th>')
        lines.append('      <th align="left">Lead Signal &amp; Assets</th>')
        lines.append("    </tr>")
        lines.append("  </thead>")
        lines.append("  <tbody>")
        for r in wk_items:
            dd = f"{r['day']:02d}"
            doc = r["doc"]
            mh = doc["masthead"]
            hero = sorted(doc["trends"], key=lambda t: int(t["rank"]))[0]
            li_thumb = _day_thumb_path(r, "linkedin", month_dir)
            ed_thumb = _day_thumb_path(r, "edition", month_dir)
            ed_num = int(doc.get("edition_number", 1))
            lines.append("    <tr>")
            lines.append(
                f'      <td><a href="{dd}/README.md"><strong>{r["date"]}</strong></a><br>Ed. #{ed_num:03d}</td>'
            )
            lines.append(
                f'      <td align="center"><a href="{dd}/linkedin.png"><img src="{li_thumb}" width="112" alt="LinkedIn {r["date"]}"></a></td>'
            )
            lines.append(
                f'      <td align="center"><a href="{dd}/edition.png"><img src="{ed_thumb}" width="208" alt="Broadsheet {r["date"]}"></a></td>'
            )
            lines.append(
                f'      <td><strong>{E(hero["headline"])}</strong><br>'
                f'Pulse <strong>{mh["pulse_index"]}</strong> ({E(mh["pulse_band"])}) · {E(mh["mood_label"])}<br>'
                f'<a href="{dd}/README.md">Day Briefing</a> · <a href="{dd}/linkedin.png">LinkedIn PNG</a> · '
                f'<a href="{dd}/edition.png">Broadsheet PNG</a> · <a href="{dd}/edition.html">HTML Source</a></td>'
            )
            lines.append("    </tr>")
        lines.append("  </tbody>")
        lines.append("</table>")
        lines.append("")

    lines.extend(
        [
            "---",
            "",
            f"{prev_link} &nbsp;·&nbsp; [{year} Overview]({year_link}) &nbsp;·&nbsp; {next_link}",
            "",
        ]
    )
    return "\n".join(lines)


def _build_year_readme(year: int, year_items: list[dict[str, Any]]) -> str:
    year_dir = editions_root() / f"{year:04d}"
    root_link = _rel(year_dir, repo_root() / "README.md")

    by_month: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in year_items:
        by_month[r["month"]].append(r)

    year_pages = year_pages_url(year)

    lines = [
        f"# AI Trends Daily — {year} Archive",
        "",
        f"[Home]({root_link}) / **{year}**",
        "",
        f"**Web Archive (GitHub Pages):** [Open {year} Overview]({year_pages})",
        "",
        f"**{_plural(len(year_items), 'daily edition')}** across **{_plural(len(by_month), 'month')}**.",
        "",
        "| Month | Editions | Date Range | Avg Pulse | Visual Gallery |",
        "|---|---:|---|---:|---|",
    ]
    for m in sorted(by_month.keys(), reverse=True):
        m_items = sorted(by_month[m], key=lambda r: r["date"])
        m_name = calendar.month_name[m]
        avg_pulse = round(sum(int(r["doc"]["masthead"]["pulse_index"]) for r in m_items) / len(m_items))
        first_d, last_d = m_items[0]["date"], m_items[-1]["date"]
        rng = first_d if first_d == last_d else f"{first_d} → {last_d}"
        lines.append(
            f"| **{m_name} {year}** | {len(m_items)} | {rng} | {avg_pulse}/100 | [Open {m_name} Gallery]({m:02d}/README.md) |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            f"[← Back to Repository Home]({root_link})",
            "",
        ]
    )
    return "\n".join(lines)


def _build_root_readme(records: list[dict[str, Any]]) -> str:
    root = repo_root()
    lemma = str(load_config().get("lemma") or "Engineered by JM Carbo-Arnau, distilled by Neon.").strip()
    latest = records[-1]
    earliest = records[0]
    lat_doc = latest["doc"]
    lat_mh = lat_doc["masthead"]
    lat_hero = sorted(lat_doc["trends"], key=lambda t: int(t["rank"]))[0]
    lat_rel = f"editions/{latest['year']:04d}/{latest['month']:02d}/{latest['day']:02d}"
    lat_li_thumb = _day_thumb_path(latest, "linkedin", root)
    lat_ed_thumb = _day_thumb_path(latest, "edition", root)
    base_url = pages_base_url()
    lat_pages_url = edition_pages_url(latest["date"])

    by_year: dict[int, dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for r in records:
        by_year[r["year"]][r["month"]].append(r)

    lines = [
        "# AI Trends Daily",
        "",
        f"**Live GitHub Pages Edition Browser:** [{base_url}/]({base_url}/) · "
        f"[Archive & Search]({base_url}/archive/) · [RSS Feed]({base_url}/feed.xml)",
        "",
        "Automated daily visual intelligence briefings for the AI ecosystem — generating two publication-grade graphics every day:",
        "",
        "- **LinkedIn Poster (`4:5`, `2160×2700`)** — *#03 Swiss Monolith* poster engineered for effortless mobile readability (`≥ 28px` typography floor).",
        "- **Daily Broadsheet (`16:9`, `3840×2160` + self-contained HTML)** — 5-pillar signal landscape, ranked velocity ledger, and builder radar.",
        "",
        f"> *{lemma}*",
        "",
        f"## Latest Edition — {latest['date']} (Ed. #{int(lat_doc.get('edition_number', len(records))):03d})",
        "",
        f"**{lat_hero['headline']}** — Pulse **{lat_mh['pulse_index']}/100 ({lat_mh['pulse_band']})** · **{lat_mh['mood_label']}**  ",
        f"{lat_mh['tagline']}  ",
        f"**Read Live on GitHub Pages:** [Day Briefing]({lat_pages_url}) · [Interactive Broadsheet]({lat_pages_url}edition.html)",
        "",
        "<table>",
        "  <thead>",
        "    <tr>",
        '      <th align="center">LinkedIn Poster (4:5 · #03 Swiss Monolith)</th>',
        '      <th align="center">Daily Broadsheet (16:9)</th>',
        "    </tr>",
        "  </thead>",
        "  <tbody>",
        "    <tr>",
        f'      <td align="center"><a href="{lat_rel}/linkedin.png"><img src="{lat_li_thumb}" width="320" alt="Latest LinkedIn poster {latest["date"]}"></a><br><a href="{lat_rel}/linkedin.png">LinkedIn PNG (2160×2700)</a> · <a href="{lat_rel}/linkedin-caption.txt">LinkedIn Caption</a></td>',
        f'      <td align="center"><a href="{lat_rel}/edition.png"><img src="{lat_ed_thumb}" width="480" alt="Latest broadsheet {latest["date"]}"></a><br><a href="{lat_rel}/edition.png">Broadsheet PNG (3840×2160)</a> · <a href="{lat_rel}/README.md">Day Briefing</a> · <a href="{lat_rel}/edition.html">HTML Source</a></td>',
        "    </tr>",
        "  </tbody>",
        "</table>",
        "",
        "---",
        "",
        "## Browse Archive Hierarchically (`Year → Month → Day`)",
        "",
        f"Covering **{_plural(len(records), 'daily edition')}** from **{earliest['date']}** to **{latest['date']}**. Open any **Month Gallery** for visual thumbnail grids grouped by week, or expand a month below for fast day-by-day links.",
        "",
    ]

    sorted_years = sorted(by_year.keys(), reverse=True)
    for y_idx, year in enumerate(sorted_years):
        months_map = by_year[year]
        y_items = [r for m_list in months_map.values() for r in m_list]
        y_first = min(r["date"] for r in y_items)
        y_last = max(r["date"] for r in y_items)
        y_span = y_first if y_first == y_last else f"{y_first} → {y_last}"
        y_open = " open" if y_idx == 0 else ""

        lines.append(f"<details{y_open}>")
        lines.append(f"<summary><strong>{year}</strong> — {_plural(len(y_items), 'edition')} ({y_span})</summary>")
        lines.append("")
        lines.append(f'<p>Browse <a href="editions/{year:04d}/README.md"><strong>{year} Year Overview</strong></a> or open a Month Visual Gallery below:</p>')
        lines.append("")
        lines.append("<table>")
        lines.append("  <thead>")
        lines.append("    <tr>")
        lines.append('      <th align="left">Month</th>')
        lines.append('      <th align="right">Editions</th>')
        lines.append('      <th align="left">Date Range</th>')
        lines.append('      <th align="right">Avg Pulse</th>')
        lines.append('      <th align="left">Visual Gallery</th>')
        lines.append("    </tr>")
        lines.append("  </thead>")
        lines.append("  <tbody>")

        sorted_months = sorted(months_map.keys(), reverse=True)
        for month in sorted_months:
            m_items = sorted(months_map[month], key=lambda r: r["date"])
            m_name = calendar.month_name[month]
            avg_p = round(sum(int(r["doc"]["masthead"]["pulse_index"]) for r in m_items) / len(m_items))
            rng = m_items[0]["date"] if m_items[0]["date"] == m_items[-1]["date"] else f"{m_items[0]['date']} → {m_items[-1]['date']}"
            lines.append("    <tr>")
            lines.append(f"      <td><strong>{m_name} {year}</strong></td>")
            lines.append(f'      <td align="right">{len(m_items)}</td>')
            lines.append(f"      <td>{rng}</td>")
            lines.append(f'      <td align="right">{avg_p}/100</td>')
            lines.append(f'      <td><a href="editions/{year:04d}/{month:02d}/README.md">Open {m_name} Visual Gallery →</a></td>')
            lines.append("    </tr>")
        lines.append("  </tbody>")
        lines.append("</table>")
        lines.append("")

        for month in sorted_months:
            m_items = sorted(months_map[month], key=lambda r: r["date"], reverse=True)
            m_name = calendar.month_name[month]
            lines.append("<details>")
            lines.append(f"<summary><strong>{m_name} {year} — Day Index ({_plural(len(m_items), 'edition')})</strong></summary>")
            lines.append("")
            lines.append(
                f'<p><a href="editions/{year:04d}/{month:02d}/README.md"><strong>Open {m_name} {year} Visual Thumbnail Gallery →</strong></a></p>'
            )
            lines.append("")
            lines.append("<table>")
            lines.append("  <thead>")
            lines.append("    <tr>")
            lines.append('      <th align="left">Date</th>')
            lines.append('      <th align="left">Ed.</th>')
            lines.append('      <th align="right">Pulse</th>')
            lines.append('      <th align="left">Lead Signal</th>')
            lines.append('      <th align="left">Graphics</th>')
            lines.append("    </tr>")
            lines.append("  </thead>")
            lines.append("  <tbody>")
            for r in m_items:
                rel_dir = f"editions/{r['year']:04d}/{r['month']:02d}/{r['day']:02d}/"
                doc = r["doc"]
                mh = doc["masthead"]
                hero = sorted(doc["trends"], key=lambda t: int(t["rank"]))[0]
                ed_num = int(doc.get("edition_number", 1))
                lines.append("    <tr>")
                lines.append(f'      <td><a href="{rel_dir}README.md"><strong>{r["date"]}</strong></a></td>')
                lines.append(f"      <td>Ed. #{ed_num:03d}</td>")
                lines.append(f'      <td align="right"><strong>{mh["pulse_index"]}</strong></td>')
                lines.append(f"      <td>{E(hero['headline'])}</td>")
                lines.append(
                    f'      <td><a href="{rel_dir}README.md">Day Briefing</a> · '
                    f'<a href="{rel_dir}linkedin.png">LinkedIn PNG</a> · '
                    f'<a href="{rel_dir}edition.png">Broadsheet PNG</a></td>'
                )
                lines.append("    </tr>")
            lines.append("  </tbody>")
            lines.append("</table>")
            lines.append("")
            lines.append("</details>")
            lines.append("")

        lines.append("</details>")
        lines.append("")

    lines.extend(
        [
            "---",
            "",
            "## How to Generate Daily Graphics",
            "",
            "### 1. Prerequisites & Setup",
            "",
            "Requires **Python 3.11+** and **Playwright Chromium** (no paid API keys required):",
            "",
            "```bash",
            "git clone https://github.com/jmcarbo/ai-trends-daily.git",
            "cd ai-trends-daily",
            "pip install -r requirements.txt",
            "playwright install chromium",
            "```",
            "",
            "### 2. One-Command Daily Run (Recommended)",
            "",
            "Runs the complete live pipeline end-to-end — fetches all **23 public AI feeds**, curates `edition.json`, renders both graphics + thumbnails in one headless Chromium pass, verifies all **14 automated QA gates (`G1–G7` + `L1–L7`)**, rebuilds the hierarchical READMEs, and audits every link and binary asset:",
            "",
            "```bash",
            "python3 scripts/generate_daily.py",
            "```",
            "",
            "Useful options:",
            "",
            "```bash",
            "# Optional: enable AI editorial headline polish via Gemini (falls back cleanly if unset)",
            "GEMINI_API_KEY=your_key python3 scripts/generate_daily.py --force",
            "",
            "# Force re-render today's edition or target a specific date",
            "python3 scripts/generate_daily.py --force --date 2026-12-02",
            "",
            "# Re-curate and re-render from an existing .runs/YYYY/MM/DD/ snapshot without re-fetching",
            "python3 scripts/generate_daily.py --from-run .runs/2026/12/01 --force --no-llm",
            "```",
            "",
            "#### Generated Outputs (`editions/YYYY/MM/DD/`)",
            "",
            "| File | Format | Purpose |",
            "|---|---|---|",
            "| `linkedin.png` | `2160×2700` PNG (4:5 @ 2x) | **#03 Swiss Monolith** LinkedIn poster (`≥ 28px` mobile floor) |",
            "| `linkedin-caption.txt` | Plain text | Ready-to-post LinkedIn copy + first-comment primary source URLs |",
            "| `edition.png` | `3840×2160` PNG (16:9 @ 2x) | Widescreen daily broadsheet (signal landscape, ranked ledger, radar) |",
            "| `edition.html` | Self-contained HTML/SVG | Interactive local broadsheet with pillar filtering & source drawer |",
            "| `edition.json` | Schema v1.0 JSON | Structured edition payload with full provenance cluster IDs |",
            "| `thumbs/linkedin.jpg`, `thumbs/edition.jpg` | `320×400` / `480×270` JPEG | Fast-loading thumbnails for GitHub README galleries |",
            "| `README.md` | Markdown | Day briefing page with graphics, source tables, and Prev/Next nav |",
            "",
            "### 3. Automated Daily Scheduling & GitHub Pages Deployment",
            "",
            "- **GitHub Actions (manual generation):** [`.github/workflows/daily.yml`](.github/workflows/daily.yml) supports manual triggers via **Actions → Generate Daily AI Trends Graphics → Run workflow** (scheduled GitHub Actions generation is disabled in favor of editorial-polished daily automation). Optionally add `GEMINI_API_KEY` under *Settings → Secrets and variables → Actions* for AI headline polish; without it, the workflow runs in zero-key deterministic mode.",
            "- **GitHub Pages (automatic deploy):** [`.github/workflows/pages.yml`](.github/workflows/pages.yml) builds `_site/` with `scripts/build_pages.py --clean`, audits every link/SEO/XML file via `scripts/audit_pages.py`, and deploys whenever `editions/**` is pushed to `main` or `Generate Daily AI Trends Graphics` finishes.",
            "- **Local `cron` (macOS / Linux):**",
            "",
            "```cron",
            "30 8 * * * cd /path/to/ai-trends-daily && /usr/bin/env python3 scripts/generate_daily.py --force && git add README.md editions/ && git commit -m \"archive: daily edition $(date +\\%F)\" && git push",
            "```",
            "",
            "### 4. Backfilling Historical Dates, Static Site Build & Step-by-Step Commands",
            "",
            "```bash",
            "# Backfill any historical date range from public HN, Hugging Face, and GitHub archives",
            "python3 scripts/backfill.py --start 2026-12-02 --end 2026-12-02",
            "",
            "# Or run each pipeline stage individually:",
            "python3 scripts/fetch.py                                        # 1. Fetch 23 live feeds -> .runs/YYYY/MM/DD/",
            "python3 scripts/render.py .runs/YYYY/MM/DD/edition.json --force # 2. Render PNGs, HTML, thumbs & READMEs",
            "python3 scripts/verify.py editions/YYYY/MM/DD --variant both    # 3. Verify all 14 QA gates (G1-G7 + L1-L7)",
            "python3 scripts/build_readmes.py                                # 4. Rebuild hierarchical README tree",
            "python3 scripts/build_pages.py --clean                          # 5. Build static GitHub Pages site into _site/",
            "python3 scripts/audit_pages.py && python3 scripts/audit_repo.py && python3 tests/run_tests.py",
            "```",
            "",
            "### 5. Customization",
            "",
            "Edit [`config.json`](config.json) to adjust the `timezone`, `window_hours`, `pages_base_url`, public RSS/API `sources`, or the footer colophon `lemma` rendered on both graphics and LinkedIn captions.",
            "",
            "### Repository Structure",
            "",
            "```text",
            "ai-trends-daily/",
            "├── .github/workflows/",
            "│   ├── daily.yml               # Manual-only GitHub Actions generator (schedule disabled)",
            "│   ├── pages.yml               # Static site build & GitHub Pages deployment workflow",
            "│   ├── linkedin-publish.yml    # Manual/scheduled LinkedIn publishing via the official API",
            "│   ├── linkedin-token-health.yml # Weekly token-expiry reminder",
            "│   ├── security.yml            # Secret scan on push, PR, and weekly",
            "│   └── e2e.yml                 # e2e suite on push and PR",
            "├── LICENSE                     # MIT License",
            "├── config.json                 # Public feed definitions, thresholds, Pages URL, and colophon lemma",
            "├── requirements.txt            # Minimal runtime dependency (playwright)",
            "├── e2e.config.ts               # e2e runner (API-only LinkedIn target)",
            "├── package.json                # e2e + LinkedIn setup/publish scripts",
            "├── docs/LINKEDIN.md            # LinkedIn app, OAuth, publishing, and security notes",
            "├── scripts/",
            "│   ├── generate_daily.py       # One-command live daily generator (fetch -> curate -> render -> verify -> audit)",
            "│   ├── common.py               # Repo-relative paths, deterministic rolling history, Pages URL helpers",
            "│   ├── fetch.py                # Parallel 23-feed live signal collector & 3-layer topic clusterer",
            "│   ├── render.py               # 16:9 broadsheet HTML/SVG + 3840x2160 PNG renderer",
            "│   ├── render_linkedin.py      # #03 Swiss Monolith 4:5 LinkedIn 2160x2700 PNG + caption renderer",
            "│   ├── verify.py               # 14-gate automated QA verifier (G1-G7 desktop + L1-L7 LinkedIn)",
            "│   ├── backfill.py             # Historical public-archive backfill & batch renderer/verifier",
            "│   ├── build_readmes.py        # Deterministic hierarchical README generator",
            "│   ├── build_pages.py          # Zero-CDN static site generator (_site/) for GitHub Pages",
            "│   ├── audit_pages.py          # Zero-dependency _site/ link, SEO, XML, and asset auditor",
            "│   ├── audit_repo.py           # Zero-dependency link, case-safety, and binary asset auditor",
            "│   ├── scan_secrets.py         # Credential scan over tracked files and full git history",
            "│   ├── linkedin_page_setup.mjs # Pre-fills LinkedIn Page creation (one-time)",
            "│   ├── linkedin_app_setup.mjs  # Creates the developer app (one-time)",
            "│   ├── linkedin_enable_products.mjs # Enables Share on LinkedIn + OIDC",
            "│   ├── linkedin_oauth.mjs      # OAuth consent -> .secrets/linkedin-token.json",
            "│   ├── linkedin_renew.mjs      # Expiry check/renewal + GitHub secret sync",
            "│   ├── linkedin_publish.mjs    # Publishes/deletes posts via /rest/posts and /rest/images",
            "│   ├── lib/cli.mjs             # Strict option parser (unknown flags are errors)",
            "│   └── render_app_logo.mjs     # Square app logo renderer",
            "├── tests/",
            "│   ├── linkedin-auth.ts        # Shared env-or-file credential loader for e2e",
            "│   ├── linkedin-api.e2e.ts     # e2e: token identity, scope, image-upload contract",
            "│   ├── linkedin-caption.e2e.ts # e2e: caption merge contract for every edition",
            "│   ├── linkedin-publish.e2e.ts # e2e (opt-in): publish + delete a real CONNECTIONS post",
            "│   └── run_tests.py            # Zero-network unit test suite",
            "└── editions/YYYY/MM/DD/        # Committed daily graphics, JSON payloads, captions, and READMEs",
            "```",
            "",
            "## Publishing to LinkedIn (Official API)",
            "",
            "Editions are published through LinkedIn's official **Share on LinkedIn** (`w_member_social`) and **OpenID Connect** products — no browser automation at publish time. Setup is a one-time, human-in-the-loop portal flow.",
            "",
            "```bash",
            "npm install",
            "npm run linkedin:auth                            # OAuth consent -> .secrets/linkedin-token.json",
            "npm run linkedin:check                           # days left; exits 1 when renewal is due",
            "npm run linkedin:renew                           # consent when due, then sync GitHub secrets",
            "npm run linkedin:publish -- --date 2026-12-04    # PNG + caption via /rest/posts",
            "npm run test:e2e                                # token, caption and image-upload contracts, no model needed",
            "npm run security:scan                           # tracked files + full git history",
            "```",
            "",
            "GitHub Actions: `Publish to LinkedIn` runs manually (date, visibility, dry-run) and after the daily generator when the `LINKEDIN_AUTOPUBLISH` variable is `true`; `LinkedIn token health` reminds you before expiry; `Secret scan` runs on every push and weekly. The `record` job commits `editions/YYYY/MM/DD/linkedin-post.json` after publishing, so re-runs cannot double-post.",
            "",
            "See [`docs/LINKEDIN.md`](docs/LINKEDIN.md) for the Page/app identifiers, scopes, token lifetime, renewal, CI setup, and security notes.",
            "",
            "## License",
            "",
            "Code and templates are released under the [MIT License](LICENSE).",
            "",
        ]
    )
    return "\n".join(lines)


def build_all_readmes() -> dict[str, int]:
    """Deterministically generate Root, Year, Month, and Day READMEs from editions/YYYY/MM/DD/edition.json."""
    records = _load_all_editions()
    if not records:
        raise RuntimeError(f"No committed editions found under {editions_root()}")

    # Track which calendar months share each (iso_year, iso_week) for clean cross-month week notes
    iso_week_months: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    for r in records:
        key = (r["iso_year"], r["iso_week"])
        ym = (r["year"], r["month"])
        if ym not in iso_week_months[key]:
            iso_week_months[key].append(ym)
    for key in iso_week_months:
        iso_week_months[key].sort()

    written_days = 0
    for idx, item in enumerate(records):
        prev_item = records[idx - 1] if idx > 0 else None
        next_item = records[idx + 1] if idx + 1 < len(records) else None
        day_md = _build_day_readme(item, prev_item, next_item)
        (item["dir"] / "README.md").write_text(day_md, encoding="utf-8")
        written_days += 1

    by_ym: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
    by_year: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        by_ym[(r["year"], r["month"])].append(r)
        by_year[r["year"]].append(r)

    sorted_yms = sorted(by_ym.keys())
    written_months = 0
    for idx, ym in enumerate(sorted_yms):
        prev_ym = sorted_yms[idx - 1] if idx > 0 else None
        next_ym = sorted_yms[idx + 1] if idx + 1 < len(sorted_yms) else None
        y, m = ym
        m_md = _build_month_readme(y, m, by_ym[ym], prev_ym, next_ym, iso_week_months)
        (editions_root() / f"{y:04d}" / f"{m:02d}" / "README.md").write_text(m_md, encoding="utf-8")
        written_months += 1

    written_years = 0
    for y, y_items in sorted(by_year.items()):
        y_md = _build_year_readme(y, y_items)
        (editions_root() / f"{y:04d}" / "README.md").write_text(y_md, encoding="utf-8")
        written_years += 1

    root_md = _build_root_readme(records)
    (repo_root() / "README.md").write_text(root_md, encoding="utf-8")

    return {
        "days": written_days,
        "months": written_months,
        "years": written_years,
        "root_bytes": len(root_md.encode("utf-8")),
    }


def main() -> int:
    stats = build_all_readmes()
    print(
        f"READMES_BUILT: root={stats['root_bytes']}B years={stats['years']} "
        f"months={stats['months']} days={stats['days']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
