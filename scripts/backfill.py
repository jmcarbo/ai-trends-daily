#!/usr/bin/env python3
"""Honest historical backfill, batch Playwright renderer, and 14-gate QA verifier.

Fetches real historical AI signals for any date range (e.g., 2026-11-01 .. 2026-12-01) from
three public date-queryable endpoints:
  1. Hacker News Algolia API (exact calendar-day story window, strict two-tier AI classifier)
  2. HuggingFace Daily Papers API (exact date, falling back cleanly to D-1..D-3 on empty weekends)
  3. GitHub Search API (AI repos created in rolling 7-day window ending D, authenticated via gh CLI if present)

Caches raw API responses under gitignored .runs/cache/ so re-renders are fast and deterministic.
Optionally imports an existing verified live edition directory for a specific date (e.g. --import-dir).
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from common import (  # noqa: E402
    PILLAR_LABELS,
    PILLAR_ORDER,
    RADAR_KICKERS,
    edition_dir,
    format_iso_utc,
    is_safe_https_url,
    load_history,
    next_edition_number,
    parse_iso,
    run_dir_for_date,
    runs_root,
    slugify,
    word_count,
    write_json,
)
import fetch as fetch_mod  # noqa: E402
import render as render_mod  # noqa: E402
import render_linkedin as render_li_mod  # noqa: E402
import verify as verify_mod  # noqa: E402

USER_AGENT = "ai-trends-daily/1.0 (+https://github.com/jmcarbo/ai-trends-daily)"

# Strict two-tier precision AI classifier for HN historical stories
HARD_BLOCK_RE = re.compile(
    r"\b(bitcoin|crypto|cryptocurrency|blockchain|ethereum|solana|web3|nft|dogecoin|"
    r"election|ballot|tariff|supreme court|iphone|ipad|macos\s+\d|css\s+grid|"
    r"starship|falcon\s*9|nasa|artemis|formula\s*1|nfl|nba|soccer|pokemon|"
    r"zeld|mario|nintendo|playstation|xbox|steam\s+deck)\b",
    re.IGNORECASE,
)

TIER_A_AI_RE = re.compile(
    r"\b(ai|artificial intelligence|llm|llms|gpt|gpt-\d\w*|chatgpt|claude|anthropic|openai|"
    r"deepmind|gemini|deepseek|qwen|llama|mistral|gemma|phi-\d|grok|xai|perplexity|cohere|"
    r"hugging\s?face|vllm|sglang|ollama|llama\.cpp|mlx|gguf|diffusion|transformer|multimodal|"
    r"vlm|agentic|ai agent|coding agent|claude code|codex|cursor|windsurf|mcp|"
    r"model context protocol|open weights|open-weights|fine-?tun\w*|rlhf|grpo|post-?training|"
    r"reasoning model|world model|foundation model|neural network|machine learning|"
    r"deep learning|pytorch|cuda|blackwell|rubin|tpu|sora|veo|flux|whisper|text-to-speech|"
    r"text-to-video|image generation|computer use|browser agent|ai safety|alignment|"
    r"rag|lora|mixture of experts|moe|context window|prompt cach\w*|speculative decoding|"
    r"quantiz\w*|fp8|fp4|nvfp4|synthetic data|reinforcement learning|computer vision|"
    r"humanoid|agi|asi|vibecod\w*|vibe cod\w*|slop|hallucinat\w*|autogpt|langchain|langgraph|"
    r"autogen|crewai|smolagents|dspy|comfyui|stable diffusion|midjourney|elevenlabs|"
    r"notebooklm|alphafold|alphaevolve|cellgemma|sonnet|opus|haiku|o3|o4-mini|qwen\d)\b",
    re.IGNORECASE,
)

TIER_B_AI_RE = re.compile(
    r"\b(model|models|weights|inference|training|token|tokens|benchmark|benchmarks|"
    r"eval|evals|gpu|gpus|nvidia|agent|agents|prompt|prompts|copilot|neural|"
    r"dataset|datasets|chatbot|chatbots|embedding|embeddings|vector|robot|robotics|"
    r"autonomous|voice|transcription|ocr|arxiv|papers|transformer)\b",
    re.IGNORECASE,
)

TRAILING_STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "for", "to", "with", "and", "or", "by", "at",
    "from", "as", "is", "are", "was", "were", "that", "this", "via", "into", "about",
    "over", "under", "its", "their", "our", "your", "new", "using", "based", "how",
}

PREFIX_STRIP_RE = re.compile(
    r"^(?:Show HN|Launch HN|Ask HN|Tell HN|HN|Video|PDF|Paper|Blog|Update|Release|Announcing)\s*[:–—-]\s*",
    re.IGNORECASE,
)
SUFFIX_TAG_RE = re.compile(r"\s*[\[(](?:pdf|video|audio|202\d|github|arxiv|blog)[\])]\s*$", re.IGNORECASE)
EMOJI_STRIP_RE = re.compile("[\U0001F300-\U0001F9FF\U0001FA00-\U0001FAFF\u2600-\u26FF\u2700-\u27BF]+")


def clean_text(text: str) -> str:
    s = html.unescape(text or "")
    s = EMOJI_STRIP_RE.sub("", s)
    s = re.sub(r"[\r\n\t]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def strip_hn_chrome(title: str) -> str:
    s = clean_text(title)
    s = PREFIX_STRIP_RE.sub("", s)
    s = SUFFIX_TAG_RE.sub("", s)
    s = s.strip(" -–—:|•·")
    return s


def smart_trim(text: str, max_chars: int, max_words: int | None = None) -> str:
    """Trim cleanly at clause or word boundaries without dangling prepositions or mid-word cuts."""
    s = clean_text(text)
    if not s:
        return ""
    # Prefer cutting at a colon/dash subtitle if whole string exceeds budget
    if len(s) > max_chars or (max_words and word_count(s) > max_words):
        for sep in (" – ", " — ", " - ", ": ", " | ", "; "):
            if sep in s:
                head = s.split(sep, 1)[0].strip()
                if len(head) >= max(14, int(max_chars * 0.42)) and len(head) <= max_chars:
                    if not max_words or word_count(head) <= max_words:
                        s = head
                        break
    words = s.split()
    if max_words and len(words) > max_words:
        words = words[:max_words]
    while words:
        cand = " ".join(words).rstrip(",;:–—-/(")
        if len(cand) <= max_chars and (not max_words or word_count(cand) <= max_words):
            break
        words.pop()
    while len(words) > 2 and words[-1].lower().strip(".,;:!?\"'()[]") in TRAILING_STOPWORDS:
        words.pop()
    out = " ".join(words).rstrip(",;:–—-/(").strip()
    if not out:
        out = s[:max_chars].strip()
    # Final hard character guard
    if len(out) > max_chars:
        out = out[:max_chars].rstrip(",;:–—-/ ").strip()
    if max_words and word_count(out) > max_words:
        toks = out.split()
        while toks and word_count(" ".join(toks)) > max_words:
            toks.pop()
        out = " ".join(toks).rstrip(",;:–—-/ ").strip()
    return out


def is_precision_ai(title: str, url: str = "") -> bool:
    """Strict title-first AI relevance check (avoids false positives from URL paths or generic CVEs)."""
    has_tier_a_title = bool(TIER_A_AI_RE.search(title))
    if HARD_BLOCK_RE.search(title) and not has_tier_a_title:
        return False
    if has_tier_a_title:
        return True
    # Only allow URL boost for explicit AI labs / HuggingFace / arXiv
    url_ai_host = bool(re.search(r"(huggingface\.co|openai\.com|anthropic\.com|deepmind\.google|arxiv\.org)", url, re.I))
    tier_b_hits = {m.group(0).lower() for m in TIER_B_AI_RE.finditer(title)}
    if url_ai_host and len(tier_b_hits) >= 1:
        return True
    return len(tier_b_hits) >= 2


def is_mostly_english(text: str) -> bool:
    if not text:
        return True
    # Reject CJK / Cyrillic / Arabic / mixed non-English scripts cleanly
    if re.search(r"[\u3000-\u9FFF\uAC00-\uD7AF\u0400-\u04FF\u0600-\u06FF]", text):
        return False
    non_ascii = sum(1 for ch in text if ord(ch) > 127)
    return (non_ascii / max(1, len(text))) <= 0.08


def _http_get_json(url: str, headers: dict[str, str] | None = None, timeout: int = 18) -> Any:
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 403, 500, 502, 503, 504) and attempt < 2:
                time.sleep(2.0 * (attempt + 1))
                continue
            raise
        except Exception:
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise


def _get_gh_token() -> str | None:
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if tok:
        return tok.strip()
    gh_bin = shutil.which("gh")
    if gh_bin:
        res = subprocess.run([gh_bin, "auth", "token"], capture_output=True, text=True, check=False)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    return None


def _cache_dir() -> Path:
    d = runs_root() / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def fetch_hn_day(day: str) -> list[dict[str, Any]]:
    cache_path = _cache_dir() / f"hn_{day}.json"
    if cache_path.is_file():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    d = dt.date.fromisoformat(day)
    t0 = int(dt.datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=dt.timezone.utc).timestamp())
    t1 = int(dt.datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=dt.timezone.utc).timestamp())
    url = (
        "https://hn.algolia.com/api/v1/search?tags=story"
        f"&numericFilters=created_at_i>{t0},created_at_i<={t1},points>20&hitsPerPage=100"
    )
    data = _http_get_json(url)
    hits = data.get("hits") or []
    write_json(cache_path, hits)
    return hits


def fetch_hf_papers_day(day: str) -> tuple[list[dict[str, Any]], str]:
    """Fetch HuggingFace Daily Papers for date D; on empty weekends/holidays fall back to D-1..D-3."""
    d = dt.date.fromisoformat(day)
    for back in range(4):
        qday = (d - dt.timedelta(days=back)).isoformat()
        cache_path = _cache_dir() / f"hf_papers_{qday}.json"
        if cache_path.is_file():
            items = json.loads(cache_path.read_text(encoding="utf-8"))
        else:
            url = f"https://huggingface.co/api/daily_papers?date={qday}&limit=40"
            try:
                items = _http_get_json(url)
                if not isinstance(items, list):
                    items = []
            except Exception:
                items = []
            write_json(cache_path, items)
        if items:
            return items, qday
    return [], day


def fetch_gh_repos_window(start_day: str, end_day: str) -> list[dict[str, Any]]:
    """Fetch AI GitHub repos created across [start_day-7 .. end_day] in 3-day chunks (cached)."""
    d_start = dt.date.fromisoformat(start_day) - dt.timedelta(days=7)
    d_end = dt.date.fromisoformat(end_day)
    cache_path = _cache_dir() / f"gh_repos_{d_start.isoformat()}_{d_end.isoformat()}.json"
    if cache_path.is_file():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    token = _get_gh_token()
    hdrs = {"Accept": "application/vnd.github+json"}
    if token:
        hdrs["Authorization"] = f"Bearer {token}"

    all_repos: dict[str, dict[str, Any]] = {}
    cur = d_start
    while cur <= d_end:
        chunk_end = min(d_end, cur + dt.timedelta(days=2))
        q = f"(llm OR agent OR ai OR inference OR diffusion) created:{cur.isoformat()}..{chunk_end.isoformat()} stars:>20"
        url = (
            "https://api.github.com/search/repositories?"
            + urllib.parse.urlencode({"q": q, "sort": "stars", "order": "desc", "per_page": "60"})
        )
        try:
            data = _http_get_json(url, headers=hdrs)
            for repo in data.get("items") or []:
                fn = repo.get("full_name")
                if fn and not fn.lower().split("/")[-1].startswith("awesome-"):
                    all_repos[fn] = repo
        except Exception as exc:
            print(f"WARN: GitHub chunk {cur}..{chunk_end} failed: {exc}", file=sys.stderr)
        cur = chunk_end + dt.timedelta(days=1)
        time.sleep(0.35 if token else 2.5)

    out = list(all_repos.values())
    if out:
        write_json(cache_path, out)
    return out


def _domain_publisher(url: str) -> str:
    try:
        host = urllib.parse.urlparse(url).netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        known = {
            "github.com": "GitHub",
            "huggingface.co": "HuggingFace",
            "arxiv.org": "arXiv",
            "openai.com": "OpenAI",
            "anthropic.com": "Anthropic",
            "deepmind.google": "DeepMind",
            "blog.google": "Google",
            "news.ycombinator.com": "Hacker News",
            "simonwillison.net": "Simon Willison",
            "techcrunch.com": "TechCrunch",
            "theverge.com": "The Verge",
            "reuters.com": "Reuters",
            "bloomberg.com": "Bloomberg",
            "nytimes.com": "NYTimes",
            "theinformation.com": "The Information",
            "wired.com": "WIRED",
            "arstechnica.com": "Ars Technica",
            "nvidia.com": "NVIDIA",
            "blogs.nvidia.com": "NVIDIA",
            "aws.amazon.com": "AWS",
            "aboutamazon.com": "Amazon",
            "microsoft.com": "Microsoft",
            "meta.com": "Meta AI",
            "ai.meta.com": "Meta AI",
            "x.ai": "xAI",
            "mistral.ai": "Mistral",
            "deepseek.com": "DeepSeek",
        }
        if host in known:
            return known[host]
        parts = host.split(".")
        return parts[-2].capitalize() if len(parts) >= 2 else host
    except Exception:
        return "Web"


def _fmt_k(n: int) -> str:
    if n >= 1000:
        return f"{n / 1000.0:.1f}k"
    return str(n)


def _sig_score(sig: dict[str, Any]) -> int:
    m = sig.get("metrics") or {}
    return int(m.get("points") or m.get("upvotes") or m.get("stars") or sig.get("score") or 0)


def _sig_comments(sig: dict[str, Any]) -> int:
    m = sig.get("metrics") or {}
    return int(m.get("comments") or m.get("forks") or sig.get("comments") or 0)


def _sig_repo_name(sig: dict[str, Any]) -> str:
    return str((sig.get("metrics") or {}).get("full_name") or sig.get("repo_name") or "")


def _sig_desc(sig: dict[str, Any]) -> str:
    return clean_text(str(sig.get("snippet") or sig.get("description") or ""))


def _extract_numeric_stat(
    clusters: list[dict[str, Any]],
    day: str,
    hf_count: int,
    used_global: set[str] | None = None,
) -> dict[str, Any]:
    """Extract a real verified numeric figure from the day's clusters (zero fabrication, zero cross-day repeat)."""
    avoid = used_global or set()
    d = dt.date.fromisoformat(day)
    day_lbl = f"{d.strftime('%b')} {d.day}"
    money_re = re.compile(r"\$\d+(?:\.\d+)?[BMKT]\b")

    # 1. Check HN/HF clusters only (avoid promotional GitHub README pitches) for genuine monetary figures
    for c in clusters[:15]:
        sig0 = c["signals"][0]
        if sig0["source"] == "gh_archive" or sig0["url"] in avoid:
            continue
        title = strip_hn_chrome(c["canonical_title"])
        url = sig0["url"]
        pub = _domain_publisher(url)
        m = money_re.search(title)
        if m and len(m.group(0)) <= 10:
            fig = m.group(0)
            note = smart_trim(title, 56, 9)
            return {
                "slot": "figure",
                "kicker": RADAR_KICKERS["figure"],
                "big_figure": fig,
                "note": note,
                "plain_note": smart_trim(title, 46, 7),
                "source_label": smart_trim(f"{pub} · {day_lbl}", 22),
                "category": c["suggested_category"],
                "url": url,
                "detail": clean_text(title),
                "provenance": {"origin": "feeds", "cluster_ids": [c["cluster_id"]]},
            }

    # 2. Pick the true HIGHEST-scored HN / GitHub / HF cluster of that day
    hn_clusters = [c for c in clusters if any(s["source"] == "hn_archive" for s in c["signals"])]
    gh_clusters = [c for c in clusters if any(s["source"] == "gh_archive" for s in c["signals"]) and c["signals"][0]["url"] not in avoid]
    hf_clusters = [c for c in clusters if any(s["source"] == "hf_papers" for s in c["signals"])]

    top_hn = max(hn_clusters, key=lambda c: _sig_score(c["signals"][0])) if hn_clusters else None
    top_gh = max(gh_clusters, key=lambda c: _sig_score(c["signals"][0])) if gh_clusters else None
    top_hf = max(hf_clusters, key=lambda c: _sig_score(c["signals"][0])) if hf_clusters else None

    best_hn_pts = _sig_score(top_hn["signals"][0]) if top_hn else 0
    best_gh_stars = _sig_score(top_gh["signals"][0]) if top_gh else 0
    best_hf_up = _sig_score(top_hf["signals"][0]) if top_hf else 0

    if best_hn_pts >= 300 and top_hn:
        sig = top_hn["signals"][0]
        title = strip_hn_chrome(top_hn["canonical_title"])
        fig = f"{best_hn_pts} pts" if best_hn_pts < 1000 else f"{best_hn_pts/1000:.1f}k pts"
        note = smart_trim(f"HN upvotes on {smart_trim(title, 36, 6)}", 56, 9)
        return {
            "slot": "figure",
            "kicker": RADAR_KICKERS["figure"],
            "big_figure": fig,
            "note": note,
            "plain_note": smart_trim(f"Top AI discussion: {smart_trim(title, 30, 5)}", 46, 7),
            "source_label": f"HN · {day_lbl}",
            "category": top_hn["suggested_category"],
            "url": sig["url"],
            "detail": f"Reached {best_hn_pts} points on Hacker News: {title}",
            "provenance": {"origin": "feeds", "cluster_ids": [top_hn["cluster_id"]]},
        }

    if best_gh_stars >= 400 and top_gh:
        sig = top_gh["signals"][0]
        repo_name = _sig_repo_name(sig) or sig["title"].split(":")[0]
        short_repo = repo_name.split("/")[-1]
        fig = f"{_fmt_k(best_gh_stars)}"
        note = smart_trim(f"GitHub stars for {short_repo} AI repo.", 56, 9)
        return {
            "slot": "figure",
            "kicker": RADAR_KICKERS["figure"],
            "big_figure": fig,
            "note": note,
            "plain_note": smart_trim(f"GitHub stars on {short_repo} AI project.", 46, 7),
            "source_label": f"GitHub · {day_lbl}",
            "category": "opensource",
            "url": sig["url"],
            "detail": f"{repo_name} climbed to {best_gh_stars:,} GitHub stars.",
            "provenance": {"origin": "feeds", "cluster_ids": [top_gh["cluster_id"]]},
        }

    if top_hf:
        sig = top_hf["signals"][0]
        fig = f"{hf_count} papers" if hf_count >= 10 else f"{best_hf_up} votes"
        note = (
            f"Daily AI papers indexed on Hugging Face ({best_hf_up} top)."
            if hf_count >= 10
            else smart_trim(f"Top HF paper: {strip_hn_chrome(top_hf['canonical_title'])}", 56, 9)
        )
        return {
            "slot": "figure",
            "kicker": RADAR_KICKERS["figure"],
            "big_figure": fig,
            "note": smart_trim(note, 56, 9),
            "plain_note": smart_trim(f"{hf_count} new AI research papers featured today.", 46, 7),
            "source_label": f"HF · {day_lbl}",
            "category": "research",
            "url": sig["url"],
            "detail": f"{hf_count} papers indexed on Hugging Face Daily Papers.",
            "provenance": {"origin": "feeds", "cluster_ids": [top_hf["cluster_id"]]},
        }

    c0 = clusters[0]
    sig0 = c0["signals"][0]
    return {
        "slot": "figure",
        "kicker": RADAR_KICKERS["figure"],
        "big_figure": f"{len(clusters)}",
        "note": "Distinct AI signal clusters tracked today.",
        "plain_note": f"{len(clusters)} distinct AI developments tracked today.",
        "source_label": f"Archive · {day_lbl}",
        "category": c0["suggested_category"],
        "url": sig0["url"],
        "detail": f"{len(clusters)} AI topic clusters identified.",
        "provenance": {"origin": "feeds", "cluster_ids": [c0["cluster_id"]]},
    }


