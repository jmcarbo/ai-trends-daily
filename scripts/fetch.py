#!/usr/bin/env python3
"""Fetch live AI signals from zero-auth public APIs and RSS/Atom feeds.

100% Python stdlib. Parallelized with graceful degradation per source.
Outputs:
  <RUN>/fetch-log.json    per-source status, counts, timings, and errors
  <RUN>/raw_signals.json  top deduplicated SignalClusters scored by raw_heat & raw_velocity

Exit codes:
  0  all non-optional sources succeeded
  2  degraded/partial (some sources unavailable, >= min_ok_sources and >= min_signals collected)
  1  insufficient data (< min_ok_sources or < min_signals)
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import difflib
import email.utils
import hashlib
import html
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from common import (  # noqa: E402
    format_iso_utc,
    load_config,
    load_history,
    local_now,
    make_run_dir,
    now_utc,
    parse_iso,
    write_json,
)

USER_AGENT = "ai-trends-daily/1.0 (+https://github.com/jmcarbo/ai-trends-daily)"
REDDIT_USER_AGENT = f"{sys.platform}:ai-trends-daily:v1.0 (by /u/local_reader)"

AI_TERM_RE = re.compile(
    r"\b("
    r"ai|llm|llms|gpt|gpt-\d\w*|chatgpt|claude|gemini|o[134]-?mini|o[134]-?pro|deepseek|qwen|"
    r"llama|mistral|gemma|phi-\d|grok|sonnet|opus|haiku|sora|veo|flux|diffusion|transformer|"
    r"mamba|moe|reasoning model|world model|vlm|multimodal|rag|mcp|model context protocol|"
    r"agentic|ai agent|coding agent|cursor|windsurf|claude code|codex|vllm|sglang|ollama|"
    r"llama\.cpp|mlx|gguf|fp8|fp4|nvfp4|cuda|triton|pytorch|jax|hugging\s?face|arxiv|openai|"
    r"anthropic|deepmind|xai|perplexity|cohere|thinking machines|open weights|open-weights|"
    r"fine-?tun\w*|rlhf|grpo|post-?training|evals?|benchmark|inference|neural|foundation model|"
    r"ai safety|alignment|synthetic data|token|context window|embedding|vector db|voice model|"
    r"text-to-video|image generation|computer use|browser agent|ai chip|blackwell|rubin|tpu"
    r")\b",
    re.IGNORECASE,
)

AI_DOMAINS = (
    "arxiv.org",
    "huggingface.co",
    "openai.com",
    "anthropic.com",
    "deepmind.google",
    "ai.meta.com",
    "mistral.ai",
    "deepseek.com",
    "x.ai",
    "blog.google/technology/ai",
)

NOISE_RE = re.compile(
    r"\b(airdrop|memecoin|solana token|crypto bot|pump\.fun|presale|nft mint|forex ea)\b",
    re.IGNORECASE,
)

ARXIV_ID_RE = re.compile(
    r"(?:arxiv\.org/(?:abs|pdf|html)/|huggingface\.co/papers/)(\d{4}\.\d{4,5})(?:v\d+)?",
    re.IGNORECASE,
)
GH_REPO_RE = re.compile(
    r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?(?:/|$|\?|#)",
    re.IGNORECASE,
)
HF_ENTITY_RE = re.compile(
    r"huggingface\.co/(?:datasets/|spaces/)?([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:/|$|\?|#)",
    re.IGNORECASE,
)
HF_NON_REPO_PREFIXES = ("papers", "blog", "docs", "models", "datasets", "spaces", "posts", "collections")

STRIP_PREFIX_RE = re.compile(
    r"^(?:\[[A-Za-z0-9+/\- ]{1,12}\]\s*|(?:show|launch|ask|tell)\s+hn:\s*)+",
    re.IGNORECASE,
)
STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "over", "your", "their",
    "have", "will", "about", "what", "when", "where", "how", "why", "its", "are", "was",
    "were", "been", "being", "can", "could", "should", "would", "not", "but", "out", "all",
    "now", "more", "than", "just", "very", "also", "some", "most", "only", "make", "makes",
}
GENERIC_AI_WORDS = {
    "model", "models", "paper", "open", "source", "release", "releases", "released",
    "new", "using", "via", "ai", "llm", "llms", "large", "language", "system", "framework",
    "tool", "tools", "code", "data", "training", "learning", "neural", "agent", "agents",
}

TRACKING_PARAMS = {
    "ref", "source", "si", "s", "fbclid", "gclid", "ocid", "spm", "feature", "t",
}

CONFIRM_BONUS = {1: 0, 2: 14, 3: 24, 4: 32, 5: 38}


def clean_text(raw: str | None, max_len: int = 280) -> str:
    if not raw:
        return ""
    text = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        text = text[: max_len - 1].rstrip() + "…"
    return text


def is_ai_relevant(title: str, url: str = "", snippet: str = "") -> bool:
    blob = f"{title} {url} {snippet}"
    if NOISE_RE.search(blob):
        return False
    low_url = url.lower()
    if any(dom in low_url for dom in AI_DOMAINS):
        return True
    return bool(AI_TERM_RE.search(blob))


def canonicalize_url(url: str | None) -> str:
    if not url:
        return ""
    s = url.strip()
    if not s:
        return ""
    try:
        p = urllib.parse.urlsplit(s)
    except Exception:
        return ""
    scheme = "https" if p.scheme in ("http", "https", "") else p.scheme.lower()
    if scheme != "https":
        return ""
    host = (p.netloc or "").lower()
    for pref in ("www.", "m.", "mobile.", "old."):
        if host.startswith(pref):
            host = host[len(pref) :]
    if not host:
        return ""
    path = re.sub(r"/+", "/", p.path or "").rstrip("/")
    query_items = []
    for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=False):
        kl = k.lower()
        if kl.startswith("utm_") or kl.startswith("mc_") or kl in TRACKING_PARAMS:
            continue
        query_items.append((k, v))
    query = urllib.parse.urlencode(sorted(query_items))
    return urllib.parse.urlunsplit((scheme, host, path, query, ""))


def extract_entity_keys(url: str, extra_urls: list[str] | None = None, explicit_ids: list[str] | None = None) -> list[str]:
    keys: set[str] = set()
    for eid in explicit_ids or []:
        if eid:
            keys.add(eid.lower())
    urls = [url] + list(extra_urls or [])
    for u in urls:
        if not u:
            continue
        for m in ARXIV_ID_RE.finditer(u):
            keys.add(f"arxiv:{m.group(1)}")
        for m in GH_REPO_RE.finditer(u):
            repo = m.group(1).lower().rstrip("/")
            owner = repo.split("/")[0]
            if owner not in ("topics", "trending", "search", "explore", "settings", "orgs", "features"):
                keys.add(f"gh:{repo}")
        for m in HF_ENTITY_RE.finditer(u):
            ent = m.group(1).lower().rstrip("/")
            first = ent.split("/")[0]
            if first not in HF_NON_REPO_PREFIXES:
                keys.add(f"hf:{ent}")
    return sorted(keys)


def normalize_title_tokens(title: str) -> tuple[str, set[str], set[str]]:
    t = STRIP_PREFIX_RE.sub("", title or "").strip().lower()
    t = re.sub(r"[^a-z0-9.+/-]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    raw_tokens = re.findall(r"[a-z0-9]+(?:[.-][a-z0-9]+)*", t)
    sig = {tok for tok in raw_tokens if (len(tok) >= 3 or re.match(r"^[a-z]\d|\d[a-z]$", tok)) and tok not in STOPWORDS}
    specific = {tok for tok in sig if tok not in GENERIC_AI_WORDS}
    return t, sig, specific


def guess_category(title: str, url: str = "", snippet: str = "", sources: set[str] | None = None) -> str:
    blob = f"{title} {url} {snippet}".lower()
    srcs = sources or set()
    # Explicit open-weights / open-source signals
    if any(k in blob for k in (
        "open-weight", "open weight", "apache 2.0", "apache-2.0", "mit license", "gguf",
        "llama.cpp", "ollama", "vllm", "sglang", "mlx", "qwen", "deepseek", "gemma",
        "mistral", "huggingface.co/", "weights released", "open-source model", "local llm",
        "quantiz", "fp4", "fp8", "lora", "unsloth",
    )):
        if not any(k in blob for k in ("mcp", "coding agent", "claude code", "cursor", "windsurf")):
            return "opensource"
    # Agents & dev tools
    if any(k in blob for k in (
        "agent", "agentic", "mcp", "model context protocol", "claude code", "codex",
        "cursor", "windsurf", "devin", "copilot", "sdk", "cli", "tool use", "function calling",
        "workflow", "sandbox", "browser use", "computer use", "evals", "ide", "harness",
    )):
        return "agents"
    # Industry, funding, policy, infra deals
    if any(k in blob for k in (
        "billion", "million", "funding", "raises", "valuation", "acquir", "antitrust",
        "lawsuit", "copyright", "regulation", "eu ai act", "senate", "congress", "white house",
        "tariff", "export control", "datacenter", "data center", "gigawatt", "nuclear",
        "enterprise", "ipo", "layoff", "hires", "ceo", "deal", "partnership", "capex",
    )):
        return "industry"
    # Frontier models & lab releases
    if any(k in blob for k in (
        "gpt-5", "gpt-4", "o3", "o4", "claude 4", "claude 3", "opus", "sonnet", "haiku",
        "gemini 2", "gemini 3", "gemini 4", "grok", "sora", "veo", "frontier model",
        "openai.com", "anthropic.com", "deepmind.google", "blog.google/technology/ai",
        "reasoning model", "world model", "genie", "benchmark", "arena",
    )):
        return "models"
    # Research / papers
    if "arxiv.org" in blob or "huggingface.co/papers" in blob or srcs.issubset({"arxiv_rss", "arxiv_api", "hf_papers"}):
        return "research"
    if any(k in blob for k in ("paper", "preprint", "theorem", "scaling law", "ablation", "mechanistic", "interpretability", "rlhf", "grpo", "post-training", "attention")):
        return "research"
    if "github.com" in blob or "gh_repos" in srcs or "hf_models" in srcs or "hf_trending" in srcs:
        return "opensource"
    return "industry"


def parse_rss_date(raw: str | None) -> dt.datetime | None:
    if not raw:
        return None
    s = raw.strip()
    iso = parse_iso(s)
    if iso:
        return iso
    try:
        parsed = email.utils.parsedate_to_datetime(s)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except Exception:
        return None


def http_get(
    url: str,
    timeout: int = 10,
    headers: dict[str, str] | None = None,
    allow_retry: bool = True,
) -> tuple[bytes, str]:
    req_headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if headers:
        req_headers.update(headers)
    attempts = 2 if allow_retry else 1
    last_err: Exception | None = None
    for idx in range(attempts):
        try:
            req = urllib.request.Request(url, headers=req_headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                ctype = resp.headers.get("Content-Type", "")
                data = resp.read()
                return data, ctype
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code in (500, 502, 503, 504) and idx + 1 < attempts:
                time.sleep(1.5)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last_err = e
            if idx + 1 < attempts:
                time.sleep(1.5)
                continue
            raise
    assert last_err is not None
    raise last_err


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_feed_xml(data: bytes) -> list[dict[str, Any]]:
    """Parse RSS 2.0, RSS 1.0 (RDF), or Atom XML via stdlib ElementTree."""
    root = ET.fromstring(data)
    items: list[dict[str, Any]] = []
    root_name = _local_tag(root.tag)

    if root_name == "feed":
        for entry in root:
            if _local_tag(entry.tag) != "entry":
                continue
            title = ""
            link = ""
            published = ""
            summary = ""
            for child in entry:
                ct = _local_tag(child.tag)
                if ct == "title":
                    title = "".join(child.itertext()).strip()
                elif ct == "link":
                    href = child.attrib.get("href") or (child.text or "").strip()
                    rel = child.attrib.get("rel", "alternate")
                    if href and (not link or rel == "alternate"):
                        link = href.strip()
                elif ct in ("published", "updated") and not published:
                    published = (child.text or "").strip()
                elif ct in ("summary", "content") and not summary:
                    summary = "".join(child.itertext()).strip()
            if title and link:
                items.append({"title": title, "url": link, "date": published, "snippet": summary})
    else:
        # RSS 2.0 or RDF/RSS 1.0
        for elem in root.iter():
            if _local_tag(elem.tag) != "item":
                continue
            title = ""
            link = ""
            published = ""
            summary = ""
            for child in elem:
                ct = _local_tag(child.tag)
                if ct == "title":
                    title = "".join(child.itertext()).strip()
                elif ct == "link" and not link:
                    link = (child.text or "").strip()
                elif ct in ("pubdate", "date", "published", "updated") and not published:
                    published = (child.text or "").strip()
                elif ct in ("description", "encoded", "summary") and not summary:
                    summary = "".join(child.itertext()).strip()
            if title and link:
                items.append({"title": title, "url": link, "date": published, "snippet": summary})
    return items


def log_score(metric: float, ceiling: float) -> float:
    if metric <= 0 or ceiling <= 0:
        return 0.0
    return 100.0 * min(1.0, math.log1p(metric) / math.log1p(ceiling))


def make_signal(
    source: str,
    family: str,
    title: str,
    url: str,
    ts: dt.datetime,
    engagement: float,
    weight: float,
    metric_label: str,
    metrics: dict[str, Any],
    snippet: str = "",
    extra_urls: list[str] | None = None,
    explicit_ids: list[str] | None = None,
    source_id: str = "",
) -> dict[str, Any]:
    clean_t = clean_text(title, 220)
    canon = canonicalize_url(url)
    sig_hash = hashlib.sha1(f"{source}:{source_id or canon or clean_t}".encode("utf-8")).hexdigest()[:10]
    return {
        "signal_id": f"s_{sig_hash}",
        "source": source,
        "family": family,
        "title": clean_t,
        "url": url.strip(),
        "canonical_url": canon,
        "ts": format_iso_utc(ts),
        "engagement": round(max(0.0, min(100.0, engagement)), 2),
        "weight": weight,
        "weighted_score": round(max(0.0, min(100.0, engagement * weight)), 2),
        "metric_label": clean_text(metric_label, 28),
        "metrics": metrics,
        "snippet": clean_text(snippet, 280),
        "entity_keys": extract_entity_keys(url, extra_urls=extra_urls, explicit_ids=explicit_ids),
    }


def fetch_source(
    key: str,
    spec: dict[str, Any],
    now: dt.datetime,
    window_hours: int,
    timeout: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    t0 = time.monotonic()
    family = spec["family"]
    optional = bool(spec.get("optional", False))
    stype = spec["type"]
    cutoff = now - dt.timedelta(hours=window_hours)
    signals: list[dict[str, Any]] = []
    status = "ok"
    detail = ""
    raw_total = 0

    try:
        if stype in ("hn_algolia", "hn_algolia_recent"):
            url = spec["url"].replace("{cutoff_48h}", str(int(cutoff.timestamp())))
            data, _ = http_get(url, timeout=timeout)
            payload = json.loads(data.decode("utf-8"))
            hits = payload.get("hits", [])
            raw_total = len(hits)
            for h in hits:
                title = h.get("title") or ""
                oid = str(h.get("objectID") or "")
                link = h.get("url") or f"https://news.ycombinator.com/item?id={oid}"
                pts = int(h.get("points") or 0)
                comments = int(h.get("num_comments") or 0)
                created_i = int(h.get("created_at_i") or 0)
                ts = dt.datetime.fromtimestamp(created_i, tz=dt.timezone.utc) if created_i else now
                if ts < cutoff:
                    continue
                if spec.get("filter_ai") and not is_ai_relevant(title, link):
                    continue
                eng = log_score(pts + 0.5 * comments, 600)
                signals.append(
                    make_signal(
                        source=key,
                        family=family,
                        title=title,
                        url=link,
                        ts=ts,
                        engagement=eng,
                        weight=1.00,
                        metric_label=f"{pts} pts · {comments} cmt",
                        metrics={"points": pts, "comments": comments, "hn_id": oid},
                        extra_urls=[f"https://news.ycombinator.com/item?id={oid}"],
                        source_id=oid,
                    )
                )

        elif stype == "lobsters":
            data, _ = http_get(spec["url"], timeout=timeout)
            rows = json.loads(data.decode("utf-8"))
            raw_total = len(rows)
            for r in rows:
                title = r.get("title") or ""
                link = r.get("url") or r.get("comments_url") or ""
                ts = parse_iso(r.get("created_at")) or now
                if ts < cutoff:
                    continue
                score = int(r.get("score") or 0)
                comments = int(r.get("comment_count") or 0)
                eng = log_score(score + 0.5 * comments, 80)
                signals.append(
                    make_signal(
                        source=key,
                        family=family,
                        title=title,
                        url=link,
                        ts=ts,
                        engagement=eng,
                        weight=0.85,
                        metric_label=f"{score} ▲ Lobsters",
                        metrics={"score": score, "comments": comments},
                        extra_urls=[r.get("comments_url") or ""],
                        source_id=str(r.get("short_id") or ""),
                    )
                )

        elif stype == "hf_papers":
            data, _ = http_get(spec["url"], timeout=timeout)
            rows = json.loads(data.decode("utf-8"))
            raw_total = len(rows)
            for row in rows:
                paper = row.get("paper") or {}
                pid = str(paper.get("id") or "")
                title = row.get("title") or paper.get("title") or ""
                if not title or not pid:
                    continue
                ts = parse_iso(row.get("publishedAt") or paper.get("publishedAt")) or now
                # HF Daily Papers features papers curated today even if arXiv submission was 2-3 days prior
                eff_ts = max(ts, now - dt.timedelta(hours=24))
                upvotes = int(paper.get("upvotes") or 0)
                comments = int(row.get("numComments") or 0)
                gh = paper.get("githubRepo") or ""
                proj = paper.get("projectPage") or ""
                summary = paper.get("ai_summary") or row.get("summary") or ""
                url = f"https://huggingface.co/papers/{pid}"
                eng = log_score(upvotes + 2 * comments, 120)
                signals.append(
                    make_signal(
                        source=key,
                        family=family,
                        title=title,
                        url=url,
                        ts=eff_ts,
                        engagement=eng,
                        weight=1.00,
                        metric_label=f"{upvotes} ▲ HF Paper",
                        metrics={"upvotes": upvotes, "comments": comments, "arxiv_id": pid, "github_repo": gh},
                        snippet=summary,
                        extra_urls=[f"https://arxiv.org/abs/{pid}", gh, proj],
                        explicit_ids=[f"arxiv:{pid}"],
                        source_id=pid,
                    )
                )

        elif stype == "hf_models":
            data, _ = http_get(spec["url"], timeout=timeout)
            rows = json.loads(data.decode("utf-8"))
            raw_total = len(rows)
            for idx, r in enumerate(rows):
                mid = str(r.get("id") or "")
                if not mid or "/" not in mid:
                    continue
                tscore = float(r.get("trendingScore") or 0)
                likes = int(r.get("likes") or 0)
                downloads = int(r.get("downloads") or 0)
                last_mod = parse_iso(r.get("lastModified") or r.get("createdAt")) or now
                if tscore < 12 and idx >= 20:
                    continue
                if (now - last_mod).total_seconds() > 21 * 86400 and tscore < 25:
                    continue
                eff_ts = max(last_mod, now - dt.timedelta(hours=24))
                metric = tscore if tscore > 0 else likes * 0.4
                eng = log_score(metric, 150)
                ptag = r.get("pipeline_tag") or ""
                lib = r.get("library_name") or ""
                snip = " · ".join(x for x in [ptag, lib, f"{downloads:,} dl" if downloads else ""] if x)
                signals.append(
                    make_signal(
                        source=key,
                        family=family,
                        title=f"HF Model: {mid}",
                        url=f"https://huggingface.co/{mid}",
                        ts=eff_ts,
                        engagement=eng,
                        weight=0.95,
                        metric_label=f"♥ {likes} · trend {int(round(tscore))}",
                        metrics={"trendingScore": tscore, "likes": likes, "downloads": downloads, "pipeline_tag": ptag},
                        snippet=snip,
                        explicit_ids=[f"hf:{mid}"],
                        source_id=mid,
                    )
                )

        elif stype == "hf_trending":
            data, _ = http_get(spec["url"], timeout=timeout)
            payload = json.loads(data.decode("utf-8"))
            rows = payload.get("recentlyTrending", [])
            raw_total = len(rows)
            for r in rows:
                rtype = r.get("repoType") or "model"
                rdata = r.get("repoData") or {}
                rid = str(rdata.get("id") or "")
                if not rid:
                    continue
                likes = int(rdata.get("likes") or 0)
                downloads = int(rdata.get("downloads") or 0)
                last_mod = parse_iso(rdata.get("lastModified")) or now
                eff_ts = max(last_mod, now - dt.timedelta(hours=24))
                prefix = "datasets/" if rtype == "dataset" else ("spaces/" if rtype == "space" else "")
                url = f"https://huggingface.co/{prefix}{rid}"
                eng = log_score(likes * 0.45, 150)
                signals.append(
                    make_signal(
                        source=key,
                        family=family,
                        title=f"HF {rtype.title()}: {rid}",
                        url=url,
                        ts=eff_ts,
                        engagement=eng,
                        weight=0.92,
                        metric_label=f"♥ {likes} · {rtype}",
                        metrics={"likes": likes, "downloads": downloads, "repo_type": rtype},
                        snippet=f"Trending HuggingFace {rtype} ({rid})",
                        explicit_ids=[f"hf:{rid}"] if "/" in rid else [],
                        source_id=f"{rtype}:{rid}",
                    )
                )

        elif stype == "github_search":
            d48 = (now - dt.timedelta(hours=48)).strftime("%Y-%m-%d")
            d14 = (now - dt.timedelta(days=14)).strftime("%Y-%m-%d")
            queries = [
                (
                    f"https://api.github.com/search/repositories?q=(topic:ai+OR+topic:llm+OR+topic:ai-agents+OR+topic:mcp)+pushed:>{d48}+stars:>100&sort=stars&order=desc&per_page=25",
                    "active",
                ),
                (
                    f"https://api.github.com/search/repositories?q=(llm+OR+agent+OR+inference+OR+diffusion+OR+vlm)+created:>{d14}+stars:>40&sort=stars&order=desc&per_page=25",
                    "breakout",
                ),
            ]
            seen_repos: set[str] = set()
            gh_headers = {"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT}
            for q_url, mode in queries:
                try:
                    data, _ = http_get(q_url, timeout=timeout, headers=gh_headers)
                    payload = json.loads(data.decode("utf-8"))
                    items = payload.get("items", [])
                    raw_total += len(items)
                    for item in items:
                        full_name = str(item.get("full_name") or "")
                        if not full_name or full_name.lower() in seen_repos:
                            continue
                        if full_name.lower().split("/")[-1].startswith("awesome-"):
                            continue
                        desc = item.get("description") or ""
                        if NOISE_RE.search(f"{full_name} {desc}"):
                            continue
                        seen_repos.add(full_name.lower())
                        stars = int(item.get("stargazers_count") or 0)
                        created_at = parse_iso(item.get("created_at")) or now
                        pushed_at = parse_iso(item.get("pushed_at")) or now
                        age_days = max(1.0, (now - created_at).total_seconds() / 86400.0)
                        if mode == "breakout":
                            spd = stars / age_days
                            if spd < 12:
                                continue
                            eng = log_score(spd, 250)
                            mlabel = f"{stars:,} ★ ({int(round(spd))}/d)"
                        else:
                            eng = log_score(min(stars, 5000) / 10.0, 250)
                            mlabel = f"{stars:,} ★ · {item.get('language') or 'code'}"
                        signals.append(
                            make_signal(
                                source=key,
                                family=family,
                                title=f"{full_name}: {desc[:110]}" if desc else full_name,
                                url=item.get("html_url") or f"https://github.com/{full_name}",
                                ts=pushed_at if mode == "active" else max(created_at, now - dt.timedelta(hours=24)),
                                engagement=eng,
                                weight=0.90,
                                metric_label=mlabel,
                                metrics={
                                    "stars": stars,
                                    "forks": int(item.get("forks_count") or 0),
                                    "language": item.get("language") or "",
                                    "mode": mode,
                                    "full_name": full_name,
                                },
                                snippet=desc,
                                explicit_ids=[f"gh:{full_name.lower()}"],
                                source_id=full_name.lower(),
                            )
                        )
                except urllib.error.HTTPError as e:
                    if e.code == 403 and signals:
                        status = "degraded"
                        detail = "GitHub secondary query rate-limited"
                        break
                    raise

        elif stype == "arxiv_rss":
            items: list[dict[str, Any]] = []
            try:
                data, _ = http_get(spec["url"], timeout=timeout)
                items = parse_feed_xml(data)
            except Exception:
                items = []
            used_fallback = False
            if not items and spec.get("fallback_url"):
                data, _ = http_get(spec["fallback_url"], timeout=timeout)
                items = parse_feed_xml(data)
                used_fallback = True
            raw_total = len(items)
            arx_cutoff = now - dt.timedelta(hours=72 if used_fallback else window_hours)
            if used_fallback:
                status = "degraded"
                detail = "weekend/empty RSS fallback to arXiv API (72h)"
            for it in items[:50]:
                ts = parse_rss_date(it.get("date")) or now
                if ts < arx_cutoff:
                    continue
                link = it["url"]
                m = ARXIV_ID_RE.search(link)
                aid = m.group(1) if m else ""
                signals.append(
                    make_signal(
                        source=key,
                        family=family,
                        title=it["title"],
                        url=f"https://arxiv.org/abs/{aid}" if aid else link,
                        ts=ts,
                        engagement=22.0,
                        weight=0.65,
                        metric_label="arXiv preprint",
                        metrics={"arxiv_id": aid},
                        snippet=it.get("snippet", ""),
                        explicit_ids=[f"arxiv:{aid}"] if aid else [],
                        source_id=aid or link,
                    )
                )

        elif stype == "reddit":
            # Single-shot attempt with soft-block detection, zero retries
            data, ctype = http_get(
                spec["url"],
                timeout=timeout,
                headers={"User-Agent": REDDIT_USER_AGENT},
                allow_retry=False,
            )
            head = data[:256].lstrip().lower()
            if (
                head.startswith(b"<!doctype html")
                or head.startswith(b"<html")
                or not any(tok in ctype.lower() for tok in ("xml", "atom", "rss", "json"))
            ):
                raise RuntimeError("reddit HTML soft-block (covered by web search)")
            items = parse_feed_xml(data)
            raw_total = len(items)
            for idx, it in enumerate(items):
                ts = parse_rss_date(it.get("date")) or now
                if ts < cutoff:
                    continue
                rank_eng = max(25.0, 58.0 - idx * 1.8)
                signals.append(
                    make_signal(
                        source=key,
                        family=family,
                        title=it["title"],
                        url=it["url"],
                        ts=ts,
                        engagement=rank_eng,
                        weight=0.85,
                        metric_label=f"Reddit #{idx + 1}",
                        metrics={"rank": idx + 1},
                        snippet=it.get("snippet", ""),
                        source_id=it["url"],
                    )
                )

        elif stype == "rss":
            data, _ = http_get(spec["url"], timeout=timeout)
            items = parse_feed_xml(data)
            raw_total = len(items)
            tier = int(spec.get("tier", 2))
            if family == "lab" and tier == 1:
                base_eng, weight = 58.0, 1.05
            elif family == "press" and tier == 1:
                base_eng, weight = 52.0, 0.95
            else:
                base_eng, weight = 42.0, 0.80
            label = spec.get("label") or key
            for it in items:
                ts = parse_rss_date(it.get("date"))
                if ts is None:
                    # Skip undated entries in RSS feeds to avoid stale backfill
                    continue
                if ts < cutoff:
                    continue
                if spec.get("filter_ai") and not is_ai_relevant(it["title"], it["url"], it.get("snippet", "")):
                    continue
                signals.append(
                    make_signal(
                        source=key,
                        family=family,
                        title=it["title"],
                        url=it["url"],
                        ts=ts,
                        engagement=base_eng,
                        weight=weight,
                        metric_label=label,
                        metrics={"tier": tier, "publisher": label},
                        snippet=it.get("snippet", ""),
                        source_id=it["url"],
                    )
                )
        else:
            status = "unavailable"
            detail = f"unknown source type: {stype}"

    except urllib.error.HTTPError as e:
        status = "unavailable"
        detail = f"HTTP {e.code}"
    except Exception as e:
        status = "unavailable"
        detail = str(e)[:120]

    dur_ms = int((time.monotonic() - t0) * 1000)
    log_row = {
        "source": key,
        "family": family,
        "optional": optional,
        "status": status,
        "count": len(signals),
        "raw_total": raw_total,
        "duration_ms": dur_ms,
        "detail": detail,
    }
    return log_row, signals


class UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def cluster_and_score(
    signals: list[dict[str, Any]],
    now: dt.datetime,
    history: dict[str, Any] | None = None,
    max_clusters: int = 70,
) -> list[dict[str, Any]]:
    """3-layer deterministic deduplication and recalibrated heat + velocity scoring."""
    if not signals:
        return []

    # Dedupe identical (source, signal_id) first (collapse hn_top+hn_recent and hf_models+hf_trending)
    by_unique: dict[tuple[str, str], dict[str, Any]] = {}
    for sig in signals:
        hn_id = (sig.get("metrics") or {}).get("hn_id")
        if hn_id:
            ukey = ("hn", str(hn_id))
        elif sig["source"] in ("hf_models", "hf_trending"):
            hf_keys = [k for k in (sig.get("entity_keys") or []) if k.startswith("hf:")]
            ukey = ("hf_catalog", hf_keys[0]) if hf_keys else (sig["source"], sig["signal_id"])
        else:
            ukey = (sig["source"], sig["signal_id"])
        prev = by_unique.get(ukey)
        if prev is None or sig["weighted_score"] > prev["weighted_score"]:
            by_unique[ukey] = sig
    deduped = list(by_unique.values())

    n = len(deduped)
    uf = UnionFind(n)

    # Layer 1: Exact canonical entity keys (arxiv:, gh:, hf:)
    entity_index: dict[str, int] = {}
    for i, sig in enumerate(deduped):
        for ek in sig.get("entity_keys") or []:
            if ek in entity_index:
                uf.union(i, entity_index[ek])
            else:
                entity_index[ek] = i

    # Layer 2: Exact canonical URL match
    url_index: dict[str, int] = {}
    for i, sig in enumerate(deduped):
        cu = sig.get("canonical_url") or ""
        if cu:
            if cu in url_index:
                uf.union(i, url_index[cu])
            else:
                url_index[cu] = i

    # Layer 3: Conservative fuzzy title merge (only comparing across different roots)
    title_meta = [normalize_title_tokens(s["title"]) for s in deduped]
    for i in range(n):
        norm_i, sig_i, spec_i = title_meta[i]
        if len(spec_i) < 2:
            continue
        for j in range(i + 1, n):
            if uf.find(i) == uf.find(j):
                continue
            norm_j, sig_j, spec_j = title_meta[j]
            if len(spec_j) < 2:
                continue
            shared_spec = spec_i & spec_j
            if not shared_spec:
                continue
            union_sig = sig_i | sig_j
            jaccard = len(sig_i & sig_j) / len(union_sig) if union_sig else 0.0
            if jaccard >= 0.60 and len(shared_spec) >= 3:
                uf.union(i, j)
                continue
            if len(shared_spec) >= 2 and difflib.SequenceMatcher(None, norm_i, norm_j).ratio() >= 0.80:
                uf.union(i, j)

    groups: dict[int, list[dict[str, Any]]] = {}
    for i, sig in enumerate(deduped):
        groups.setdefault(uf.find(i), []).append(sig)

    hist_trends = (history or {}).get("trends") or {}
    clusters: list[dict[str, Any]] = []
    for members in groups.values():
        members.sort(key=lambda s: (-s["weighted_score"], s["source"], s["signal_id"]))
        scores = [m["weighted_score"] for m in members]
        base = min(100.0, scores[0] + 0.25 * sum(scores[1:3]))

        timestamps = [parse_iso(m["ts"]) or now for m in members]
        newest = max(timestamps)
        oldest = min(timestamps)
        min_age_h = max(0.25, (now - newest).total_seconds() / 3600.0)

        decay = 0.55 + 0.45 * math.exp(-math.log(2) * min(min_age_h, 48.0) / 20.0)
        families = sorted({m["family"] for m in members})
        confirm_bonus = CONFIRM_BONUS[min(5, len(families))]
        raw_heat = int(round(min(100.0, base * decay + confirm_bonus)))

        # Pick canonical title & primary URL (prefer lab/press/hn/hf_papers over raw "HF Model:" prefix)
        lead = members[0]
        for m in members:
            if m["family"] in ("lab", "press", "community") and not m["title"].startswith("HF "):
                lead = m
                break

        entity_keys = sorted({ek for m in members for ek in (m.get("entity_keys") or [])})
        cid_seed = entity_keys[0] if entity_keys else (lead.get("canonical_url") or lead["title"].lower())
        cid = "c_" + hashlib.sha1(cid_seed.encode("utf-8")).hexdigest()[:8]

        # Optional history heat delta for Day 2+
        heat_delta = 0.0
        prev_rec = hist_trends.get(cid)
        if isinstance(prev_rec, dict) and isinstance(prev_rec.get("heat"), (int, float)):
            heat_delta = float(raw_heat) - float(prev_rec["heat"])

        freshness = 100.0 * math.exp(-math.log(2) * min(min_age_h, 48.0) / 14.0)
        burst_rate = 100.0 * min(1.0, (raw_heat / max(min_age_h, 2.0)) / 18.0)
        delta_boost = max(-15.0, min(25.0, heat_delta * 1.5)) if prev_rec else 0.0
        raw_velocity = int(
            round(
                max(
                    5.0,
                    min(
                        100.0,
                        0.45 * freshness + 0.40 * burst_rate + 0.15 * confirm_bonus * 2.5 + delta_boost,
                    ),
                )
            )
        )

        sources_set = {m["source"] for m in members}
        suggested_cat = guess_category(lead["title"], lead["url"], lead.get("snippet", ""), sources_set)

        clusters.append(
            {
                "cluster_id": cid,
                "raw_heat": raw_heat,
                "raw_velocity": raw_velocity,
                "canonical_title": lead["title"],
                "primary_url": lead["url"],
                "entity_keys": entity_keys,
                "families": families,
                "family_count": len(families),
                "signal_count": len(members),
                "newest_ts": format_iso_utc(newest),
                "oldest_ts": format_iso_utc(oldest),
                "min_age_h": round(min_age_h, 1),
                "suggested_category": suggested_cat,
                "signals": members[:8],
            }
        )

    clusters.sort(key=lambda c: (-c["raw_heat"], -c["family_count"], -c["raw_velocity"], c["cluster_id"]))
    if len(clusters) <= max_clusters:
        return clusters
    # Balanced top selection: guarantee representation from every family AND key builders sources (gh_repos, hf_papers)
    selected: list[dict[str, Any]] = []
    seen_cids: set[str] = set()
    for src in ("gh_repos", "hf_papers", "hf_models"):
        hits = [c for c in clusters if any(s["source"] == src for s in c["signals"]) and c["cluster_id"] not in seen_cids][:8]
        for c in hits:
            selected.append(c)
            seen_cids.add(c["cluster_id"])
    for fam in ("lab", "community", "press", "research", "code"):
        fam_hits = [c for c in clusters if fam in c["families"] and c["cluster_id"] not in seen_cids][:8]
        for c in fam_hits:
            selected.append(c)
            seen_cids.add(c["cluster_id"])
    for c in clusters:
        if len(selected) >= max_clusters:
            break
        if c["cluster_id"] not in seen_cids:
            selected.append(c)
            seen_cids.add(c["cluster_id"])
    selected.sort(key=lambda c: (-c["raw_heat"], -c["family_count"], -c["raw_velocity"], c["cluster_id"]))
    return selected[:max_clusters]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch live AI trends signals into a new run directory.")
    parser.add_argument("--run-dir", help="Explicit output run directory (optional).")
    args = parser.parse_args(argv)

    cfg = load_config()
    tz_name = cfg.get("timezone", "Europe/Madrid")
    window_hours = int(cfg.get("window_hours", 48))
    timeout = int(cfg.get("fetch_timeout_sec", 10))
    max_workers = int(cfg.get("max_workers", 8))
    max_clusters = int(cfg.get("max_clusters", 70))
    min_ok = int(cfg.get("min_ok_sources", 3))
    min_signals = int(cfg.get("min_signals", 15))

    now = now_utc()
    loc = local_now(tz_name)
    run_dir = Path(args.run_dir).expanduser() if args.run_dir else make_run_dir(tz_name, loc)
    run_dir.mkdir(parents=True, exist_ok=True)

    sources_cfg = cfg.get("sources", {})
    log_rows: list[dict[str, Any]] = []
    all_signals: list[dict[str, Any]] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {
            pool.submit(fetch_source, k, spec, now, window_hours, timeout): k
            for k, spec in sources_cfg.items()
        }
        for fut in concurrent.futures.as_completed(futs):
            row, sigs = fut.result()
            log_rows.append(row)
            all_signals.extend(sigs)

    # Sort log rows deterministically by config order
    order = {k: i for i, k in enumerate(sources_cfg.keys())}
    log_rows.sort(key=lambda r: order.get(r["source"], 999))

    history = load_history()
    clusters = cluster_and_score(all_signals, now, history=history, max_clusters=max_clusters)

    ok_count = sum(1 for r in log_rows if r["status"] == "ok")
    degraded_count = sum(1 for r in log_rows if r["status"] == "degraded")
    unavail_rows = [r for r in log_rows if r["status"] == "unavailable"]
    non_opt_bad = [r for r in log_rows if not r["optional"] and r["status"] != "ok"]

    fetch_log = {
        "today": loc.strftime("%Y-%m-%d"),
        "tz": tz_name,
        "generated_at": format_iso_utc(now),
        "window_hours": window_hours,
        "window_start": format_iso_utc(now - dt.timedelta(hours=window_hours)),
        "summary": {
            "ok": ok_count,
            "degraded": degraded_count,
            "unavailable": len(unavail_rows),
            "unavailable_names": [r["source"] for r in unavail_rows],
            "total_raw_signals": len(all_signals),
            "total_clusters": len(clusters),
        },
        "sources": log_rows,
    }
    write_json(run_dir / "fetch-log.json", fetch_log)

    raw_signals_doc = {
        "schema_version": "1.0",
        "today": loc.strftime("%Y-%m-%d"),
        "generated_at": format_iso_utc(now),
        "window_hours": window_hours,
        "summary": fetch_log["summary"],
        "clusters": clusters,
    }
    write_json(run_dir / "raw_signals.json", raw_signals_doc)

    print(f"RUN_DIR={run_dir}")
    for r in log_rows:
        tag = r["status"].upper().ljust(11)
        opt = " (opt)" if r["optional"] else ""
        det = f" — {r['detail']}" if r["detail"] else ""
        print(f"  {tag} {r['source']:<20} [{r['family']:<9}] count={r['count']:<3} ({r['duration_ms']}ms){opt}{det}")
    print(
        f"SUMMARY: ok={ok_count} degraded={degraded_count} unavailable={len(unavail_rows)} "
        f"raw_signals={len(all_signals)} clusters={len(clusters)}"
    )

    if ok_count + degraded_count < min_ok or len(all_signals) < min_signals:
        print("ABORT: insufficient live signals collected", file=sys.stderr)
        return 1
    if non_opt_bad or degraded_count > 0 or unavail_rows:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
