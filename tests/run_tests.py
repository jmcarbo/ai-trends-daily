#!/usr/bin/env python3
"""Zero-network unittest suite for the standalone ai-trends-daily repository."""
from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import audit_pages  # noqa: E402
import audit_repo  # noqa: E402
import backfill  # noqa: E402
import build_pages  # noqa: E402
import build_readmes  # noqa: E402
import common  # noqa: E402
import generate_daily  # noqa: E402
import ontology  # noqa: E402
import render  # noqa: E402
import render_linkedin  # noqa: E402
import verify  # noqa: E402


def _load_prepare_linkedin():
    script_path = REPO_ROOT / ".agents" / "skills" / "ai-trends-daily" / "scripts" / "prepare_linkedin.py"
    spec = importlib.util.spec_from_file_location("prepare_linkedin", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _dummy_png_bytes(width: int, height: int) -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", width, height)
        + b"\x08\x02\x00\x00\x00\x00\x00\x00\x00"
    )


def make_fixture_edition(day: str = "2026-11-15", ed_num: int = 1) -> dict:
    return {
        "schema_version": "1.0",
        "edition_date": day,
        "edition_number": ed_num,
        "generated_at": f"{day}T20:00:00Z",
        "timezone": "Europe/Madrid",
        "window_hours": 48,
        "masthead": {
            "title": "AI TRENDS DAILY",
            "kicker": "DAILY SIGNAL BRIEFING",
            "mood_label": "OPEN-WEIGHTS WAVE",
            "tagline": "Open model weights, agent runtimes, and inference benchmarks.",
            "pulse_index": 82,
            "pulse_band": "HEATED",
            "pulse_delta_label": "Archive baseline · 3 surging",
            "dominant_pillar": "opensource",
        },
        "source_health": {
            "mode": "historical_backfill",
            "source_label": "HN ALGOLIA · HUGGINGFACE · GITHUB ARCHIVES",
            "ok": 3,
            "degraded": 0,
            "unavailable": 0,
            "unavailable_names": [],
            "web_search_queries": 0,
            "total_raw_signals": 95,
            "total_clusters": 42,
        },
        "pillars": [
            {"id": "models", "label": "Frontier Models", "share_pct": 22, "trend_count": 1, "signal_count": 8},
            {"id": "agents", "label": "Agents & Dev", "share_pct": 20, "trend_count": 1, "signal_count": 9},
            {"id": "opensource", "label": "Open-Source", "share_pct": 24, "trend_count": 1, "signal_count": 12},
            {"id": "research", "label": "Research", "share_pct": 18, "trend_count": 1, "signal_count": 7},
            {"id": "industry", "label": "Industry", "share_pct": 16, "trend_count": 1, "signal_count": 6},
        ],
        "trends": [
            {
                "id": "open-weights-alpha",
                "rank": 1,
                "category": "opensource",
                "heat": 92,
                "velocity": 88,
                "raw_heat": 90,
                "stage": "breaking",
                "delta": {"direction": "new", "heat_delta": None, "days_active": 1},
                "kicker": "OPEN WEIGHTS",
                "bubble_label": "Open Weights Alpha",
                "bubble_meta": "H92 · 410 HN · 2/5",
                "headline": "Open Weights Alpha ships Apache-2.0 release",
                "why_it_matters": "Runs frontier coding tasks on a single workstation GPU.",
                "plain_headline": "New free AI model runs on one workstation.",
                "plain_summary": "Developers can run frontier coding AI locally without cloud API fees.",
                "key_metric": "410 HN · 205 cmt",
                "detail": "Open Weights Alpha released under Apache-2.0.",
                "cross_source": {"family_count": 2, "families": ["community", "code"], "signal_count": 2},
                "provenance": {"origin": "feeds", "cluster_ids": ["c_1"]},
                "sources": [{"label": "Release Post", "publisher": "GitHub", "family": "code", "url": "https://github.com/example/alpha", "metric_label": "410 HN"}],
            },
            {
                "id": "frontier-reasoner",
                "rank": 2,
                "category": "models",
                "heat": 85,
                "velocity": 80,
                "raw_heat": 82,
                "stage": "surging",
                "delta": {"direction": "new", "heat_delta": None, "days_active": 1},
                "kicker": "FRONTIER MODELS",
                "bubble_label": "Frontier Reasoner",
                "bubble_meta": "H85 · 320 HN · 1/5",
                "headline": "Frontier Reasoner cuts inference latency",
                "why_it_matters": "Faster test-time scaling lowers multi-step agent costs.",
                "plain_headline": "Reasoning AI cuts wait time",
                "key_metric": "320 HN · 140 cmt",
                "detail": "Latency benchmark on reasoning models.",
                "cross_source": {"family_count": 1, "families": ["community"], "signal_count": 1},
                "provenance": {"origin": "feeds", "cluster_ids": ["c_2"]},
                "sources": [{"label": "Benchmark", "publisher": "Example", "family": "community", "url": "https://example.com/reasoner", "metric_label": "320 HN"}],
            },
            {
                "id": "agent-sandbox",
                "rank": 3,
                "category": "agents",
                "heat": 78,
                "velocity": 74,
                "raw_heat": 76,
                "stage": "surging",
                "delta": {"direction": "new", "heat_delta": None, "days_active": 1},
                "kicker": "AGENTS & DEV",
                "bubble_label": "Agent Sandbox",
                "bubble_meta": "H78 · 210 HN · 1/5",
                "headline": "Lightweight microVM sandbox for coding agents",
                "why_it_matters": "Isolates autonomous terminal commands in 40 milliseconds.",
                "plain_headline": "Fast sandbox isolates AI agents",
                "key_metric": "210 HN · 88 cmt",
                "detail": "MicroVM sandbox for safe agent execution.",
                "cross_source": {"family_count": 1, "families": ["community"], "signal_count": 1},
                "provenance": {"origin": "feeds", "cluster_ids": ["c_3"]},
                "sources": [{"label": "Sandbox", "publisher": "GitHub", "family": "code", "url": "https://github.com/example/sandbox", "metric_label": "210 HN"}],
            },
            {
                "id": "sparse-attention-paper",
                "rank": 4,
                "category": "research",
                "heat": 72,
                "velocity": 62,
                "raw_heat": 70,
                "stage": "heating",
                "delta": {"direction": "new", "heat_delta": None, "days_active": 1},
                "kicker": "RESEARCH PAPER",
                "bubble_label": "Sparse Attention",
                "bubble_meta": "H72 · 84 HF · 1/5",
                "headline": "Sparse attention trims long-context memory",
                "why_it_matters": "Cuts KV-cache footprint by half at 128K tokens.",
                "plain_headline": "New method halves AI memory",
                "key_metric": "84 HF upvotes",
                "detail": "Sparse attention paper on HuggingFace.",
                "cross_source": {"family_count": 1, "families": ["research"], "signal_count": 1},
                "provenance": {"origin": "feeds", "cluster_ids": ["c_4"]},
                "sources": [{"label": "HF Paper", "publisher": "HuggingFace", "family": "research", "url": "https://huggingface.co/papers/2611.00001", "metric_label": "84 HF"}],
            },
            {
                "id": "eu-compute-grid",
                "rank": 5,
                "category": "industry",
                "heat": 65,
                "velocity": 54,
                "raw_heat": 64,
                "stage": "heating",
                "delta": {"direction": "new", "heat_delta": None, "days_active": 1},
                "kicker": "AI INDUSTRY",
                "bubble_label": "EU Compute Grid",
                "bubble_meta": "H65 · 150 HN · 1/5",
                "headline": "European cloud providers pool AI GPU clusters",
                "why_it_matters": "Shared sovereign capacity targets regional enterprise demand.",
                "plain_headline": "EU clouds pool AI GPU capacity",
                "key_metric": "150 HN · 70 cmt",
                "detail": "European GPU federation initiative.",
                "cross_source": {"family_count": 1, "families": ["community"], "signal_count": 1},
                "provenance": {"origin": "feeds", "cluster_ids": ["c_5"]},
                "sources": [{"label": "Announcement", "publisher": "Example", "family": "community", "url": "https://example.com/eu-grid", "metric_label": "150 HN"}],
            },
        ],
        "ambient_signals": [
            {"id": "amb-1", "category": "research", "velocity": 20, "heat": 52, "headline": "Small diffusion verifier benchmark", "metric_label": "31 HF", "url": "https://huggingface.co/papers/2611.00002", "cluster_id": "c_6"},
        ],
        "radar": [
            {"slot": "repo", "kicker": "TOP REPO", "title": "example/alpha", "note": "Apache-2.0 local inference engine.", "metric": "1.2k stars", "category": "opensource", "url": "https://github.com/example/alpha", "detail": "Alpha repo.", "provenance": {"origin": "feeds", "cluster_ids": ["c_1"]}},
            {"slot": "paper", "kicker": "STANDOUT PAPER", "title": "Sparse Attention KV", "note": "Halves memory at 128K context.", "metric": "84 HF upvotes", "category": "research", "url": "https://huggingface.co/papers/2611.00001", "detail": "Paper.", "provenance": {"origin": "feeds", "cluster_ids": ["c_4"]}},
            {"slot": "model", "kicker": "TRENDING MODEL", "title": "Alpha-32B-Instruct", "note": "Compact open-weight coding model.", "metric": "410 HN", "category": "models", "url": "https://github.com/example/alpha", "detail": "Model.", "provenance": {"origin": "feeds", "cluster_ids": ["c_1"]}},
            {"slot": "figure", "kicker": "BY THE NUMBERS", "big_figure": "410 pts", "note": "HN upvotes on Open Weights Alpha.", "plain_note": "Top AI discussion reached 410 points.", "source_label": "HN · Nov 15", "category": "opensource", "url": "https://github.com/example/alpha", "detail": "410 points.", "provenance": {"origin": "feeds", "cluster_ids": ["c_1"]}},
        ],
    }