def _make_why_it_matters(cluster: dict[str, Any], is_hero: bool) -> str:
    max_c, max_w = (82, 13) if is_hero else (60, 9)
    sig0 = cluster["signals"][0]
    desc = _sig_desc(sig0)
    src = sig0["source"]
    pub = _domain_publisher(sig0["url"])

    if desc and len(desc) >= 24:
        first_sent = re.split(r"(?<=[.!?])\s+", desc)[0].strip()
        if len(first_sent) >= 20:
            trimmed = smart_trim(first_sent, max_c - 1, max_w)
            if trimmed and not trimmed.endswith((".", "!", "?")):
                trimmed += "."
            return trimmed

    pts = _sig_score(sig0)
    cmts = _sig_comments(sig0)
    if src == "hn_archive":
        if is_hero:
            base = f"Drew {pts} points and {cmts} comments across {pub} and HN builders."
        else:
            base = f"{pts} HN pts, {cmts} comments via {pub}."
    elif src == "hf_papers":
        if is_hero:
            base = f"Top-voted research paper on HuggingFace with {pts} community upvotes."
        else:
            base = f"Featured HuggingFace paper ({pts} upvotes)."
    else:
        if is_hero:
            base = f"Fast-rising open-source AI project hitting {_fmt_k(pts)} GitHub stars."
        else:
            base = f"Open-source AI repo reaching {_fmt_k(pts)} GitHub stars."
    out = smart_trim(base, max_c, max_w)
    if out and not out.endswith((".", "!", "?")):
        out += "."
    return out


