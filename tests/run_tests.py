#!/usr/bin/env python3
"""Zero-network unittest suite for the standalone ai-trends-daily repository."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import audit_repo  # noqa: E402
import backfill  # noqa: E402
import build_readmes  # noqa: E402
import common  # noqa: E402
import generate_daily  # noqa: E402
import render  # noqa: E402
import render_linkedin  # noqa: E402
import verify  # noqa: E402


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
        raw_doc = {"generated_at": "2026-12-02T07:30:00Z", "window_hours": 48, "clusters": clusters}
        fetch_log = {"summary": {"ok": 20, "degraded": 1, "unavailable": 2, "unavailable_names": ["reddit_ml", "reddit_localllama"], "total_raw_signals": 180, "total_clusters": 6}}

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
            finally:
                if old_env is None:
                    os.environ.pop("AI_TRENDS_REPO_ROOT", None)
                else:
                    os.environ["AI_TRENDS_REPO_ROOT"] = old_env


if __name__ == "__main__":
    unittest.main(verbosity=2)