class TestAiTrendsDailyRepo(unittest.TestCase):
    def test_precision_ai_classifier(self) -> None:
        self.assertTrue(backfill.is_precision_ai("DeepMind open-sources CellGemma cancer AI", "https://deepmind.google/blog/"))
        self.assertTrue(backfill.is_precision_ai("Show HN: Running Qwen3 locally with vLLM and FP8", "https://github.com/a/b"))
        self.assertFalse(backfill.is_precision_ai("Bitcoin surges past new all-time high on ETF inflows", "https://example.com/btc"))
        self.assertFalse(backfill.is_precision_ai("SpaceX Starship Flight 11 orbital test video", "https://spacex.com/"))
        self.assertFalse(backfill.is_precision_ai("CSS Grid subgrid browser compatibility notes", "https://mdn.io/"))

    def test_smart_trim_clean_boundaries(self) -> None:
        out = backfill.smart_trim("Show HN: A completely open-source framework for building autonomous agents with", 44, 7)
        self.assertLessEqual(len(out), 44)
        self.assertLessEqual(common.word_count(out), 7)
        self.assertFalse(out.lower().endswith(" with"))
        self.assertFalse(out.lower().endswith(" for"))

    def test_render_verify_and_readmes_isolated_repo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            old_env = os.environ.get("AI_TRENDS_REPO_ROOT")
            os.environ["AI_TRENDS_REPO_ROOT"] = td
            try:
                for idx, day in enumerate(("2026-11-30", "2026-12-01"), start=1):
                    ed = make_fixture_edition(day=day, ed_num=idx)
                    rdir = common.run_dir_for_date(day)
                    rdir.mkdir(parents=True, exist_ok=True)
                    common.write_json(rdir / "fetch-log.json", {"summary": {"ok": 3, "degraded": 0, "unavailable": 0}})
                    common.write_json(rdir / "raw_signals.json", {"clusters": [{"cluster_id": f"c_{k}"} for k in range(1, 7)]})
                    render.render_edition_day(ed, force=True, skip_png=True)
                    render_linkedin.render_linkedin_day(ed, run_dir=rdir, force=True, skip_png=True)
                    ok_d, _ = verify.verify_run(common.edition_dir(day), skip_browser=True, run_dir=rdir)
                    ok_l, _ = verify.verify_linkedin_run(common.edition_dir(day), skip_browser=True, run_dir=rdir)
                    self.assertTrue(ok_d)
                    self.assertTrue(ok_l)

                stats = build_readmes.build_all_readmes()
                self.assertEqual(stats["days"], 2)
                self.assertEqual(stats["months"], 2)
                self.assertEqual(stats["years"], 1)

                # Verify cross-month Prev/Next links exist
                nov30_md = (Path(td) / "editions/2026/11/30/README.md").read_text(encoding="utf-8")
                dec01_md = (Path(td) / "editions/2026/12/01/README.md").read_text(encoding="utf-8")
                self.assertIn("2026-12-01", nov30_md)
                self.assertIn("2026-11-30", dec01_md)

                # Verify Root README has clean hierarchical <details> without style=, loading=, blockquote, or <a> in <summary>
                root_md = (Path(td) / "README.md").read_text(encoding="utf-8")
                self.assertIn("<details open>", root_md)
                self.assertNotIn('loading="', root_md)
                self.assertNotIn('style="', root_md)
                self.assertNotIn("<blockquote>", root_md)
                self.assertIn("Engineered by JM Carbo-Arnau, distilled by Neon.", root_md)

                # Exercise audit_repo link extraction & case checker directly
                targets = audit_repo._extract_relative_targets(root_md)
                self.assertGreater(len(targets), 4)
                self.assertTrue(audit_repo._exists_exact_case(Path(td), Path(td) / "editions/2026/README.md"))
            finally:
                if old_env is None:
                    os.environ.pop("AI_TRENDS_REPO_ROOT", None)
                else:
                    os.environ["AI_TRENDS_REPO_ROOT"] = old_env

    def test_linkedin_min_font_floor_in_css(self) -> None:
        html_out = render_linkedin.render_linkedin_html(make_fixture_edition())
        self.assertIn("Engineered by JM Carbo-Arnau, distilled by Neon.", html_out)
        self.assertNotIn("<script", html_out.lower())
        self.assertIn("Content-Security-Policy", html_out)
        self.assertIn("overflow-wrap: anywhere", html_out)

    def test_keep_compounds_only_nowraps_short_tokens_and_breaks_slashes(self) -> None:
        short = render_linkedin.keep_compounds("AI-assisted LLM-built tooling")
        self.assertIn('<span class="nb">AI-assisted</span>', short)
        self.assertIn('<span class="nb">LLM-built</span>', short)
        long_slug = render_linkedin.keep_compounds("HF Space: OpenEvals/local-llm-leaderboard.")
        self.assertNotIn('<span class="nb">local-llm-leaderboard</span>', long_slug)
        self.assertIn("OpenEvals/<wbr>local-llm-leaderboard.", long_slug)

    def test_linkedin_long_hf_slug_hero_stays_inside_safe_frame(self) -> None:
        """Regression: HF Space/Dataset slugs must wrap instead of breaching the L1 safe frame."""
        try:
            import playwright.sync_api  # noqa: F401
        except Exception:
            self.skipTest("playwright unavailable")
        ed = make_fixture_edition()
        ed["trends"][0]["plain_headline"] = "HF Space: OpenEvals/local-llm-leaderboard."
        ed["trends"][0]["plain_summary"] = "Trending HuggingFace space (OpenEvals/local-llm-leaderboard)."
        ed["trends"][1]["plain_headline"] = "HF Dataset: aimar00/OpenFrontier-10K."
        ed["trends"][1]["plain_summary"] = "Trending HuggingFace dataset (aimar00/OpenFrontier-10K)."
        with tempfile.TemporaryDirectory() as td:
            html_path = Path(td) / "card.html"
            png_path = Path(td) / "card.png"
            html_path.write_text(render_linkedin.render_linkedin_html(ed), encoding="utf-8")
            render_linkedin.export_linkedin_png(html_path, png_path)
            audit = verify.run_linkedin_browser_audit(html_path, png_path)
            self.assertEqual(audit.get("l1Errors"), [])
            self.assertEqual(audit.get("l2Errors"), [])
            self.assertGreaterEqual(round(float(audit.get("minFont") or 0)), 26)

    def test_linkedin_card_fits_long_ideas(self) -> None:
        """The 4:5 card must render full mover sentences without clipping on long copy."""
        try:
            import playwright.sync_api  # noqa: F401
        except Exception:
            self.skipTest("playwright unavailable")
        html_basic = render_linkedin.render_linkedin_html(make_fixture_edition())
        self.assertNotIn('clamp-1"', html_basic)
        self.assertIn("li-row-why", html_basic)

        ed = make_fixture_edition()
        long_hl = [
            "Anthropic rewrites Claude agent runtimes worldwide.",
            "Open-weight models now match closed frontier labs.",
            "Claude agents rewrite enterprise workflows silently.",
        ]
        long_why = [
            "Officials say automated tools complicate export-control rules for vendors.",
            "Benchmarks show parity on coding while inference costs keep falling fast.",
            "Teams report the assistant quietly edits instructions across most prompts.",
        ]
        for t in ed["trends"][1:4]:
            t["plain_headline"] = long_hl[int(t["rank"]) - 2]
            t["plain_summary"] = long_why[int(t["rank"]) - 2]

        with tempfile.TemporaryDirectory() as td:
            html_path = Path(td) / "card.html"
            png_path = Path(td) / "card.png"
            html_path.write_text(render_linkedin.render_linkedin_html(ed), encoding="utf-8")
            render_linkedin.export_linkedin_png(html_path, png_path)
            audit = verify.run_linkedin_browser_audit(html_path, png_path)
            self.assertEqual(audit.get("l1Errors"), [])
            self.assertEqual(audit.get("l2Errors"), [])
            self.assertGreaterEqual(round(float(audit.get("minFont") or 0)), 26)

    def test_generate_daily_curate_live_edition_passes_gates(self) -> None:
        clusters = [
            {
                "cluster_id": f"c_{i}",
                "canonical_title": title,
                "raw_heat": 90 - i * 4,
                "raw_velocity": 86 - i * 5,
                "families": [fam],
                "family_count": 1,
                "signal_count": 1,
                "suggested_category": cat,
                "signals": [
                    {
                        "signal_id": f"s_{i}",
                        "source": src,
                        "family": fam,
                        "title": title,
                        "url": url,
                        "ts": "2026-12-02T07:00:00Z",
                        "metric_label": mlabel,
                        "metrics": metrics,
                        "snippet": desc,
                    }
                ],
            }
            for i, (title, cat, src, fam, url, mlabel, metrics, desc) in enumerate(
                [
                    ("DeepMind releases open protein model", "research", "rss_deepmind", "lab", "https://deepmind.google/blog/protein", "Lab release", {}, "Open weights model for protein folding on workstation GPUs."),
                    ("Qwen4-Nano hits 1M context locally", "opensource", "hf_models", "code", "https://huggingface.co/Qwen/Qwen4-Nano", "920 HF likes", {"likes": 920}, "Compact open-weights reasoning model for local laptops."),
                    ("Coding agent sandbox cuts test latency", "agents", "hn_top", "community", "https://example.com/agent-sandbox", "420 HN · 180 cmt", {"points": 420, "comments": 180}, "Isolated microVM sandbox accelerates autonomous agent test runs."),
                    ("OpenAI unveils $2.4B compute cluster", "industry", "rss_openai", "lab", "https://openai.com/index/compute-cluster", "Lab release", {}, "New regional training facility expands enterprise capacity."),
                    ("Sparse KV attention cuts inference RAM", "models", "hf_papers", "research", "https://huggingface.co/papers/2612.00123", "95 HF upvotes", {"upvotes": 95}, "Adaptive sparse KV-cache reduces long-context memory by half."),
                    ("fast-eval/agent-bench: Open agent eval suite", "opensource", "gh_repos", "code", "https://github.com/fast-eval/agent-bench", "1.4k stars · 280/d", {"stars": 1400, "full_name": "fast-eval/agent-bench"}, "Open benchmark suite evaluating multi-step coding agents."),
                ],
                start=1,
            )
        ]
        # Keep the $2.4B figure available for Radar and add fresh Radar candidates.
        clusters[3]["raw_heat"] = 30
        for k in range(15):
            cat = ("models", "research", "industry", "agents", "opensource")[k % 5]
            title = f"Fresh AI development {k} ships open tooling"
            clusters.append(
                {
                    "cluster_id": f"c_high_{k}",
                    "canonical_title": title,
                    "raw_heat": 80 - k,
                    "raw_velocity": 70 - k,
                    "families": ["press"],
                    "family_count": 1,
                    "signal_count": 1,
                    "suggested_category": cat,
                    "signals": [
                        {
                            "signal_id": f"s_high_{k}",
                            "source": "rss_verge_ai",
                            "family": "press",
                            "title": title,
                            "url": f"https://example.com/fresh-{k}",
                            "ts": "2026-12-02T07:00:00Z",
                            "metric_label": "Press report",
                            "metrics": {},
                            "snippet": "Fresh open-source AI tooling shipped by a research team today.",
                        }
                    ],
                }
            )
        radar_candidates = [
            ("c_radar_repo", "fresh-radar/repo-agent: Open agent toolkit", "opensource", "gh_repos", "code", "https://github.com/fresh-radar/repo-agent", {"stars": 900, "full_name": "fresh-radar/repo-agent"}, "Fresh open agent toolkit for local coding workflows."),
            ("c_radar_paper", "FreshBench: Long-horizon robotics eval", "research", "hf_papers", "research", "https://huggingface.co/papers/2612.09999", {"upvotes": 61}, "New benchmark evaluates long-horizon robotics agents."),
            ("c_radar_model", "HF Model: fresh-lab/Fresh-7B-Instruct", "models", "hf_models", "code", "https://huggingface.co/fresh-lab/Fresh-7B-Instruct", {"likes": 700}, "Compact open-weights instruction model from fresh-lab."),
        ]
        for cid, title, cat, src, fam, url, metrics, desc in radar_candidates:
            clusters.append(
                {
                    "cluster_id": cid,
                    "canonical_title": title,
                    "raw_heat": 30,
                    "raw_velocity": 40,
                    "families": [fam],
                    "family_count": 1,
                    "signal_count": 1,
                    "suggested_category": cat,
                    "signals": [
                        {
                            "signal_id": f"s_{cid}",
                            "source": src,
                            "family": fam,
                            "title": title,
                            "url": url,
                            "ts": "2026-12-02T07:00:00Z",
                            "metric_label": "Radar candidate",
                            "metrics": metrics,
                            "snippet": desc,
                        }
                    ],
                }
            )
        raw_doc = {"generated_at": "2026-12-02T07:30:00Z", "window_hours": 48, "clusters": clusters}
        fetch_log = {"summary": {"ok": 20, "degraded": 1, "unavailable": 2, "unavailable_names": ["reddit_ml", "reddit_localllama"], "total_raw_signals": 180, "total_clusters": len(clusters)}}

        with tempfile.TemporaryDirectory() as td:
            old_env = os.environ.get("AI_TRENDS_REPO_ROOT")
            os.environ["AI_TRENDS_REPO_ROOT"] = td
            try:
                rdir = common.run_dir_for_date("2026-12-02")
                rdir.mkdir(parents=True, exist_ok=True)
                common.write_json(rdir / "fetch-log.json", fetch_log)
                common.write_json(rdir / "raw_signals.json", raw_doc)

                ed = generate_daily.curate_live_edition(raw_doc, fetch_log, edition_date="2026-12-02")
                render.render_edition_day(ed, force=True, skip_png=True)
                render_linkedin.render_linkedin_day(ed, run_dir=rdir, force=True, skip_png=True)
                ok_d, rep_d = verify.verify_run(common.edition_dir("2026-12-02"), skip_browser=True, run_dir=rdir)
                ok_l, rep_l = verify.verify_linkedin_run(common.edition_dir("2026-12-02"), skip_browser=True, run_dir=rdir)
                self.assertTrue(ok_d, rep_d)
                self.assertTrue(ok_l, rep_l)
                self.assertEqual(ed["radar"][3]["big_figure"], "$2.4B")

                # No story may appear in both trends/ambient and Radar (or twice in Radar).
                main_urls = {s["url"] for t in ed["trends"] for s in t.get("sources", [])}
                main_urls |= {a["url"] for a in ed.get("ambient_signals", [])}
                main_cids = {
                    cid
                    for t in ed["trends"]
                    for cid in (t.get("provenance") or {}).get("cluster_ids", [])
                }
                main_cids |= {a["cluster_id"] for a in ed.get("ambient_signals", [])}
                radar_urls = {r["url"] for r in ed["radar"]}
                radar_cids = {
                    cid
                    for r in ed["radar"]
                    for cid in (r.get("provenance") or {}).get("cluster_ids", [])
                }
                self.assertEqual(len(radar_urls), 4)
                self.assertFalse(main_urls & radar_urls, main_urls & radar_urls)
                self.assertFalse(main_cids & radar_cids, main_cids & radar_cids)
            finally:
                if old_env is None:
                    os.environ.pop("AI_TRENDS_REPO_ROOT", None)
                else:
                    os.environ["AI_TRENDS_REPO_ROOT"] = old_env

    def test_generate_daily_avoids_repeating_recent_stories(self) -> None:
        """A story featured in a recent edition must not be featured again."""
        clusters = []
        for i in range(30):
            cat = ("models", "research", "industry", "agents", "opensource")[i % 5]
            title = f"Fresh AI milestone {i} reaches developers"
            clusters.append(
                {
                    "cluster_id": f"c_fresh_{i}",
                    "canonical_title": title,
                    "raw_heat": 80 - i * 2,
                    "raw_velocity": 70,
                    "families": ["press"],
                    "family_count": 1,
                    "signal_count": 1,
                    "suggested_category": cat,
                    "signals": [
                        {
                            "signal_id": f"s_fresh_{i}",
                            "source": "rss_verge_ai",
                            "family": "press",
                            "title": title,
                            "url": f"https://example.com/fresh-news-{i}",
                            "ts": "2026-12-02T07:00:00Z",
                            "metric_label": "Press report",
                            "metrics": {},
                            "snippet": "New AI milestone reached by an open research team.",
                        }
                    ],
                }
            )
        old_url = "https://huggingface.co/spaces/OpenEvals/local-llm-leaderboard"
        old_title = "HF Space: OpenEvals/local-llm-leaderboard"
        clusters.insert(
            0,
            {
                "cluster_id": "c_old_openevals",
                "canonical_title": old_title,
                "raw_heat": 95,
                "raw_velocity": 90,
                "families": ["code"],
                "family_count": 1,
                "signal_count": 1,
                "suggested_category": "opensource",
                "signals": [
                    {
                        "signal_id": "s_old_openevals",
                        "source": "hf_trending",
                        "family": "code",
                        "title": old_title,
                        "url": old_url,
                        "ts": "2026-12-02T07:00:00Z",
                        "metric_label": "1.2k HF likes",
                        "metrics": {"likes": 1200},
                        "snippet": "Trending HuggingFace space.",
                    }
                ],
            },
        )
        raw_doc = {"generated_at": "2026-12-02T07:30:00Z", "window_hours": 48, "clusters": clusters}
        fetch_log = {"summary": {"ok": 20, "degraded": 0, "unavailable": 0, "total_raw_signals": 21, "total_clusters": len(clusters)}}
        prior = {
            "edition_date": "2026-12-01",
            "edition_number": 1,
            "trends": [
                {
                    "id": "openevals-local-llm-leaderboard-trends",
                    "rank": 1,
                    "category": "opensource",
                    "heat": 90,
                    "velocity": 85,
                    "headline": "OpenEvals local LLM leaderboard trends",
                    "why_it_matters": "Trending Hugging Face leaderboard space.",
                    "provenance": {"origin": "feeds", "cluster_ids": ["c_old_openevals"]},
                    "sources": [{"url": old_url}],
                }
            ],
            "radar": [],
        }
        with tempfile.TemporaryDirectory() as td:
            old_env = os.environ.get("AI_TRENDS_REPO_ROOT")
            os.environ["AI_TRENDS_REPO_ROOT"] = td
            try:
                prior_path = Path(td) / "editions/2026/12/01/edition.json"
                prior_path.parent.mkdir(parents=True, exist_ok=True)
                prior_path.write_text(json.dumps(prior), encoding="utf-8")

                ed = generate_daily.curate_live_edition(raw_doc, fetch_log, edition_date="2026-12-02")
                featured_urls = {s["url"] for t in ed["trends"] for s in t.get("sources", [])}
                featured_urls |= {a["url"] for a in ed.get("ambient_signals", [])}
                featured_urls |= {r["url"] for r in ed["radar"]}
                featured_cids = {
                    cid
                    for t in ed["trends"]
                    for cid in (t.get("provenance") or {}).get("cluster_ids", [])
                }
                featured_cids |= {a["cluster_id"] for a in ed.get("ambient_signals", [])}
                featured_cids |= {
                    cid
                    for r in ed["radar"]
                    for cid in (r.get("provenance") or {}).get("cluster_ids", [])
                }
                self.assertNotIn(old_url, featured_urls)
                self.assertNotIn("c_old_openevals", featured_cids)
                self.assertNotIn("OpenEvals", ed["masthead"]["tagline"])
            finally:
                if old_env is None:
                    os.environ.pop("AI_TRENDS_REPO_ROOT", None)
                else:
                    os.environ["AI_TRENDS_REPO_ROOT"] = old_env

    def test_build_and_audit_pages_isolated_repo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            old_env = os.environ.get("AI_TRENDS_REPO_ROOT")
            os.environ["AI_TRENDS_REPO_ROOT"] = td
            try:
                for idx, day in enumerate(("2026-11-30", "2026-12-01"), start=1):
                    ed = make_fixture_edition(day=day, ed_num=idx)
                    rdir = common.run_dir_for_date(day)
                    rdir.mkdir(parents=True, exist_ok=True)
                    render.render_edition_day(ed, force=True, skip_png=True)
                    render_linkedin.render_linkedin_day(ed, run_dir=rdir, force=True, skip_png=True)
                    ddir = common.edition_dir(day)
                    (ddir / "edition.png").write_bytes(_dummy_png_bytes(3840, 2160))
                    (ddir / "linkedin.png").write_bytes(_dummy_png_bytes(2160, 2700))
                    (ddir / "thumbs").mkdir(parents=True, exist_ok=True)
                    (ddir / "thumbs" / "edition.jpg").write_bytes(b"\xff\xd8\xff\xd9")
                    (ddir / "thumbs" / "linkedin.jpg").write_bytes(b"\xff\xd8\xff\xd9")

                stats = build_pages.build_site(clean=True)
                self.assertEqual(stats["days"], 2)
                self.assertEqual(stats["months"], 2)
                self.assertEqual(stats["years"], 1)

                ok, errors, audit_stats = audit_pages.audit_site()
                self.assertTrue(ok, errors)
                self.assertEqual(audit_stats["editions"], 2)

                site = common.site_root()
                dec01_html = (site / "editions/2026/12/01/index.html").read_text(encoding="utf-8")
                self.assertIn("2026-11-30", dec01_html)
                self.assertIn('rel="canonical"', dec01_html)

                inter_html = (site / "editions/2026/12/01/edition.html").read_text(encoding="utf-8")
                self.assertIn('<a href="index.html">', inter_html)
                self.assertIn('<a href="../../../../index.html">Home</a>', inter_html)
                self.assertIn('<a href="../../../../archive/index.html">Archive</a>', inter_html)
                self.assertIn('class="skip-link" href="#poster"', inter_html)
                self.assertIn("poster-fit-frame", inter_html)
                self.assertIn("#drawer-close", inter_html)
                self.assertIn("MutationObserver", inter_html)
                self.assertIn('.pillar-chip[role="button"]', inter_html)
                self.assertNotIn("README.md", inter_html)

                site_css = (site / "assets/site.css").read_text(encoding="utf-8")
                self.assertIn("min-width: 44px;", site_css)

                # Confirm 404.html renders full nav + footer chrome and escaped subpath config
                notfound_html = (site / "404.html").read_text(encoding="utf-8")
                self.assertIn('<nav class="site-nav"', notfound_html)
                self.assertIn('data-404-target="archive/index.html"', notfound_html)
                self.assertIn('data-404-target="feed.xml"', notfound_html)

                idx_doc = json.loads((site / "archive/search-index.json").read_text(encoding="utf-8"))
                self.assertEqual(idx_doc["count"], 2)
                self.assertIn("<rss version=\"2.0\"", (site / "feed.xml").read_text(encoding="utf-8"))
                self.assertIn("<urlset", (site / "sitemap.xml").read_text(encoding="utf-8"))

                for hp in site.rglob("*.html"):
                    raw = hp.read_text(encoding="utf-8")
                    self.assertIsNone(
                        re.search(r'(?:href|src)\s*=\s*"/', raw),
                        f"Found root-relative internal link in {hp}",
                    )
            finally:
                if old_env is None:
                    os.environ.pop("AI_TRENDS_REPO_ROOT", None)
                else:
                    os.environ["AI_TRENDS_REPO_ROOT"] = old_env

    def test_prepare_linkedin_uses_pages_url(self) -> None:
        prepare_linkedin = _load_prepare_linkedin()
        with tempfile.TemporaryDirectory() as td:
            old_env = os.environ.get("AI_TRENDS_REPO_ROOT")
            os.environ["AI_TRENDS_REPO_ROOT"] = td
            try:
                root = Path(td)
                cfg = json.loads((REPO_ROOT / "config.json").read_text(encoding="utf-8"))
                (root / "config.json").write_text(json.dumps(cfg), encoding="utf-8")

                day = "2026-12-01"
                ed = make_fixture_edition(day=day, ed_num=1)
                rdir = common.run_dir_for_date(day)
                rdir.mkdir(parents=True, exist_ok=True)
                render.render_edition_day(ed, force=True, skip_png=True)
                render_linkedin.render_linkedin_day(ed, run_dir=rdir, force=True, skip_png=True)
                ddir = common.edition_dir(day)
                (ddir / "edition.png").write_bytes(_dummy_png_bytes(3840, 2160))
                (ddir / "linkedin.png").write_bytes(_dummy_png_bytes(2160, 2700))
                (ddir / "thumbs").mkdir(parents=True, exist_ok=True)
                (ddir / "thumbs" / "edition.jpg").write_bytes(b"\xff\xd8\xff\xd9")
                (ddir / "thumbs" / "linkedin.jpg").write_bytes(b"\xff\xd8\xff\xd9")
                build_readmes.build_all_readmes()

                payload = prepare_linkedin.build_payload(root, day)
                expected_pages = "https://jmcarbo.github.io/ai-trends-daily/editions/2026/12/01/"
                self.assertEqual(payload["pages_url"], expected_pages)
                self.assertEqual(payload["url"], expected_pages)
                self.assertEqual(payload["post_body"], f"Full briefing & broadsheet (1 DEC 2026): {expected_pages}")
                self.assertNotIn("github.com/", payload["post_body"])
                self.assertTrue(payload["github_url"].endswith("/blob/main/editions/2026/12/01/README.md"))

                cap_txt = (ddir / "linkedin-caption.txt").read_text(encoding="utf-8")
                self.assertIn(expected_pages, cap_txt)

                root_md = (root / "README.md").read_text(encoding="utf-8")
                day_md = (ddir / "README.md").read_text(encoding="utf-8")
                self.assertIn(common.pages_base_url(), root_md)
                self.assertIn(expected_pages, day_md)

                # Verify CLI output formats (--format url, --format post, --check)
                buf = io.StringIO()
                with redirect_stdout(buf):
                    self.assertEqual(prepare_linkedin.main(["--date", day, "--format", "url"]), 0)
                self.assertEqual(buf.getvalue().strip(), expected_pages)

                buf = io.StringIO()
                with redirect_stdout(buf):
                    self.assertEqual(prepare_linkedin.main(["--date", day, "--format", "post"]), 0)
                self.assertEqual(buf.getvalue().strip(), f"Full briefing & broadsheet (1 DEC 2026): {expected_pages}")

                buf = io.StringIO()
                with redirect_stdout(buf):
                    self.assertEqual(prepare_linkedin.main(["--date", day, "--check"]), 0)
                self.assertIn(f"url={expected_pages}", buf.getvalue())
            finally:
                if old_env is None:
                    os.environ.pop("AI_TRENDS_REPO_ROOT", None)
                else:
                    os.environ["AI_TRENDS_REPO_ROOT"] = old_env

    def test_build_pages_security_escaping_and_detail_cleanup(self) -> None:
        # JSON inline escaping protects against </script> and <!-- injection
        escaped = build_pages._safe_inline_json({"t": "x </script><!--boom--> & y"})
        self.assertNotIn("</script>", escaped)
        self.assertNotIn("<!--", escaped)
        self.assertEqual(json.loads(escaped)["t"], "x </script><!--boom--> & y")

        # _clean_detail_snippet trims ellipsis-clipped text cleanly
        clipped = "Beers is an end-to-end unified multimodal model sharing computation across tasks, using a progressive training recipe to achieve strong ge…"
        cleaned = build_pages._clean_detail_snippet(clipped, "Fallback.")
        self.assertFalse(cleaned.endswith("…"))
        self.assertEqual(cleaned, "Beers is an end-to-end unified multimodal model sharing computation across tasks.")

        # Non-HTTPS links are rejected in signal and radar cards
        bad_trend = dict(make_fixture_edition()["trends"][0])
        bad_trend["sources"] = [
            {"label": "Insecure", "publisher": "X", "family": "community", "url": "http://evil.example/a"},
            {"label": "XSS", "publisher": "Y", "family": "code", "url": "javascript:alert(1)"},
        ]
        card_html = build_pages._render_signal_card(bad_trend)
        self.assertNotIn("http://evil.example", card_html)
        self.assertNotIn("javascript:alert", card_html)

        bad_radar = {"slot": "repo", "kicker": "TOP REPO", "title": "bad/repo", "note": "Note.", "metric": "10", "category": "opensource", "url": "javascript:alert(1)", "detail": "Detail."}
        radar_html = build_pages._render_radar_card(bad_radar)
        self.assertNotIn("javascript:alert", radar_html)

    def test_audit_pages_negative_cases_and_edition_json_readme_tolerance(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            old_env = os.environ.get("AI_TRENDS_REPO_ROOT")
            os.environ["AI_TRENDS_REPO_ROOT"] = td
            try:
                day = "2026-12-01"
                ed = make_fixture_edition(day=day, ed_num=1)
                ed["trends"][0]["headline"] = "README.md parser benchmark ships"
                rdir = common.run_dir_for_date(day)
                rdir.mkdir(parents=True, exist_ok=True)
                render.render_edition_day(ed, force=True, skip_png=True)
                render_linkedin.render_linkedin_day(ed, run_dir=rdir, force=True, skip_png=True)
                ddir = common.edition_dir(day)
                (ddir / "edition.png").write_bytes(_dummy_png_bytes(3840, 2160))
                (ddir / "linkedin.png").write_bytes(_dummy_png_bytes(2160, 2700))
                (ddir / "thumbs").mkdir(parents=True, exist_ok=True)
                (ddir / "thumbs" / "edition.jpg").write_bytes(b"\xff\xd8\xff\xd9")
                (ddir / "thumbs" / "linkedin.jpg").write_bytes(b"\xff\xd8\xff\xd9")

                build_pages.build_site(clean=True)
                # edition.html embeds "README.md" inside <script id="edition-data">; parsed anchor check must pass
                ok, errors, _ = audit_pages.audit_site()
                self.assertTrue(ok, errors)

                # Mutate index.html to introduce a broken link and remove og:title -> audit_site must fail
                site = common.site_root()
                idx_path = site / "index.html"
                broken = idx_path.read_text(encoding="utf-8").replace('property="og:title"', 'property="og:x"')
                broken = broken.replace('href="archive/index.html"', 'href="archive/missing-page.html"', 1)
                idx_path.write_text(broken, encoding="utf-8")
                ok2, errs2, _ = audit_pages.audit_site()
                self.assertFalse(ok2)
                joined = "\n".join(errs2)
                self.assertIn("missing-page.html", joined)
                self.assertIn("og:title", joined)
            finally:
                if old_env is None:
                    os.environ.pop("AI_TRENDS_REPO_ROOT", None)
                else:
                    os.environ["AI_TRENDS_REPO_ROOT"] = old_env

    def test_prepare_linkedin_check_live_behaviors(self) -> None:
        prepare_linkedin = _load_prepare_linkedin()

        # Non-HTTPS URL is rejected before urlopen
        ok_bad, _, msg_bad = prepare_linkedin.check_url_live("http://example.com/editions/2026/12/03/")
        self.assertFalse(ok_bad)
        self.assertIn("non-HTTPS", msg_bad)

        class _MockResp:
            def __init__(self, status: int) -> None:
                self.status = status
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        # 200 on HEAD
        with mock.patch("urllib.request.urlopen", return_value=_MockResp(200)) as m_open:
            self.assertEqual(prepare_linkedin.check_url_live("https://jmcarbo.github.io/ai-trends-daily/")[0:2], (True, 200))
            self.assertEqual(m_open.call_args[0][0].get_method(), "HEAD")

        # 405 and 501 on HEAD fall back to GET -> 200
        for err_code in (405, 501):
            calls: list[str] = []

            def _side_effect(req, timeout=10.0):
                calls.append(req.get_method())
                if req.get_method() == "HEAD":
                    raise urllib.error.HTTPError(req.full_url, err_code, "Method Not Allowed", {}, io.BytesIO(b""))
                return _MockResp(200)

            with mock.patch("urllib.request.urlopen", side_effect=_side_effect):
                ok, code, _ = prepare_linkedin.check_url_live("https://jmcarbo.github.io/ai-trends-daily/")
                self.assertTrue(ok)
                self.assertEqual(code, 200)
                self.assertEqual(calls, ["HEAD", "GET"])

        # 404 returns False with status 404
        def _fail_404(req, timeout=10.0):
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, io.BytesIO(b""))

        with mock.patch("urllib.request.urlopen", side_effect=_fail_404):
            ok404, code404, _ = prepare_linkedin.check_url_live("https://jmcarbo.github.io/ai-trends-daily/")
            self.assertFalse(ok404)
            self.assertEqual(code404, 404)

    def test_root_readme_documents_linkedin_publishing(self) -> None:
        text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("## Publishing to LinkedIn (Official API)", text)
        self.assertIn("docs/LINKEDIN.md", text)
        self.assertIn("linkedin_publish.mjs", text)
        self.assertIn("linkedin_oauth.mjs", text)
        self.assertIn("linkedin_renew.mjs", text)
        self.assertIn("scan_secrets.py", text)

    def test_no_secrets_in_tracked_files(self) -> None:
        import scan_secrets

        self.assertEqual(scan_secrets.scan_tree(), [])

    def test_secret_scanner_catches_binary_known_and_unreachable(self) -> None:
        import scan_secrets

        def git(*args: str, cwd: Path) -> None:
            subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git("init", "-q", cwd=root)
            git("config", "user.email", "scanner@example.test", cwd=root)
            git("config", "user.name", "scanner", cwd=root)
            git("config", "core.excludesFile", os.devnull, cwd=root)

            (root / "canary.bin").write_bytes(b"\x00AQV" + b"A" * 70)
            (root / ".env").write_text("CLIENT_" + "SECRET=Zx9QwErTyUiOpAsDfGhJkLzXcVbNm\n")
            git("add", "-A", cwd=root)
            findings = scan_secrets.scan_tree(root)
            self.assertTrue(any("canary.bin" in item for item in findings), findings)
            self.assertTrue(any(".env" in item for item in findings), findings)

            (root / "known.txt").write_text("EXACT-CANARY-VALUE-0123456789\n")
            (root / ".secrets").mkdir()
            (root / ".secrets" / "linkedin-token.json").write_text(
                json.dumps({"accessToken": "EXACT-CANARY-VALUE-0123456789", "clientSecret": "x" * 30})
            )
            git("add", "known.txt", cwd=root)
            findings = scan_secrets.scan_tree(root)
            self.assertTrue(
                any("known-secret" in item and "known.txt" in item for item in findings), findings
            )

            git("commit", "-q", "-m", "canary", cwd=root)
            git("update-ref", "-d", "HEAD", cwd=root)
            git("reflog", "expire", "--expire=now", "--all", cwd=root)
            findings = scan_secrets.scan_history(root)
            self.assertTrue(any("canary.bin" in item for item in findings), findings)

            (root / "staged.txt").write_text("AQV" + "B" * 70 + "\n")
            git("add", "staged.txt", cwd=root)
            git("rm", "--cached", "-q", "staged.txt", cwd=root)
            findings = scan_secrets.scan_history(root)
            self.assertTrue(any("dangling blob" in item for item in findings), findings)

    def test_ontology_determinism_bucketing_emergent_and_urls(self) -> None:
        import datetime as dt

        # 1. GitHub monorepo /blob/ URLs do not collide on repo root
        u1, _, _, _ = ontology.canonicalize_url("https://github.com/openai/math/blob/main/paper_a.pdf")
        u2, _, _, _ = ontology.canonicalize_url("https://github.com/openai/math/blob/main/paper_b.pdf")
        self.assertNotEqual(u1, u2)
        self.assertIn("paper_a.pdf", u1)
        self.assertIn("paper_b.pdf", u2)

        # 2. Single-edition corpus works cleanly and deterministically
        d0 = dt.date(2026, 11, 15)
        rec1 = [{"date": d0.isoformat(), "date_obj": d0, "year": 2026, "month": 11, "day": 15, "doc": make_fixture_edition(d0.isoformat(), 1)}]
        ont_a, idx_a = ontology.build_ontology(rec1)
        ont_b, idx_b = ontology.build_ontology(rec1)
        self.assertEqual(json.dumps(ont_a, sort_keys=True), json.dumps(ont_b, sort_keys=True))
        self.assertEqual(json.dumps(idx_a, sort_keys=True), json.dumps(idx_b, sort_keys=True))
        self.assertEqual(ont_a["timeline"]["bucket_mode"], "day")
        self.assertGreater(len(idx_a["items"]), 0)

        # 3. 65-edition corpus switches to weekly bucketing and promotes synthetic emergent concepts
        many_recs = []
        base = dt.date(2026, 10, 1)
        for i in range(65):
            di = base + dt.timedelta(days=i)
            ed = make_fixture_edition(di.isoformat(), i + 1)
            if i % 9 == 0:
                verbs = ("ships", "benchmarks", "demoed", "deploys", "publishes", "expands", "completes", "unveils")
                cities = ("Tokyo", "Zurich", "Munich", "Austin", "Seoul", "Boston", "Ottawa", "Osaka")
                notes = (
                    "Lowers rack thermal envelope dramatically.",
                    "Doubles inter-node bandwidth in lab trials.",
                    "Replaces copper backplanes with glass waveguides.",
                    "Slashes tail latency across multi-rack jobs.",
                    "Improves chip yield on silicon photonics wafers.",
                    "Simplifies liquid-cooled blade routing.",
                    "Eliminates transceiver bottlenecks at scale.",
                    "Enables zero-hop collective reductions.",
                )
                k = i // 9
                ed["trends"][0]["id"] = f"photonic-matrix-{i}"
                ed["trends"][0]["kicker"] = "OPTICAL COMPUTE"
                ed["trends"][0]["headline"] = f"Photonic Matrix {verbs[k % len(verbs)]} prototype in {cities[k % len(cities)]}"
                ed["trends"][0]["why_it_matters"] = f"Photonic Matrix: {notes[k % len(notes)]}"
                ed["trends"][0]["detail"] = f"Photonic Matrix brief {k}."
                ed["trends"][0]["provenance"] = {"origin": "feeds", "cluster_ids": [f"c_pm_{i}"]}
                ed["trends"][0]["sources"][0]["url"] = f"https://example.com/photonic-matrix-{i}"
            many_recs.append({"date": di.isoformat(), "date_obj": di, "year": di.year, "month": di.month, "day": di.day, "doc": ed})
        ont_65, idx_65 = ontology.build_ontology(many_recs)
        self.assertEqual(ont_65["timeline"]["bucket_mode"], "week")
        self.assertLess(len(ont_65["timeline"]["buckets"]), 65)
        emergent_labels = [c["label"] for c in ont_65["concepts"] if c.get("origin") == "emergent"]
        self.assertTrue(any("Photonic Matrix" in lbl for lbl in emergent_labels), emergent_labels)

        # 4. Cluster titles are unique and all items-index references are in range
        cl_titles = [cl["title"] for cl in ont_65["clusters"]]
        self.assertEqual(len(cl_titles), len(set(cl_titles)))
        for row in idx_65["items"]:
            for ci in row["c"]:
                self.assertTrue(0 <= ci < len(idx_65["concept_keys"]))
            for ei in row["e"]:
                self.assertTrue(0 <= ei < len(idx_65["entity_keys"]))
            if row["cl"] is not None:
                self.assertTrue(0 <= row["cl"] < len(idx_65["cluster_keys"]))

    def test_safe_inline_json_and_audit_rejects_javascript_and_bad_json(self) -> None:
        raw = "line\u2028sep\u2029end</script>"
        escaped = build_pages._safe_inline_json({"s": raw})
        self.assertNotIn("\u2028", escaped)
        self.assertNotIn("\u2029", escaped)
        self.assertNotIn("</script>", escaped)
        self.assertEqual(json.loads(escaped)["s"], raw)

        with tempfile.TemporaryDirectory() as td:
            old_env = os.environ.get("AI_TRENDS_REPO_ROOT")
            os.environ["AI_TRENDS_REPO_ROOT"] = td
            try:
                day = "2026-12-01"
                ed = make_fixture_edition(day=day, ed_num=1)
                rdir = common.run_dir_for_date(day)
                rdir.mkdir(parents=True, exist_ok=True)
                render.render_edition_day(ed, force=True, skip_png=True)
                render_linkedin.render_linkedin_day(ed, run_dir=rdir, force=True, skip_png=True)
                ddir = common.edition_dir(day)
                (ddir / "edition.png").write_bytes(_dummy_png_bytes(3840, 2160))
                (ddir / "linkedin.png").write_bytes(_dummy_png_bytes(2160, 2700))
                (ddir / "thumbs").mkdir(parents=True, exist_ok=True)
                (ddir / "thumbs" / "edition.jpg").write_bytes(b"\xff\xd8\xff\xd9")
                (ddir / "thumbs" / "linkedin.jpg").write_bytes(b"\xff\xd8\xff\xd9")

                build_pages.build_site(clean=True)
                site = common.site_root()
                idx_path = site / "index.html"
                mut = idx_path.read_text(encoding="utf-8")
                mut = mut.replace('href="privacy.html"', 'href="javascript:alert(1)"', 1)
                mut = mut.replace('<script id="edition-ontology" type="application/json">', '<script id="edition-ontology" type="application/json">{BROKEN', 1)
                idx_path.write_text(mut, encoding="utf-8")
                ok, errs, _ = audit_pages.audit_site()
                self.assertFalse(ok)
                joined = "\n".join(errs)
                self.assertIn("unsafe URI scheme", joined)
                self.assertIn("invalid inline JSON script #edition-ontology", joined)
            finally:
                if old_env is None:
                    os.environ.pop("AI_TRENDS_REPO_ROOT", None)
                else:
                    os.environ["AI_TRENDS_REPO_ROOT"] = old_env


if __name__ == "__main__":
    unittest.main(verbosity=2)