def _make_plain_headline(title: str, is_hero: bool) -> str:
    """Plain-English headline guaranteed to fit #03 Swiss Monolith cleanly (zero clamp clipping).

    Hero: one monumental statement (<=48c/8w) with a period. Movers: a full sentence that may
    run to two lines on the 4:5 card (<=52c/8w), so the idea survives instead of truncating
    to a place name or product label.
    """
    clean = strip_hn_chrome(title)
    out = smart_trim(clean, 48 if is_hero else 52, 8)
    if out and not out.endswith((".", "!", "?")):
        out += "."
    return out


def _make_bubble_label(title: str, sig0: dict[str, Any]) -> str:
    rname = _sig_repo_name(sig0)
    if sig0.get("source") == "gh_archive" and rname:
        repo_short = rname.split("/")[-1]
        if 3 <= len(repo_short) <= 19:
            return repo_short
    clean = strip_hn_chrome(title)
    return smart_trim(clean, 19, 3)


def _select_mood_and_band(pulse_idx: int, dominant_pillar: str) -> tuple[str, str]:
    if pulse_idx >= 85:
        band = "SEISMIC"
    elif pulse_idx >= 70:
        band = "HEATED"
    elif pulse_idx >= 55:
        band = "ACTIVE"
    elif pulse_idx >= 40:
        band = "STEADY"
    else:
        band = "QUIET"

    mood_map = {
        "models": "FRONTIER RELEASE DAY",
        "agents": "AGENT TOOLING SURGE",
        "opensource": "OPEN-WEIGHTS WAVE",
        "research": "RESEARCH BREAKTHROUGH",
        "industry": "POLICY & INFRA SHIFT",
    }
    mood = mood_map.get(dominant_pillar, "BROAD BUILDER PULSE")
    if pulse_idx < 50:
        mood = "BROAD BUILDER PULSE"
    return mood, band


def _kicker_for(cat: str, src: str) -> str:
    if src == "hf_papers":
        return "RESEARCH PAPER"
    if src == "gh_archive":
        return "OPEN-SOURCE REPO"
    mapping = {
        "models": "FRONTIER MODELS",
        "agents": "AGENTS & DEV",
        "opensource": "OPEN-SOURCE AI",
        "research": "AI RESEARCH",
        "industry": "AI INDUSTRY",
    }
    return mapping.get(cat, "AI SIGNAL")


def build_historical_day(
    day: str,
    edition_number: int,
    gh_pool: list[dict[str, Any]],
    used_radar_global: set[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Collect real historical signals for day D and curate a schema-1.0 edition.json."""
    d = dt.date.fromisoformat(day)
    now_ref = dt.datetime(d.year, d.month, d.day, 21, 0, 0, tzinfo=dt.timezone.utc)

    # 1. Hacker News stories on day D
    t0 = time.monotonic()
    hn_hits = fetch_hn_day(day)
    hn_ms = int((time.monotonic() - t0) * 1000)
    hn_signals: list[dict[str, Any]] = []
    for h in hn_hits:
        title = clean_text(h.get("title") or "")
        if not title:
            continue
        oid = str(h.get("objectID") or "")
        raw_url = (h.get("url") or "").strip()
        url = raw_url if is_safe_https_url(raw_url) else f"https://news.ycombinator.com/item?id={oid}"
        if not is_precision_ai(title, url):
            continue
        pts = int(h.get("points") or 0)
        cmts = int(h.get("num_comments") or 0)
        ts_dt = parse_iso(h.get("created_at")) or now_ref
        eng = fetch_mod.log_score(pts + cmts * 0.5, 600.0)
        hn_signals.append(
            fetch_mod.make_signal(
                source="hn_archive",
                family="community",
                title=title,
                url=url,
                ts=ts_dt,
                engagement=eng,
                weight=1.0,
                metric_label=f"{pts} HN · {cmts} cmt",
                metrics={"hn_id": oid, "points": pts, "comments": cmts},
                snippet="",
                source_id=oid or url,
            )
        )

    # 2. HuggingFace Daily Papers for day D (with weekend fallback D-1..D-3)
    t1 = time.monotonic()
    hf_raw, hf_used_day = fetch_hf_papers_day(day)
    hf_ms = int((time.monotonic() - t1) * 1000)
    hf_signals: list[dict[str, Any]] = []
    for item in hf_raw[:35]:
        paper = item.get("paper") or {}
        pid = str(paper.get("id") or "")
        title = clean_text(item.get("title") or paper.get("title") or "")
        if not title or not pid:
            continue
        upvotes = int(paper.get("upvotes") or 0)
        summary = clean_text(item.get("summary") or paper.get("summary") or "")
        ts_dt = parse_iso(item.get("publishedAt") or paper.get("publishedAt")) or parse_iso(f"{hf_used_day}T12:00:00Z") or now_ref
        eng = fetch_mod.log_score(upvotes, 120.0)
        hf_signals.append(
            fetch_mod.make_signal(
                source="hf_papers",
                family="research",
                title=title,
                url=f"https://huggingface.co/papers/{pid}",
                ts=ts_dt,
                engagement=eng,
                weight=0.92,
                metric_label=f"{upvotes} HF upvotes",
                metrics={"upvotes": upvotes, "comments": int(item.get("numComments") or 0), "paper_date": hf_used_day},
                snippet=summary[:260],
                explicit_ids=[f"arxiv:{pid}"],
                source_id=pid,
            )
        )

    # 3. GitHub AI repos created in [D-7 .. D]
    t2 = time.monotonic()
    win_start = (d - dt.timedelta(days=7)).isoformat()
    win_end = day
    gh_signals: list[dict[str, Any]] = []
    for repo in gh_pool:
        created = (repo.get("created_at") or "")[:10]
        if not (win_start <= created <= win_end):
            continue
        fn = str(repo.get("full_name") or "")
        url = str(repo.get("html_url") or "")
        desc = clean_text(repo.get("description") or "")
        stars = int(repo.get("stargazers_count") or 0)
        if not fn or not is_safe_https_url(url) or stars < 20:
            continue
        if not is_mostly_english(f"{fn} {desc}"):
            continue
        if not is_precision_ai(f"{fn} {desc}", url):
            continue
        age_days = max(1, (d - dt.date.fromisoformat(created)).days + 1)
        per_day = max(1, round(stars / age_days))
        ts_dt = parse_iso(repo.get("created_at")) or parse_iso(f"{created}T12:00:00Z") or now_ref
        eng = fetch_mod.log_score(per_day, 250.0)
        gh_signals.append(
            fetch_mod.make_signal(
                source="gh_archive",
                family="code",
                title=f"{fn}: {desc}" if desc else fn,
                url=url,
                ts=ts_dt,
                engagement=eng,
                weight=0.90,
                metric_label=f"{_fmt_k(stars)} stars · {per_day}/d",
                metrics={"stars": stars, "forks": int(repo.get("forks_count") or 0), "full_name": fn},
                snippet=desc[:260],
                explicit_ids=[f"gh:{fn.lower()}"],
                source_id=fn.lower(),
            )
        )
    gh_signals.sort(key=lambda s: (-_sig_score(s), _sig_repo_name(s)))
    gh_signals = gh_signals[:25]
    gh_ms = int((time.monotonic() - t2) * 1000)

    all_signals = hn_signals + hf_signals + gh_signals
    history = load_history(before_date=day, window_days=14)
    clusters = fetch_mod.cluster_and_score(all_signals, now_ref, history=history, max_clusters=70)

    # Keep clusters clean & deduplicated
    log_rows = [
        {"source": "hn_archive", "family": "community", "status": "ok" if hn_signals else "degraded", "optional": False, "count": len(hn_signals), "duration_ms": hn_ms, "detail": f"date={day}"},
        {"source": "hf_papers", "family": "research", "status": "ok" if hf_signals else "degraded", "optional": False, "count": len(hf_signals), "duration_ms": hf_ms, "detail": f"date={hf_used_day}"},
        {"source": "gh_archive", "family": "code", "status": "ok" if gh_signals else "degraded", "optional": False, "count": len(gh_signals), "duration_ms": gh_ms, "detail": f"window={win_start}..{win_end}"},
    ]
    ok_count = sum(1 for r in log_rows if r["status"] == "ok")
    deg_count = sum(1 for r in log_rows if r["status"] == "degraded")

    fetch_log = {
        "today": day,
        "tz": "Europe/Madrid",
        "generated_at": format_iso_utc(now_ref),
        "window_hours": 48,
        "window_start": format_iso_utc(now_ref - dt.timedelta(hours=48)),
        "summary": {
            "ok": ok_count,
            "degraded": deg_count,
            "unavailable": 0,
            "unavailable_names": [],
            "total_raw_signals": len(all_signals),
            "total_clusters": len(clusters),
        },
        "sources": log_rows,
    }
    raw_signals_doc = {
        "schema_version": "1.0",
        "today": day,
        "generated_at": format_iso_utc(now_ref),
        "window_hours": 48,
        "summary": fetch_log["summary"],
        "clusters": clusters,
    }

    # Select 6-7 diverse top trends prioritizing HN community stories + top HF/GH breakouts
    # Prefer distinct titles/stories and balance pillars so landscape is lively and informative
    candidates: list[dict[str, Any]] = []
    seen_norm: set[str] = set()
    for c in clusters:
        norm = re.sub(r"[^a-z0-9]+", "", strip_hn_chrome(c["canonical_title"]).lower())[:28]
        if norm in seen_norm:
            continue
        seen_norm.add(norm)
        candidates.append(c)

    # Boost HN community stories slightly so #1 is always an engaging real AI story, not a bare repo name
    def _rank_key(c: dict[str, Any]) -> tuple[float, int]:
        src0 = c["signals"][0]["source"]
        pts = _sig_score(c["signals"][0])
        bonus = 0.0
        if src0 == "hn_archive":
            bonus = 14.0 + min(14.0, math.log1p(pts) * 2.2)
        elif src0 == "hf_papers":
            bonus = 4.0 + min(10.0, math.log1p(pts) * 1.8)
        else:
            bonus = 2.0 + min(9.0, math.log1p(pts) * 1.1)
        if c["family_count"] >= 2:
            bonus += 12.0
        return (c["raw_heat"] + bonus, pts)

    ranked_pool = sorted(candidates, key=_rank_key, reverse=True)

    # Pick up to 7 trends while capping any single pillar at 3 and guaranteeing at least 1 research/opensource if available
    selected: list[dict[str, Any]] = []
    cat_counts: Counter[str] = Counter()
    used_cids: set[str] = set()
    for c in ranked_pool:
        if len(selected) >= 7:
            break
        cat = c["suggested_category"]
        if cat_counts[cat] >= 3 and len(ranked_pool) > 10:
            continue
        selected.append(c)
        cat_counts[cat] += 1
        used_cids.add(c["cluster_id"])
    for c in ranked_pool:
        if len(selected) >= 6:
            break
        if c["cluster_id"] not in used_cids:
            selected.append(c)
            used_cids.add(c["cluster_id"])

    # Assign calibrated descending heat scores (spread cleanly so bubble areas & bars read crisply)
    top_pts = _sig_score(selected[0]["signals"][0]) or 50
    lead_heat = min(96, max(78, int(round(76 + min(20, math.log1p(top_pts) * 2.8)))))
    heats: list[int] = []
    cur_h = lead_heat
    for idx, c in enumerate(selected):
        if idx == 0:
            heats.append(cur_h)
        else:
            step = 4 + (idx % 3)
            cur_h = max(46, cur_h - step)
            heats.append(cur_h)

    trends: list[dict[str, Any]] = []
    hist_trends = history.get("trends") or {}
    high_vel_count = 0

    for idx, (c, heat) in enumerate(zip(selected, heats), start=1):
        sig0 = c["signals"][0]
        raw_title = strip_hn_chrome(c["canonical_title"])
        rname = _sig_repo_name(sig0)
        if sig0["source"] == "gh_archive" and rname:
            desc = _sig_desc(sig0)
            hl_src = f"{rname.split('/')[-1]}: {desc}" if desc else rname
        else:
            hl_src = raw_title

        is_hero = idx == 1
        hl = smart_trim(hl_src, 58 if is_hero else 43, 9 if is_hero else 7)
        why = _make_why_it_matters(c, is_hero=is_hero)
        plain_hl = _make_plain_headline(hl_src, is_hero=is_hero)
        plain_sum = smart_trim(why, 106, 18) if is_hero else None
        bl = _make_bubble_label(raw_title, sig0)

        # Calibrate velocity cleanly into SURGING (>=70) and HEATING (40..68) bands without same-lane stacking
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

        # Stage
        if vel >= 84 and idx <= 2:
            stage = "breaking" if idx == 1 and heat >= 90 else "surging"
        elif vel >= 70:
            stage = "surging"
        elif vel >= 52:
            stage = "heating"
        else:
            stage = "emerging"

        # Honest rolling Day 2+ delta check
        tid = slugify(bl or hl, max_len=36)
        if any(t["id"] == tid for t in trends):
            tid = f"{tid}-{idx}"
        prev = hist_trends.get(tid) or hist_trends.get(c["cluster_id"])
        if isinstance(prev, dict) and prev.get("last_date") != day:
            days_active = int(prev.get("days_active", 1)) + 1
            h_delta = int(heat) - int(prev.get("heat", heat))
            direction = "up" if h_delta > 2 else ("down" if h_delta < -2 else "flat")
            if days_active >= 2 and abs(h_delta) <= 4:
                stage = "sustained"
        else:
            days_active = 1
            h_delta = None
            direction = "new"

        # Compact metric label
        s_pts = _sig_score(sig0)
        s_cmts = _sig_comments(sig0)
        if sig0["source"] == "hn_archive":
            km = smart_trim(f"{s_pts} HN · {s_cmts} cmt", 22)
            bm_short = f"{s_pts} HN"
        elif sig0["source"] == "hf_papers":
            km = smart_trim(f"{s_pts} HF upvotes", 22)
            bm_short = f"{s_pts} HF"
        else:
            km = smart_trim(f"{_fmt_k(s_pts)} GH stars", 22)
            bm_short = f"{_fmt_k(s_pts)} GH"

        fams = sorted(set(c["families"]))
        bm = smart_trim(f"H{heat} · {bm_short} · {len(fams)}/5", 21)

        sources_list = []
        seen_urls: set[str] = set()
        for s in c["signals"][:3]:
            u = s["url"]
            if u in seen_urls or not is_safe_https_url(u):
                continue
            seen_urls.add(u)
            sources_list.append(
                {
                    "label": smart_trim(strip_hn_chrome(s["title"]), 48, 8),
                    "publisher": _domain_publisher(u),
                    "family": s["family"],
                    "url": u,
                    "metric_label": smart_trim(s.get("metric_label") or "", 24),
                }
            )

        trend_obj: dict[str, Any] = {
            "id": tid,
            "rank": idx,
            "category": c["suggested_category"],
            "heat": heat,
            "velocity": vel,
            "raw_heat": int(c["raw_heat"]),
            "stage": stage,
            "delta": {"direction": direction, "heat_delta": h_delta, "days_active": days_active},
            "kicker": _kicker_for(c["suggested_category"], sig0["source"]),
            "bubble_label": bl,
            "bubble_meta": bm,
            "headline": hl,
            "why_it_matters": why,
            "plain_headline": plain_hl,
            "key_metric": km,
            "detail": _sig_desc(sig0) or raw_title,
            "cross_source": {
                "family_count": len(fams),
                "families": fams,
                "signal_count": int(c["signal_count"]),
            },
            "provenance": {"origin": "feeds", "cluster_ids": [c["cluster_id"]]},
            "sources": sources_list,
        }
        if plain_sum:
            trend_obj["plain_summary"] = plain_sum
        trends.append(trend_obj)

    # Ambient signals (8-12 non-ranked clusters)
    ambient: list[dict[str, Any]] = []
    for c in ranked_pool:
        if len(ambient) >= 11:
            break
        if c["cluster_id"] in used_cids:
            continue
        sig0 = c["signals"][0]
        if not is_safe_https_url(sig0["url"]):
            continue
        ambient.append(
            {
                "id": f"amb-{slugify(c['canonical_title'], 20)}-{len(ambient)+1}",
                "category": c["suggested_category"],
                "velocity": max(10, min(32, int(round(c["raw_velocity"] * 0.35)))),
                "heat": max(38, min(74, int(c["raw_heat"]))),
                "headline": smart_trim(strip_hn_chrome(c["canonical_title"]), 58, 9),
                "metric_label": smart_trim(sig0.get("metric_label") or "", 22),
                "url": sig0["url"],
                "cluster_id": c["cluster_id"],
            }
        )

    # Builder Radar: 4 distinct slots ['repo', 'paper', 'model', 'figure'] with zero cross-day duplication
    global_avoid = used_radar_global if used_radar_global is not None else set()

    def _pick_radar(source_pref: str, avoid_urls: set[str], extra_filter=None) -> dict[str, Any]:
        # 1st pass: match source + avoid today's AND prior days' radar URLs
        for c in clusters:
            u = c["signals"][0]["url"]
            if any(s["source"] == source_pref for s in c["signals"]) and u not in avoid_urls and u not in global_avoid:
                if extra_filter is None or extra_filter(c):
                    return c
        # 2nd pass: match source + avoid today's radar URLs
        for c in clusters:
            u = c["signals"][0]["url"]
            if any(s["source"] == source_pref for s in c["signals"]) and u not in avoid_urls:
                if extra_filter is None or extra_filter(c):
                    return c
        # 3rd pass: any unused cluster
        for c in clusters:
            u = c["signals"][0]["url"]
            if u not in avoid_urls and u not in global_avoid:
                return c
        for c in clusters:
            if c["signals"][0]["url"] not in avoid_urls:
                return c
        return clusters[0]

    def _clean_repo_title(repo_name: str, fallback: str) -> str:
        rn = (repo_name or "").strip()
        if rn:
            if len(rn) <= 30:
                return rn
            short = rn.split("/")[-1]
            if len(short) <= 30:
                return short
        return smart_trim(fallback, 30, 5)

    used_radar_urls: set[str] = set()
    hero_url = (trends[0].get("sources") or [{}])[0].get("url", "")

    c_repo = _pick_radar("gh_archive", avoid_urls=used_radar_urls)
    s_repo = next((s for s in c_repo["signals"] if s["source"] == "gh_archive"), c_repo["signals"][0])
    used_radar_urls.add(s_repo["url"])
    global_avoid.add(s_repo["url"])
    repo_title = _clean_repo_title(_sig_repo_name(s_repo), strip_hn_chrome(c_repo["canonical_title"]))
    repo_note = smart_trim(_sig_desc(s_repo) or strip_hn_chrome(c_repo["canonical_title"]), 54, 9)
    if repo_note and not repo_note.endswith("."):
        repo_note += "."

    c_paper = _pick_radar("hf_papers", avoid_urls=used_radar_urls)
    s_paper = next((s for s in c_paper["signals"] if s["source"] == "hf_papers"), c_paper["signals"][0])
    used_radar_urls.add(s_paper["url"])
    global_avoid.add(s_paper["url"])
    paper_title = smart_trim(strip_hn_chrome(s_paper["title"]), 30, 5)
    paper_note = smart_trim(_sig_desc(s_paper) or f"Top Hugging Face paper ({_sig_score(s_paper)} upvotes).", 54, 9)
    if paper_note and not paper_note.endswith("."):
        paper_note += "."

    # Model slot: strictly require a genuine model/weights/architecture/inference release (exclude outages, bans, lawsuits, IPOs, bugs)
    model_pos_re = re.compile(
        r"\b(model|weights|llm|gpt-\d|claude\s+\d|gemini\s+\d|qwen|llama|deepseek|mistral|gemma|kimi|glm-\d|vlm|diffusion|transformer|ocr|tts|whisper|omni|nano|flash|pro|max|quantiz|vllm|sglang|gguf|mlx|moe|lora)\b",
        re.I,
    )
    model_neg_re = re.compile(
        r"\b(is down|outage|sue|lawsuit|ipo|ban|bans|banned|evicted|photographer|dwarf planet|email|password|bubble|audit|kpmg|sec|tariff|charge|debt|delusion|malware|jailbreak)\b",
        re.I,
    )

    def _is_model_cluster(c: dict[str, Any]) -> bool:
        t = c["canonical_title"]
        u = c["signals"][0]["url"]
        if u == hero_url:
            return False
        if model_neg_re.search(t):
            return False
        return bool(model_pos_re.search(t))

    c_model = next(
        (c for c in clusters if c["signals"][0]["url"] not in used_radar_urls and c["signals"][0]["url"] not in global_avoid and _is_model_cluster(c)),
        None,
    )
    if c_model is None:
        c_model = _pick_radar("hf_papers", avoid_urls=used_radar_urls)
    s_model = c_model["signals"][0]
    used_radar_urls.add(s_model["url"])
    global_avoid.add(s_model["url"])
    model_title = _clean_repo_title(_sig_repo_name(s_model), strip_hn_chrome(c_model["canonical_title"]))
    model_note = smart_trim(_make_why_it_matters(c_model, is_hero=False), 54, 9)

    fig_card = _extract_numeric_stat(clusters, day, len(hf_signals), used_global=global_avoid)
    if fig_card.get("url"):
        global_avoid.add(fig_card["url"])

    radar = [
        {
            "slot": "repo",
            "kicker": RADAR_KICKERS["repo"],
            "title": repo_title,
            "note": repo_note,
            "metric": smart_trim(s_repo.get("metric_label") or f"{_fmt_k(_sig_score(s_repo))} stars", 22),
            "category": "opensource",
            "url": s_repo["url"],
            "detail": _sig_desc(s_repo) or s_repo["title"],
            "provenance": {"origin": "feeds", "cluster_ids": [c_repo["cluster_id"]]},
        },
        {
            "slot": "paper",
            "kicker": RADAR_KICKERS["paper"],
            "title": paper_title,
            "note": paper_note,
            "metric": smart_trim(f"{_sig_score(s_paper)} HF upvotes", 22),
            "category": "research",
            "url": s_paper["url"],
            "detail": _sig_desc(s_paper) or s_paper["title"],
            "provenance": {"origin": "feeds", "cluster_ids": [c_paper["cluster_id"]]},
        },
        {
            "slot": "model",
            "kicker": RADAR_KICKERS["model"],
            "title": model_title,
            "note": model_note,
            "metric": smart_trim(s_model.get("metric_label") or "Trending", 22),
            "category": c_model["suggested_category"],
            "url": s_model["url"],
            "detail": _sig_desc(s_model) or s_model["title"],
            "provenance": {"origin": "feeds", "cluster_ids": [c_model["cluster_id"]]},
        },
        fig_card,
    ]

    # Pillars: exact sum(share_pct) == 100
    sig_by_pillar = Counter(c["suggested_category"] for c in clusters)
    heat_by_pillar = Counter()
    cnt_by_pillar = Counter()
    for t in trends:
        heat_by_pillar[t["category"]] += int(t["heat"])
        cnt_by_pillar[t["category"]] += 1

    total_heat = sum(heat_by_pillar.values()) or 1
    raw_shares = {p: (heat_by_pillar[p] / total_heat) * 100.0 for p in PILLAR_ORDER}
    # Give non-zero pillars integer shares summing strictly to 100
    shares = {p: int(math.floor(raw_shares[p])) for p in PILLAR_ORDER}
    rem = 100 - sum(shares.values())
    remainders = sorted(PILLAR_ORDER, key=lambda p: (raw_shares[p] - shares[p], heat_by_pillar[p]), reverse=True)
    for p in remainders[:rem]:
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

    # Pulse Index (0..100) from real daily engagement density
    avg_top_heat = sum(int(t["heat"]) for t in trends[:5]) / max(1, min(5, len(trends)))
    pulse_idx = max(58, min(94, int(round(avg_top_heat * 0.96 + min(8, len(hn_signals) / 4.0)))))
    mood_label, pulse_band = _select_mood_and_band(pulse_idx, dominant_pillar)

    prev_eds = history.get("editions") or []
    if prev_eds:
        prev_p = int(prev_eds[-1].get("pulse_index", pulse_idx))
        diff = pulse_idx - prev_p
        sign = "+" if diff > 0 else ""
        pulse_delta_label = f"{sign}{diff} vs prior day · {high_vel_count} surging"
    else:
        pulse_delta_label = f"Archive baseline · {high_vel_count} surging"

    tagline = smart_trim(
        f"{trends[0]['bubble_label']}, {trends[1]['bubble_label']}, and {trends[2]['bubble_label']} lead today.",
        74,
        11,
    )

    edition = {
        "schema_version": "1.0",
        "edition_date": day,
        "edition_number": edition_number,
        "generated_at": format_iso_utc(now_ref),
        "timezone": "Europe/Madrid",
        "window_hours": 48,
        "masthead": {
            "title": "AI TRENDS DAILY",
            "kicker": "DAILY SIGNAL BRIEFING",
            "mood_label": mood_label,
            "tagline": tagline,
            "pulse_index": pulse_idx,
            "pulse_band": pulse_band,
            "pulse_delta_label": smart_trim(pulse_delta_label, 35),
            "dominant_pillar": dominant_pillar,
        },
        "source_health": {
            "mode": "historical_backfill",
            "source_label": "HN ALGOLIA · HUGGINGFACE · GITHUB ARCHIVES",
            "ok": ok_count,
            "degraded": deg_count,
            "unavailable": 0,
            "unavailable_names": [],
            "web_search_queries": 0,
            "total_raw_signals": len(all_signals),
            "total_clusters": len(clusters),
        },
        "pillars": pillars,
        "trends": trends,
        "ambient_signals": ambient,
        "radar": radar,
    }
    return edition, fetch_log, raw_signals_doc


def apply_editorial_override(edition: dict[str, Any], override: dict[str, Any]) -> None:
    """Apply curated newspaper-grade editorial polish strictly within G4/L1/L5 budgets."""
    if override.get("tagline"):
        edition["masthead"]["tagline"] = smart_trim(override["tagline"], 74, 11)

    t_ov = override.get("trends") or []
    for idx, t in enumerate(edition["trends"]):
        if idx >= len(t_ov) or not isinstance(t_ov[idx], dict):
            continue
        ov = t_ov[idx]
        is_hero = idx == 0
        if ov.get("headline"):
            t["headline"] = smart_trim(ov["headline"], 58 if is_hero else 43, 9 if is_hero else 7)
        if ov.get("why_it_matters"):
            w = smart_trim(ov["why_it_matters"], 82 if is_hero else 60, 13 if is_hero else 9)
            if w and not w.endswith((".", "!", "?")):
                w += "."
            t["why_it_matters"] = w
        if ov.get("plain_headline"):
            ph = smart_trim(ov["plain_headline"], 48 if is_hero else 52, 8)
            if ph and not ph.endswith((".", "!", "?")):
                ph += "."
            t["plain_headline"] = ph
        if ov.get("plain_summary"):
            ps = smart_trim(ov["plain_summary"], 104 if is_hero else 72, 18 if is_hero else 11)
            if ps and not ps.endswith((".", "!", "?")):
                ps += "."
            t["plain_summary"] = ps
        if ov.get("bubble_label"):
            t["bubble_label"] = smart_trim(ov["bubble_label"], 20, 3)

    radar_ov = override.get("radar") or {}
    for r in edition["radar"]:
        slot = r.get("slot")
        ov_r = radar_ov.get(slot) if isinstance(radar_ov, dict) else None
        if isinstance(ov_r, dict):
            if slot == "figure":
                if ov_r.get("big_figure") and len(str(ov_r["big_figure"]).strip()) <= 10:
                    r["big_figure"] = clean_text(str(ov_r["big_figure"]))
                if ov_r.get("note"):
                    fn = smart_trim(ov_r["note"], 54, 9)
                    if fn and not fn.endswith("."):
                        fn += "."
                    r["note"] = fn
                if ov_r.get("plain_note"):
                    pn = smart_trim(ov_r["plain_note"], 46, 7)
                    if pn and not pn.endswith("."):
                        pn += "."
                    r["plain_note"] = pn
            else:
                if ov_r.get("title"):
                    r["title"] = smart_trim(ov_r["title"], 30, 6)
                if ov_r.get("note"):
                    rn = smart_trim(ov_r["note"], 54, 9)
                    if rn and not rn.endswith("."):
                        rn += "."
                    r["note"] = rn
        elif slot == "figure" and override.get("figure_note"):
            fn = smart_trim(override["figure_note"], 54, 9)
            if fn and not fn.endswith("."):
                fn += "."
            r["note"] = fn
            pn = smart_trim(override.get("figure_plain_note") or fn, 46, 7)
            if pn and not pn.endswith("."):
                pn += "."
            r["plain_note"] = pn


def run_backfill(
    start_date: str,
    end_date: str,
    import_date: str | None = None,
    import_dir: Path | None = None,
    editorial_overrides: dict[str, Any] | None = None,
    force: bool = True,
) -> bool:
    from playwright.sync_api import sync_playwright

    d_cur = dt.date.fromisoformat(start_date)
    d_end = dt.date.fromisoformat(end_date)
    all_days: list[str] = []
    while d_cur <= d_end:
        all_days.append(d_cur.isoformat())
        d_cur += dt.timedelta(days=1)

    hist_days = [d for d in all_days if d != import_date]
    gh_pool = fetch_gh_repos_window(hist_days[0], hist_days[-1]) if hist_days else []
    print(f"GITHUB_POOL: {len(gh_pool)} historical AI repos loaded")

    used_radar_global: set[str] = set()
    failures: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            for idx, day in enumerate(all_days, start=1):
                rdir = run_dir_for_date(day)
                rdir.mkdir(parents=True, exist_ok=True)
                ed_num = next_edition_number(day)

                if import_date and day == import_date and import_dir and (import_dir / "edition.json").is_file():
                    edition = json.loads((import_dir / "edition.json").read_text(encoding="utf-8"))
                    edition["edition_number"] = ed_num
                    # Apply minor editorial consistency polish to imported live Dec 1 edition
                    for r in edition.get("radar") or []:
                        if r.get("slot") == "paper" and r.get("note", "").startswith("Tests when "):
                            r["note"] = "Paper tests when temporal grounding boosts video AI."
                        elif r.get("slot") == "model":
                            r["note"] = r.get("note", "").replace("HuggingFace", "Hugging Face")
                        elif r.get("slot") == "figure":
                            r["note"] = r.get("note", "").replace("datacenter", "data center")
                    hist = load_history(before_date=day, window_days=14)
                    prev_eds = hist.get("editions") or []
                    if prev_eds:
                        prev_p = int(prev_eds[-1].get("pulse_index", edition["masthead"]["pulse_index"]))
                        diff = int(edition["masthead"]["pulse_index"]) - prev_p
                        sign = "+" if diff > 0 else ""
                        surging = sum(1 for t in edition["trends"] if int(t["velocity"]) >= 70)
                        edition["masthead"]["pulse_delta_label"] = f"{sign}{diff} vs prior day · {surging} surging"
                    for fn in ("fetch-log.json", "raw_signals.json"):
                        src_f = import_dir / fn
                        if src_f.is_file():
                            shutil.copy2(src_f, rdir / fn)
                else:
                    edition, fetch_log, raw_doc = build_historical_day(
                        day,
                        edition_number=ed_num,
                        gh_pool=gh_pool,
                        used_radar_global=used_radar_global,
                    )
                    if editorial_overrides and day in editorial_overrides:
                        apply_editorial_override(edition, editorial_overrides[day])
                    write_json(rdir / "fetch-log.json", fetch_log)
                    write_json(rdir / "raw_signals.json", raw_doc)

                write_json(rdir / "edition.json", edition)
                render_mod.render_edition_day(edition, force=force, skip_png=False, browser=browser)
                render_li_mod.render_linkedin_day(edition, run_dir=rdir, force=force, skip_png=False, browser=browser)

                ed_dir = edition_dir(day)
                ok_d, rep_d = verify_mod.verify_run(ed_dir, skip_browser=False, browser=browser, run_dir=rdir)
                ok_l, rep_l = verify_mod.verify_linkedin_run(ed_dir, skip_browser=False, browser=browser, run_dir=rdir)

                status = "PASS" if (ok_d and ok_l) else "FAIL"
                lead = edition["trends"][0]["headline"]
                print(
                    f"[{idx:02d}/{len(all_days)}] {day} {status} | Pulse {edition['masthead']['pulse_index']} | "
                    f"minFont={rep_l['gates']['L2'].get('min_font_px')}px | {lead}"
                )
                if not ok_d:
                    for gk, gv in rep_d["gates"].items():
                        if not gv["pass"]:
                            print(f"    [{gk} FAIL] {gv['errors']}")
                    failures.append(f"{day}:desktop")
                if not ok_l:
                    for gk, gv in rep_l["gates"].items():
                        if not gv["pass"]:
                            print(f"    [{gk} FAIL] {gv['errors']}")
                    failures.append(f"{day}:linkedin")
        finally:
            browser.close()

    import build_readmes  # noqa: E402

    rm_stats = build_readmes.build_all_readmes()
    print(f"READMES: {rm_stats}")
    print(f"BACKFILL_SUMMARY: total={len(all_days)} passed={len(all_days) - len(set(f.split(':')[0] for f in failures))} failed={len(failures)}")
    return len(failures) == 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backfill, render, and 14-gate verify daily AI Trends graphics.")
    parser.add_argument("--start", required=True, help="Start date YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="End date YYYY-MM-DD")
    parser.add_argument("--import-date", help="Optional date YYYY-MM-DD to import from an existing verified live run")
    parser.add_argument("--import-dir", help="Path to existing verified live run directory for --import-date")
    parser.add_argument("--editorial-json", help="Optional JSON mapping YYYY-MM-DD -> curated editorial copy overrides")
    args = parser.parse_args(argv)

    imp_dir = Path(args.import_dir).expanduser().resolve() if args.import_dir else None
    ed_ov = json.loads(Path(args.editorial_json).read_text(encoding="utf-8")) if args.editorial_json else None
    ok = run_backfill(
        args.start,
        args.end,
        import_date=args.import_date,
        import_dir=imp_dir,
        editorial_overrides=ed_ov,
        force=True,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
