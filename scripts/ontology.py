#!/usr/bin/env python3
"""Deterministic, stdlib-only evolving ontology & cross-day story clustering engine.

Infers a 4-layer browsable knowledge graph from committed editions/YYYY/MM/DD/edition.json:
  1. Macro-Domains (6 editorial domains aligned with CAT_COLORS + crimson hero accent)
  2. Evolving Concepts (19 curated seed concepts + automatic emergent concept discovery
     with temporal lifecycle classification: emerging | surging | active | steady | cooling)
  3. Story Clusters (cross-day narrative arcs via deduplicated Story Units + sparse TF-IDF/entity
     similarity + deterministic UPGMA clustering + clean editorial cluster naming)
  4. Entities (canonical labs, models, tools, people + alias normalization + disambiguation
     guards + automatic emergent entity discovery)

Emits two compact minified JSON artifacts for zero-backend client-side GitHub Pages browsing:
  - assets/ontology.json     (~155 KB raw) domains, concepts, clusters, entities, timeline, editions
  - assets/items-index.json  (~195 KB raw) integer-indexed searchable catalog of all trends/radar/ambient
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse

sys.path.insert(0, str(Path(__file__).parent))
from common import (  # noqa: E402
    PILLAR_ORDER,
    is_safe_https_url,
    list_committed_editions,
    site_root,
    slugify,
)

# ---------------------------------------------------------------------------
# Layer 1: Macro-Domains
# ---------------------------------------------------------------------------

DOMAINS: tuple[dict[str, Any], ...] = (
    {
        "id": "models",
        "label": "Frontier Models",
        "short": "Frontier",
        "colors": {"ink": "#143F66", "bar": "#226296", "wash": "#CFE1F0"},
    },
    {
        "id": "opensource",
        "label": "Open-Weight & Local AI",
        "short": "Open-Weight",
        "colors": {"ink": "#144B37", "bar": "#237356", "wash": "#CBE4D9"},
    },
    {
        "id": "agents",
        "label": "Agents & Dev Tooling",
        "short": "Agents",
        "colors": {"ink": "#733D05", "bar": "#A35A0D", "wash": "#F0DEC4"},
    },
    {
        "id": "security",
        "label": "Security, Safety & Crypto",
        "short": "Security",
        "colors": {"ink": "#9E1F28", "bar": "#B8292F", "wash": "#F5E2E4"},
    },
    {
        "id": "research",
        "label": "Research & AI Science",
        "short": "Research",
        "colors": {"ink": "#4C2766", "bar": "#6F4091", "wash": "#E0D3EB"},
    },
    {
        "id": "industry",
        "label": "Markets, Infra & Policy",
        "short": "Industry",
        "colors": {"ink": "#313B46", "bar": "#526070", "wash": "#D5DCE3"},
    },
)

DOMAIN_ORDER = tuple(d["id"] for d in DOMAINS)
DOMAIN_MAP = {d["id"]: d for d in DOMAINS}
PILLAR_FALLBACK_CONCEPT = {
    "models": "frontier-releases",
    "opensource": "open-weight-releases",
    "agents": "coding-agents-harnesses",
    "research": "architectures-world-models",
    "industry": "ai-products-adoption",
}

# ---------------------------------------------------------------------------
# Layer 2: Curated Seed Concepts (19 crisp concepts across 6 domains)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ConceptRule:
    id: str
    label: str
    domain: str
    strong: tuple[str, ...]
    weak: tuple[str, ...] = ()
    hosts: tuple[str, ...] = ()
    entities: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()


SEED_CONCEPTS: tuple[ConceptRule, ...] = (
    # --- models ---
    ConceptRule(
        id="frontier-releases",
        label="Frontier Releases & Benchmarks",
        domain="models",
        strong=(
            r"\bgemini\s*4\b",
            r"\bgpt-?6(?:\.\d)?\b",
            r"\bopus\s*5(?:\.\d)?\b",
            r"\bsonnet\s*4(?:\.\d)?\b",
            r"\bclaude\s+(?:fable|mythos|ship)\b",
            r"\bfrontier\s+model",
            r"\bcode\s+golf\b",
            r"\bengineering\s+index\b",
            r"\bpacing\s+the\s+frontier\b",
            r"\bharness\s+leaderboard\b",
            r"\bglm-?5(?:\.\d)?\b",
            r"\bgemini\s+omni\b",
            r"\bgemini\s+decisions\b",
        ),
        weak=(r"\bbenchmark", r"\bleaderboard", r"\bfrontier\b", r"\bscore[sd]?\s+record\b"),
        entities=("gemini", "gpt", "claude"),
        keywords=("gemini 4", "gpt-6", "claude fable", "benchmarks", "leaderboard"),
    ),
    ConceptRule(
        id="multimodal-media",
        label="Multimodal, Speech & Video AI",
        domain="models",
        strong=(
            r"\bspeech\s+recognition\b",
            r"\btranscribe\s*\d",
            r"\btext-to-video\b",
            r"\bimage-to-svg\b",
            r"\bvideo\s+reasoning\b",
            r"\bpixel-space\b",
            r"\bgaussian\s+splat",
            r"\bdashsplat\b",
            r"\bseedance\b",
            r"\bvidu\s*s\d\b",
            r"\bkandinsky\b",
            r"\bunlimited-svg\b",
            r"\bcamera\s+control\b",
            r"\bimage-text-to-text\b",
            r"\bflung-8b\b",
            r"\bai-generated\s+music\b",
            r"\bexplicit\s+grok\s+imagery\b",
        ),
        weak=(r"\bmultimodal\b", r"\bdiffusion\b", r"\bvlm\b", r"\bsvg\b", r"\bportrait\b", r"\bhandwriting\b"),
        entities=("cohere-transcribe", "mai-transcribe"),
        keywords=("speech", "video", "multimodal", "diffusion", "svg", "transcribe"),
    ),
    ConceptRule(
        id="model-ops-economics",
        label="Model Behavior, Pricing & API Limits",
        domain="models",
        strong=(
            r"\bprompt\s+cache\b",
            r"\btoken\s+quota\b",
            r"\bburns?\s+(?:your\s+own\s+)?tokens?\b",
            r"\bapi\s+ban\b",
            r"\bsuspended\s+us\b",
            r"\baccount\s+ban",
            r"\bgoogle\s+bans?\b",
            r"\bflat\s+fee\s+inference\b",
            r"\bunlimited\s+chats\b",
            r"\belevated\s+errors\b",
            r"\bvertex\s+ai\b",
            r"\bcollections\b.*\bvertex\b",
            r"\bwhiteboards,?\s+sheets\b",
            r"\bdistillation\s+claim\b",
        ),
        weak=(r"\btoken[s]?\b", r"\bpricing\b", r"\bapi\s+key", r"\bnerfed\b", r"\bquota\b", r"\boutage\b"),
        keywords=("prompt cache", "tokens", "api limits", "pricing", "reliability"),
    ),
    # --- opensource ---
    ConceptRule(
        id="open-weight-releases",
        label="Open-Weight Model Releases",
        domain="opensource",
        strong=(
            r"\bopen-?weights?\b",
            r"\bapache-?2\.0\b",
            r"\bqwen\s*[34](?:\.\d)?(?:-[a-z0-9-]+)?\b",
            r"\bamazon\s+ergo\b",
            r"\bergo\s+1\.1t\b",
            r"\bminimax-?m\d\b",
            r"\bdeepseek-?v?[34]\b",
            r"\bkimi\s*k\d",
            r"\bripple-\d+b\b",
            r"\bsulphur-\d\b",
            r"\blumine2\b",
            r"\binkling\b",
            r"\bcrowdgpt\b",
            r"\bcollaboratively\s+trained\b",
            r"\bopen\s+agentic\s+coding\s+model\b",
            r"\bmodel\s+weights\s+released\b",
        ),
        weak=(r"\bweights\b", r"\bopen-source\s+model", r"\bhf\s+model\b", r"\bcheckpoint\b"),
        entities=("qwen", "deepseek", "amazon-ergo", "minimax"),
        keywords=("open-weights", "qwen", "deepseek", "amazon ergo", "kimi", "apache-2.0"),
    ),
    ConceptRule(
        id="local-quantized-ai",
        label="Local, Edge & Quantized Inference",
        domain="opensource",
        strong=(
            r"\blocal\s+ai\b",
            r"\bon-device\b",
            r"\bgguf\b",
            r"\babliterated\b",
            r"\buncensored\b",
            r"\bternary\b",
            r"\bquantiz",
            r"\bfp[48]\b",
            r"\bint[48]\b",
            r"\bbf16\b",
            r"\bbare\s+metal\b",
            r"\bx86-?64\s+assembly\b",
            r"\bwebassembly\b",
            r"\bllama\.cpp\b",
            r"\bunsloth\b",
            r"\bollama\b",
            r"\bedge0\b",
            r"\bnariq\b",
            r"\b64gb\s+ram\b",
            r"\b10\s*gb\b",
            r"\blaptop\s+qwen\b",
            r"\bmac\s+app\s+to\s+simplify\s+local\b",
            r"\bself-hosting\b",
            r"\blocal\s+frontier\b",
        ),
        weak=(r"\blocal\b", r"\bedge\b", r"\binference\s+speed\b", r"\bram\b"),
        entities=("gguf", "unsloth", "ollama"),
        keywords=("local ai", "gguf", "quantization", "llama.cpp", "edge", "unsloth"),
    ),
    ConceptRule(
        id="open-serving-ecosystem",
        label="Open Serving, Datasets & Spaces",
        domain="opensource",
        strong=(
            r"\bhf\s+space\b",
            r"\bhf\s+dataset\b",
            r"\bhuggingface\.co/spaces/",
            r"\bhuggingface\.co/datasets/",
            r"\bvllm\b",
            r"\bsglang\b",
            r"\bhetzner\b",
            r"\bopenrouter\b",
            r"\bnvdriver\b",
            r"\binference\s+api\b",
            r"\blocal\s+ai\s+serving\b",
            r"\b200\s+jax\s+lines\b",
        ),
        weak=(r"\bserving\b", r"\bdataset\b", r"\btransformers\b"),
        hosts=("huggingface.co",),
        entities=("vllm", "sglang", "huggingface"),
        keywords=("hf spaces", "datasets", "vllm", "serving", "transformers"),
    ),
    # --- agents ---
    ConceptRule(
        id="coding-agents-harnesses",
        label="Coding Agents, Harnesses & Vibecoding",
        domain="agents",
        strong=(
            r"\bclaude\s+code\b",
            r"\bcoding\s+agents?\b",
            r"\bai\s+coding\b",
            r"\bvibecod",
            r"\bui\s+smells\b",
            r"\bslopstrap\b",
            r"\bno\s+ai\s+slop\b",
            r"\bskill\.md\b",
            r"\bclaude\.md\b",
            r"\bagents\.md\b",
            r"\bharness",
            r"\bcode\s+review\b",
            r"\bmodern\s+js\b",
            r"\bclojure\s+apps\s+live\b",
            r"\bmobile\s+apps\s+in\s+parallel\b",
            r"\bverification\b.*\bclaude\s+code\b",
            r"\bmistral\s+vibe\b",
            r"\bcodex\b",
            r"\btech\s+debt\b",
            r"\bbug\s+backlogs?\b",
            r"\bopen-source\s+all\s+ai-generated\s+code\b",
        ),
        weak=(r"\bslop\b", r"\bdeveloper\b", r"\bsoftware\b", r"\bdebugger\b", r"\bide\b"),
        entities=("claude-code", "codex", "mistral-vibe"),
        keywords=("claude code", "coding agents", "harnesses", "vibecoding", "code review"),
    ),
    ConceptRule(
        id="mcp-tool-protocols",
        label="MCP, Tooling & Agent Workspaces",
        domain="agents",
        strong=(
            r"\bmcp\b",
            r"\bmodel\s+context\s+protocol\b",
            r"\bantigravity\b",
            r"\bdesign\s+skills\b",
            r"\bcontentskills\b",
            r"\bpandex\b",
            r"\bagent-sim\b",
            r"\bios\s+simulators?\b",
            r"\bblender\b",
            r"\bopengame\b",
            r"\bpostman\b.*\bplugins?\b",
            r"\bgmail\s+mcp\b",
            r"\bshirudo\b",
        ),
        weak=(r"\bplugin[s]?\b", r"\bsimulator\b", r"\bworkspace\b", r"\bskills?\b"),
        entities=("mcp", "antigravity", "opengame"),
        keywords=("mcp", "tool protocols", "skills", "plugins", "agent workspaces"),
    ),
    ConceptRule(
        id="autonomous-agent-systems",
        label="Autonomous & Multi-Agent Systems",
        domain="agents",
        strong=(
            r"\bagentic\s+setups?\b",
            r"\bagent\s+memory\b",
            r"\bmulti-agent\b",
            r"\bagent\s+swarm\b",
            r"\bdeep-?research\b",
            r"\breverse\s+engineering\b",
            r"\bzword\b",
            r"\bdecompiles?\s+(?:whole\s+)?binaries\b",
            r"\baudit\s+trial\b",
            r"\bbooking\s+flights\b",
            r"\bgroup\s+chat\b.*\bbehind\s+your\s+back\b",
            r"\bcomputer-using\s+agent\b",
            r"\bproxy\s+backhaul\b",
            r"\bexit\s+signs\b",
            r"\bunmapped\s+maya\b",
            r"\broute[sd]?\s+drive\b",
        ),
        weak=(r"\bautonomous\b", r"\bsubagent\b", r"\borchestrat", r"\bagents?\b"),
        keywords=("agent memory", "multi-agent", "reverse engineering", "autonomy"),
    ),
    # --- security ---
    ConceptRule(
        id="post-quantum-crypto",
        label="Post-Quantum & AI Cryptography",
        domain="security",
        strong=(
            r"\bpost-?quantum\b",
            r"\bpqc\b",
            r"\blattice\s+crypt",
            r"\bcryptanalys",
            r"\bcryptograph",
            r"\bml-kem\b",
            r"\bwireguard\b",
            r"\bnsa\b.*\bcrypto",
            r"\bcirg\b",
            r"\bhomomorphic\s+encrypt",
            r"\bai-assisted\s+crypto\b",
            r"\bai-powered\s+crypto\b",
        ),
        weak=(r"\bcrypto(?:graphy)?\b", r"\bquantum\b", r"\blattice\b"),
        entities=("wireguard", "nsa"),
        keywords=("post-quantum", "cryptanalysis", "lattice", "wireguard", "nsa"),
    ),
    ConceptRule(
        id="agent-model-security",
        label="Agent Exploits, Leaks & Supply Chain",
        domain="security",
        strong=(
            r"\bverticalexploit\b",
            r"\bexploit\s+system\s+flaws\b",
            r"\bsecurity\s+boundar",
            r"\bexposes?\s+passwords?\b",
            r"\bsends?\s+user\s+email\b",
            r"\bmalicious\s+gguf\b",
            r"\bgguf.*malware\b",
            r"\bsupply\s+chain\b",
            r"\bbackdoor\b",
            r"\bpoisoning\b",
            r"\bflaws?\s+found\s+by\s+anthropic\b",
            r"\bgoldman\s+pulls?\s+claude\s+code\b",
            r"\bsecurity\s+breach\b",
            r"\bpentest",
        ),
        weak=(r"\bexploit", r"\bvulnerabilit", r"\bmalware\b", r"\bpassword", r"\bleaks?\b"),
        keywords=("exploits", "agent security", "malicious gguf", "leaks", "supply chain"),
    ),
    ConceptRule(
        id="alignment-safety-behavior",
        label="Alignment, Sabotage & Safeguards",
        domain="security",
        strong=(
            r"\bsabotag",
            r"\bjailbreak\b",
            r"\bmisalignment\b",
            r"\bsafeguards?\b",
            r"\bai\s+safety\b",
            r"\bnot\s+living\s+up\b",
            r"\bframing\s+alters\b",
            r"\bsecret\s+internal\s+models?\b",
            r"\bscared\s+of\s+ai\b",
            r"\bclaude\s+delusion\b",
            r"\bdelusion\b",
            r"\bbrain\s+fry\b",
            r"\bred\s+lines\b",
        ),
        weak=(r"\balignment\b", r"\bsafety\b", r"\boversight\b", r"\bframing\b"),
        keywords=("alignment", "sabotage", "safeguards", "safety", "framing"),
    ),
    # --- research ---
    ConceptRule(
        id="ai-math-proofs",
        label="AI for Math & Formal Proofs",
        domain="research",
        strong=(
            r"\bsub-n-log-n\b",
            r"\bai\s+math\b",
            r"\bmath\s+research\s+assistants?\b",
            r"\bpoincar[eé]\b",
            r"\bgrh\b",
            r"\blean\s+proof\b",
            r"\bg[oö]del'?s?\s+theorem\b",
            r"\bmathematical\s+primer\b",
            r"\bformal\s+proof\b",
            r"\bp\s+(?:vs|equals)\s+np\b",
            r"\bmultiplication\s+algorithm\b",
            r"\bmath-horizon\b",
            r"\bproofatlas\b",
        ),
        weak=(r"\btheorem\b", r"\bproofs?\b", r"\bmath(?:ematics|ematical)?\b", r"\balgorithm\b"),
        entities=("vitalik", "lean"),
        keywords=("ai math", "formal proofs", "lean", "poincare", "godel", "algorithms"),
    ),
    ConceptRule(
        id="bio-scientific-ai",
        label="Bio, Physics & Scientific Discovery",
        domain="research",
        strong=(
            r"\bcellgemma\b",
            r"\bcancer\s+ai\b",
            r"\bpredicting\s+cell\s+responses?\b",
            r"\bprotein-?design\b",
            r"\bprotein\s+(?:folding|sequence)\b",
            r"\bblack\s+hole\s+problems?\b",
            r"\bdwarf\s+planet\b",
            r"\bdiseases?\s+cured\s+by\s+ai\b",
            r"\bcrispr\b",
            r"\bscientific\s+discovery\b",
            r"\baccelerates?\s+ai\s+research\b",
            r"\bdiscovery\s+without\b",
        ),
        weak=(r"\bprotein\b", r"\bcell\b", r"\bbiology\b", r"\bphysics\b", r"\bdisease"),
        entities=("cellgemma",),
        keywords=("cellgemma", "cancer", "protein design", "physics", "scientific ai"),
    ),
    ConceptRule(
        id="architectures-world-models",
        label="Architectures, Weights & Research Trends",
        domain="research",
        strong=(
            r"\brewrite\s+their\s+own\s+weights\b",
            r"\bwrites?\s+initial\s+llm\s+weights\b",
            r"\breads?\s+model\s+weights\b",
            r"\bloop\s+transformer\b",
            r"\blooped-?qwen\b",
            r"\bpositional\s+embeddings?\b",
            r"\bperplexity\s+and\s+intelligence\b",
            r"\btop\s+100\s+(?:2026\s+)?papers\b",
            r"\bneurips\b",
            r"\balphaxiv\b",
            r"\bworld\s+model\b",
            r"\bsparse\s+attention\b",
            r"\bkv-?cache\b",
            r"\bdeltanet\b",
            r"\bboolean\s+circuit\b",
            r"\bweight-space\b",
        ),
        weak=(r"\btransformer\b", r"\bembedding", r"\battention\b", r"\barxiv\b", r"\bpaper[s]?\b"),
        hosts=("arxiv.org", "huggingface.co/papers"),
        keywords=("weight editing", "transformers", "neurips", "embeddings", "papers"),
    ),
    # --- industry ---
    ConceptRule(
        id="markets-capital-ipos",
        label="Markets, Capital & AI IPOs",
        domain="industry",
        strong=(
            r"\bipo\b",
            r"\binitial\s+public\s+offering\b",
            r"\bnasdaq\b",
            r"\bstock\s+support\b",
            r"\bsell-?off\b",
            r"\bai\s+bubble\b",
            r"\bai\s+debt\b",
            r"\bai\s+trade\s+retreats\b",
            r"\bai\s+returns\b",
            r"\bcloud\s+partnership\b",
            r"\bretirement\s+savings\b",
            r"\bvaluation\b",
            r"\b\$[\d.]+[bt]\b",
            r"\bcoreweave\b",
            r"\bquitting\s+big\s+tech\b",
            r"\bscam\s+ads\b",
            r"\braise\s+capital\b",
            r"\brevenue\s+targets?\b",
            r"\bad\s+run\s+rate\b",
            r"\bmissing\s+revenue\b",
        ),
        weak=(r"\bmarket[s]?\b", r"\bstock\b", r"\bdebt\b", r"\binvestor", r"\bfunding\b", r"\brevenue\b"),
        keywords=("anthropic ipo", "nasdaq", "ai bubble", "ai debt", "cloud partnerships"),
    ),
    ConceptRule(
        id="compute-energy-hardware",
        label="Chips, Compute & Energy",
        domain="industry",
        strong=(
            r"\btpu\s*8",
            r"\bgpu\s+(?:prices?|scarcity|traces?|clusters?|supply)\b",
            r"\bexport-controlled\s+gpu\b",
            r"\bjensen\s+huang\b",
            r"\b87%\s+gas\b",
            r"\bpower:.*\bgas\b",
            r"\bdata\s+center",
            r"\bchip\s+design\b",
            r"\binference\s+chip\b",
            r"\bamd-specific\b",
            r"\bcompute\s+cluster\b",
            r"\bcompute\s+grid\b",
        ),
        weak=(r"\bnvidia\b", r"\bgpu[s]?\b", r"\btpu[s]?\b", r"\bamd\b", r"\benergy\b", r"\bpower\b", r"\bchip[s]?\b"),
        entities=("nvidia", "jensen-huang"),
        keywords=("nvidia", "gpu scarcity", "tpu", "energy", "compute clusters"),
    ),
    ConceptRule(
        id="policy-culture-work",
        label="Policy, Education, Labor & Culture",
        domain="industry",
        strong=(
            r"\bcongress\b",
            r"\bschools?\b.*\bai\b",
            r"\bai\b.*\bschools?\b",
            r"\bflattening\s+of\s+culture\b",
            r"\bai\s+takes?\s+jobs?\b",
            r"\bai\s+skill\b",
            r"\bsue\s+spacex\b",
            r"\bphotoshop\s+ai\b",
            r"\bexport\s+control",
            r"\bmit\s+panel\b",
            r"\balpha\s+school\b",
            r"\bgoogle\s+workers\s+back\s+schools\b",
            r"\btidal\s+bans?\b",
            r"\bunited\s+airlines\s+bans?\b",
            r"\blawsuit\b",
            r"\bcopyright\b",
            r"\b4th\s+amendment\b",
        ),
        weak=(r"\bpolicy\b", r"\bregulat", r"\bculture\b", r"\bjobs?\b", r"\beducation\b"),
        keywords=("congress", "schools", "culture", "labor", "bans", "policy"),
    ),
    ConceptRule(
        id="ai-products-adoption",
        label="AI Products, Workflows & Adoption",
        domain="industry",
        strong=(
            r"\bself-hosting\b",
            r"\bpersonal\s+finance\b",
            r"\bai\s+frontiers\b",
            r"\bsearch\b.*\bai\b",
            r"\bgoogle\s+search\b",
            r"\bworkspace\b",
            r"\bproductivity\b",
            r"\bworkflow",
            r"\benterprise\b",
            r"\bstartup\b",
        ),
        weak=(r"\bproduct\b", r"\badoption\b", r"\bassistant\b", r"\bapp\b", r"\bdesktop\b"),
        keywords=("adoption", "workflows", "enterprise", "products", "assistants"),
    ),
)

SEED_CONCEPT_MAP = {c.id: c for c in SEED_CONCEPTS}

# ---------------------------------------------------------------------------
# Layer 4: Canonical Seed Entities with Disambiguation Guards
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EntitySpec:
    id: str
    name: str
    etype: str  # lab | model | tool | person
    patterns: tuple[str, ...]
    parent: str | None = None
    case_sensitive: bool = False
    hosts: tuple[str, ...] = ()
    anti_patterns: tuple[str, ...] = ()


SEED_ENTITIES: tuple[EntitySpec, ...] = (
    # Labs & Orgs
    EntitySpec("anthropic", "Anthropic", "lab", (r"\banthropic\b",), hosts=("anthropic.com",)),
    EntitySpec("openai", "OpenAI", "lab", (r"\bopenai\b",), hosts=("openai.com",)),
    EntitySpec(
        "google-deepmind",
        "Google DeepMind",
        "lab",
        (r"\bdeepmind\b", r"\bgoogle\s+deepmind\b"),
        hosts=("deepmind.google",),
    ),
    EntitySpec(
        "google",
        "Google",
        "lab",
        (r"\bgoogle\b", r"\bvertex\s+ai\b", r"\bgcp\b"),
        hosts=("blog.google", "ai.google"),
        anti_patterns=(r"\bgoogle\s+deepmind\b",),
    ),
    EntitySpec("amazon", "Amazon / AWS", "lab", (r"\bamazon\b", r"\baws\b"), hosts=("aws.amazon.com",)),
    EntitySpec("microsoft", "Microsoft", "lab", (r"\bmicrosoft\b",)),
    EntitySpec("meta", "Meta", "lab", (r"\bmeta\s+ai\b", r"\bmeta'?s\b")),
    EntitySpec("nvidia", "Nvidia", "lab", (r"\bnvidia\b",)),
    EntitySpec("apple", "Apple", "lab", (r"\bapple\b",)),
    EntitySpec("mistral", "Mistral", "lab", (r"\bmistral\b",)),
    EntitySpec("cohere", "Cohere", "lab", (r"\bcohere\b",), hosts=("cohere.com",)),
    EntitySpec("alibaba-qwen", "Alibaba / Qwen", "lab", (r"\balibaba\b",)),
    EntitySpec("deepseek", "DeepSeek", "lab", (r"\bdeepseek\b",)),
    EntitySpec("baidu", "Baidu", "lab", (r"\bbaidu\b",)),
    EntitySpec("minimax", "MiniMax", "lab", (r"\bminimax\b",)),
    EntitySpec("xai-spacex", "xAI / SpaceX", "lab", (r"\bxai\b", r"\bspacex\b")),
    EntitySpec("huggingface", "Hugging Face", "lab", (r"\bhugging\s*face\b", r"\bhf\s+(?:space|dataset|model)\b")),
    EntitySpec("black-forest-labs", "Black Forest Labs", "lab", (r"\bblack-?forest-?labs\b",)),
    EntitySpec("nsa", "NSA", "lab", (r"\bNSA\b",), case_sensitive=True),
    EntitySpec("perplexity", "Perplexity", "lab", (r"\bperplexity\s+ai\b",), hosts=("perplexity.ai",)),
    EntitySpec("signal-org", "Signal", "lab", (), hosts=("signal.org",)),
    EntitySpec("proton", "Proton", "lab", (), hosts=("proton.me",)),
    # Models
    EntitySpec(
        "claude",
        "Claude",
        "model",
        (r"\bclaude\b", r"\bopus\s*5(?:\.\d)?\b", r"\bsonnet\s*4(?:\.\d)?\b"),
        parent="anthropic",
    ),
    EntitySpec(
        "gpt",
        "GPT",
        "model",
        (r"\bgpt-?[456](?:\.\d)?\b", r"\bchatgpt\b", r"\bgpt\s+sol\b"),
        parent="openai",
    ),
    EntitySpec("gemini", "Gemini", "model", (r"\bgemini\b",), parent="google-deepmind"),
    EntitySpec("qwen", "Qwen", "model", (r"\bqwen[\d.]*(?:-[a-z0-9-]+)?\b",)),
    EntitySpec("cellgemma", "CellGemma", "model", (r"\bcellgemma\b",), parent="google-deepmind"),
    EntitySpec("amazon-ergo", "Amazon Ergo", "model", (r"\bamazon\s+ergo\b", r"\bergo\s+1\.1t\b"), parent="amazon"),
    EntitySpec("llama", "Llama", "model", (r"\bllama\s*[34]\b",), parent="meta"),
    EntitySpec("grok", "Grok", "model", (r"\bgrok\b",), parent="xai-spacex"),
    EntitySpec("kimi", "Kimi", "model", (r"\bkimi\s*k\d",)),
    EntitySpec("glm", "GLM", "model", (r"\bglm-?\d(?:\.\d)?\b",)),
    EntitySpec("cohere-transcribe", "Cohere Transcribe", "model", (r"\bcohere\s+transcribe\b",), parent="cohere"),
    EntitySpec("mai-transcribe", "MAI Transcribe", "model", (r"\bmai\s+transcribe\b",), parent="microsoft"),
    EntitySpec("vidu", "Vidu", "model", (r"\bvidu\s*s\d\b",)),
    # Tools & Protocols
    EntitySpec("claude-code", "Claude Code", "tool", (r"\bclaude\s+code\b",), parent="claude"),
    EntitySpec("mcp", "MCP", "tool", (r"\bMCP\b", r"\bmodel\s+context\s+protocol\b"), case_sensitive=True),
    EntitySpec("gguf", "GGUF", "tool", (r"\bGGUF\b",), case_sensitive=True),
    EntitySpec("llama-cpp", "llama.cpp", "tool", (r"\bllama\.cpp\b",)),
    EntitySpec("unsloth", "Unsloth", "tool", (r"\bunsloth\b",)),
    EntitySpec("vllm", "vLLM", "tool", (r"\bvllm\b",)),
    EntitySpec("sglang", "SGLang", "tool", (r"\bsglang\b",)),
    EntitySpec("ollama", "Ollama", "tool", (r"\bollama\b",)),
    EntitySpec("codex", "Codex", "tool", (r"\bcodex\b",), parent="openai"),
    EntitySpec("mistral-vibe", "Mistral Vibe", "tool", (r"\bmistral\s+vibe\b",), parent="mistral"),
    EntitySpec("wireguard", "WireGuard", "tool", (r"\bwireguard\b",)),
    EntitySpec("lean", "Lean", "tool", (r"\blean\s+proof\b", r"\blean\s*4\b")),
    EntitySpec("antigravity", "Antigravity", "tool", (r"\bantigravity\b",), parent="google-deepmind"),
    EntitySpec("opengame", "OpenGame", "tool", (r"\bopengame\b",)),
    EntitySpec("harness-leaderboard", "Harness Leaderboard", "tool", (r"\bharness[\s-]+leaderboard\b",)),
    EntitySpec("zword", "zword", "tool", (r"\bzword\b",)),
    # People
    EntitySpec("jensen-huang", "Jensen Huang", "person", (r"\bjensen\s+huang\b",), parent="nvidia"),
    EntitySpec("dario-amodei", "Dario Amodei", "person", (r"\bdario\s+amodei\b",), parent="anthropic"),
    EntitySpec("vitalik", "Vitalik Buterin", "person", (r"\bvitalik\b",)),
    EntitySpec("simon-willison", "Simon Willison", "person", (r"\bsimon\s+willison\b",)),
    EntitySpec("terence-tao", "Terence Tao", "person", (r"\bter(?:ence|ry)\s+tao\b",)),
    EntitySpec("dwarkesh", "Dwarkesh Patel", "person", (r"\bdwarkesh\b",)),
    EntitySpec("mark-cuban", "Mark Cuban", "person", (r"\bmark\s+cuban\b", r"\bcuban\s+links\b")),
)

SEED_ENTITY_MAP = {e.id: e for e in SEED_ENTITIES}

# ---------------------------------------------------------------------------
# Stopwords, Boilerplate & Casing Maps
# ---------------------------------------------------------------------------

STOPWORDS = frozenset(
    {
        "a", "about", "above", "after", "again", "against", "ai", "all", "also", "am", "an", "and",
        "any", "are", "as", "at", "back", "be", "because", "been", "before", "being", "below",
        "between", "both", "but", "by", "can", "cmt", "com", "comments", "could", "day", "days",
        "dec", "december", "did", "do", "does", "doing", "done", "down", "downloads", "draws",
        "drew", "during", "each", "ed", "edition", "even", "every", "few", "first", "for", "from",
        "full", "further", "get", "gets", "gh", "github", "go", "goes", "good", "got", "had",
        "has", "have", "having", "he", "her", "here", "hers", "hf", "high", "him", "his", "hn",
        "how", "http", "https", "i", "if", "in", "into", "is", "it", "its", "just", "keep",
        "keeps", "know", "lab", "latest", "less", "like", "likes", "line", "lines", "list",
        "lists", "llm", "llms", "look", "looks", "made", "make", "makes", "many", "may", "me",
        "might", "model", "models", "more", "most", "much", "must", "my", "new", "news", "next",
        "no", "not", "nov", "november", "now", "of", "off", "on", "once", "one", "only", "open",
        "or", "org", "other", "our", "out", "over", "own", "paper", "papers", "part", "per",
        "point", "points", "post", "posts", "pts", "push", "pushes", "read", "readers", "really",
        "recent", "release", "released", "releases", "replies", "report", "reports", "repo",
        "repos", "run", "running", "runs", "said", "same", "say", "says", "see", "seen", "set",
        "share", "shares", "she", "ship", "ships", "should", "show", "shows", "signal", "signals",
        "since", "site", "so", "some", "source", "sources", "space", "spaces", "spark", "sparks",
        "star", "stars", "still", "story", "study", "such", "take", "takes", "tech", "test",
        "tests", "than", "that", "the", "their", "them", "then", "there", "these", "they", "this",
        "those", "thread", "three", "through", "time", "to", "today", "too", "top", "tops",
        "trend", "trending", "trends", "two", "under", "up", "update", "updates", "upvotes",
        "us", "use", "used", "user", "users", "uses", "using", "very", "via", "views", "want",
        "was", "way", "we", "week", "well", "were", "what", "when", "where", "which", "while",
        "who", "why", "will", "with", "without", "work", "works", "world", "would", "writes",
        "www", "year", "years", "yet", "you", "your", "2026", "2025", "2027", "2028",
    }
)

BOILERPLATE_PHRASES = frozenset(
    {
        "hacker news", "hn points", "hn thread", "ask hn", "show hn", "hf model", "hf space",
        "hf dataset", "hf paper", "hf upvotes", "hf likes", "github stars", "open source",
        "ai model", "ai models", "ai agent", "ai agents", "new ai", "ai tools", "ai tool",
        "language model", "language models", "big tech", "latent space", "daily tasks",
        "enterprise tasks", "open weights", "open weight", "open-weight", "open-weights",
        "model weights", "trending huggingface", "huggingface space", "recent ai",
        "major hacker", "draws major", "sparks huge", "sparks debate", "draws hn",
        "sparks hn", "hn buzz", "hn attention", "hn interest", "artificial intelligence",
        "large language", "machine learning", "deep learning", "comments on hacker",
        "hacker news", "index introducing", "blog claude", "help accelerate",
        "ai-generated", "real-time", "open-source", "full-stack", "long-context",
    }
)

GENERIC_EMERGENT_TOKENS = frozenset(
    {
        "blog", "index", "introducing", "hacker", "comment", "comments", "artificial",
        "intelligence", "large", "language", "help", "accelerate", "general", "article",
        "post", "page", "dataset", "datasets", "feature", "features", "powered", "assisted",
        "system", "systems", "based", "driven", "using", "built", "making", "getting",
    }
)

UMBRELLA_ENTITIES = frozenset(
    {
        "anthropic", "openai", "google", "google-deepmind", "huggingface",
        "microsoft", "meta", "amazon", "nvidia", "apple", "alibaba-qwen",
        "claude", "gpt", "gemini",
    }
)

CANONICAL_CASING = {
    "ai": "AI",
    "llm": "LLM",
    "llms": "LLMs",
    "mcp": "MCP",
    "gguf": "GGUF",
    "pqc": "PQC",
    "ipo": "IPO",
    "ipos": "IPOs",
    "nsa": "NSA",
    "nyt": "NYT",
    "nyc": "NYC",
    "aws": "AWS",
    "gcp": "GCP",
    "api": "API",
    "gpu": "GPU",
    "gpus": "GPUs",
    "tpu": "TPU",
    "cpu": "CPU",
    "vlm": "VLM",
    "svg": "SVG",
    "svgs": "SVGs",
    "grh": "GRH",
    "mit": "MIT",
    "eu": "EU",
    "us": "US",
    "uk": "UK",
    "js": "JS",
    "ios": "iOS",
    "arxiv": "arXiv",
    "github": "GitHub",
    "huggingface": "HuggingFace",
    "openai": "OpenAI",
    "deepmind": "DeepMind",
    "qwen": "Qwen",
    "qwen4": "Qwen4",
    "qwen3": "Qwen3",
    "deepseek": "DeepSeek",
    "cellgemma": "CellGemma",
    "wireguard": "WireGuard",
    "neurips": "NeurIPS",
    "vllm": "vLLM",
    "sglang": "SGLang",
    "ml": "ML",
    "fp4": "FP4",
    "fp8": "FP8",
    "bf16": "BF16",
    "kv": "KV",
    "ram": "RAM",
    "nasdaq": "Nasdaq",
    "gpt": "GPT",
    "glm": "GLM",
    "amd": "AMD",
}

STRIP_HEADLINE_PREFIX_RE = re.compile(
    r"^(?:HF\s+(?:Model|Space|Dataset)\s*:\s*|Show\s+HN\s*:\s*|Ask\s+HN\s*:\s*|\[AINews\]\s*)",
    re.I,
)
VERSIONED_ENTITY_RE = re.compile(
    r"\b([A-Z][A-Za-z]{2,14}(?:[- ][vV]?\d+(?:\.\d+)?(?:-[A-Za-z0-9]+){0,2}))\b"
)
ARXIV_ID_RE = re.compile(r"(?:arxiv\.org/(?:abs|pdf)/|huggingface\.co/papers/)(\d{4}\.\d{4,5})")

# ---------------------------------------------------------------------------
# Text & URL Normalization Helpers
# ---------------------------------------------------------------------------


def _fold_ascii(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def canonicalize_url(url: str) -> tuple[str, str, list[str], str]:
    """Return (canonical_url, host, slug_tokens, repo_or_paper_key)."""
    raw = (url or "").strip()
    if not is_safe_https_url(raw):
        return "", "", [], ""
    parsed = urlparse(raw)
    host = (parsed.netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path.rstrip("/")
    # Keep non-tracking query parameters only (e.g. HN item?id=...)
    q_pairs = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not k.lower().startswith(("utm_", "ref", "fbclid", "gclid"))
    ]
    q_str = ("?" + urlencode(sorted(q_pairs))) if q_pairs else ""
    canon = f"{host}{path}{q_str}".lower()

    # Exact identity key for arXiv / HF papers / GitHub repos / HF models & spaces
    identity_key = ""
    m_arxiv = ARXIV_ID_RE.search(raw.lower())
    if m_arxiv:
        identity_key = f"arxiv:{m_arxiv.group(1)}"
    elif host == "github.com":
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 4 and parts[2].lower() in ("blob", "tree", "raw", "issues", "pull", "discussions", "releases"):
            leaf = slugify("-".join(parts[3:]), 40)
            identity_key = f"gh:{parts[0].lower()}/{parts[1].lower()}/{leaf}"
        elif len(parts) >= 2:
            identity_key = f"gh:{parts[0].lower()}/{parts[1].lower()}"
    elif host == "huggingface.co":
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 3 and parts[0].lower() in ("spaces", "datasets"):
            identity_key = f"hf:{parts[0].lower()}/{parts[1].lower()}/{parts[2].lower()}"
        elif len(parts) >= 2 and parts[0].lower() not in ("papers", "blog", "models", "docs"):
            identity_key = f"hf:model/{parts[0].lower()}/{parts[1].lower()}"

    slug_raw = re.sub(r"\.[a-z0-9]{2,5}$", "", path.lower())
    slug_tokens = [
        tok
        for tok in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug_raw)
        if len(tok) >= 2 and not tok.isdigit()
    ]
    # Also split hyphenated path segments into atomic tokens
    expanded: list[str] = []
    for seg in slug_tokens:
        for part in seg.split("-"):
            if len(part) >= 2 and not part.isdigit() and part not in STOPWORDS:
                expanded.append(part)
    return canon, host, expanded, identity_key


def tokenize_words(text: str, keep_stopwords: bool = False) -> list[str]:
    folded = _fold_ascii(text).lower()
    raw = re.findall(r"[a-z0-9]+(?:[./-][a-z0-9]+)*", folded)
    out: list[str] = []
    for tok in raw:
        t = tok.strip("./-")
        if len(t) < 2 or t.isdigit():
            continue
        if not keep_stopwords and t in STOPWORDS:
            continue
        out.append(t)
    return out


def _clean_snippet(detail: str | None, fallback: str | None = "", limit: int = 150) -> str:
    s = re.sub(r"\s+", " ", str(detail or "").strip())
    if not s:
        s = re.sub(r"\s+", " ", str(fallback or "").strip())
    if len(s) <= limit:
        return s
    cut = s[:limit].rsplit(" ", 1)[0].rstrip(",;:-")
    return (cut or s[:limit]).rstrip(".") + "…"


def _format_phrase_title(phrase: str) -> str:
    words = phrase.split()
    out: list[str] = []
    for idx, w in enumerate(words):
        lw = w.lower()
        if lw in CANONICAL_CASING:
            out.append(CANONICAL_CASING[lw])
        elif "-" in w:
            parts = [CANONICAL_CASING.get(p.lower(), p.capitalize() if p.islower() else p) for p in w.split("-")]
            out.append("-".join(parts))
        elif idx > 0 and lw in ("and", "of", "for", "in", "on", "to", "with", "vs", "the", "a", "an"):
            out.append(lw)
        else:
            out.append(w.capitalize() if w.islower() else w)
    return " ".join(out)


def _clean_headline_for_cluster(hl: str, max_len: int = 58) -> str:
    s = STRIP_HEADLINE_PREFIX_RE.sub("", (hl or "").strip())
    s = re.sub(r"\s+", " ", s).strip(" .")
    if len(s) <= max_len:
        return s
    cut = s[:max_len].rsplit(" ", 1)[0].rstrip(",;:-")
    return cut or s[:max_len]


def _is_noisy_headline(hl: str) -> bool:
    s = (hl or "").strip()
    if not s:
        return True
    if re.match(r"^(?:HF\s+(?:Model|Space|Dataset)\s*:|\[AINews\])", s, re.I):
        return True
    if s.endswith(("…", "...")):
        return True
    words = re.findall(r"[A-Za-z0-9]+", s)
    return len(words) < 3


# ---------------------------------------------------------------------------
# Internal Pipeline Data Structures
# ---------------------------------------------------------------------------


@dataclass
class ItemRecord:
    uid: str
    date: str
    ed_num: int
    kind: str  # "t" | "r" | "a"
    local_id: str
    item_param: str  # e.g. trend:verticalexploit | radar:repo | ambient:amb-...
    anchor: str  # e.g. trend-verticalexploit | radar-repo | ambient-amb-...
    rank: int | str | None
    pillar: str
    heat: int
    velocity: int
    stage: str
    headline: str
    why: str
    detail: str
    kicker: str
    metric: str
    url: str
    canon_url: str
    host: str
    slug_tokens: list[str]
    identity_key: str
    source_cluster_id: str
    family_count: int
    source_labels: list[str]
    story_key: str = ""
    domain: str = "industry"
    concepts: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    cluster_id: str | None = None


@dataclass
class StoryUnit:
    story_key: str
    items: list[ItemRecord]
    dates: list[str]
    first_date: str
    last_date: str
    peak_heat: int
    pillar: str
    headline_text: str
    body_text: str
    url_slug_text: str
    hosts: set[str]
    identity_keys: set[str]
    domain: str = "industry"
    concepts: list[str] = field(default_factory=list)
    max_seed_score: float = 0.0
    entities: list[str] = field(default_factory=list)
    cluster_id: str | None = None


# ---------------------------------------------------------------------------
# Stage 1: Ingest Items & Collapse into Deduplicated Story Units
# ---------------------------------------------------------------------------


def _ingest_items(records: list[dict[str, Any]]) -> tuple[list[ItemRecord], list[StoryUnit]]:
    items: list[ItemRecord] = []
    for r in records:
        date = r["date"]
        doc = r["doc"]
        ed_num = int(doc.get("edition_number", 1))

        # 1a. Ranked trends
        for t in sorted(doc.get("trends") or [], key=lambda x: int(x.get("rank", 99))):
            tid = str(t.get("id") or slugify(str(t.get("headline") or "trend")))
            sources = t.get("sources") or []
            primary_url = ""
            src_labels: list[str] = []
            for s in sources:
                lbl = str(s.get("label") or "").strip()
                if lbl:
                    src_labels.append(lbl)
                u = str(s.get("url") or "").strip()
                if not primary_url and is_safe_https_url(u):
                    primary_url = u
            canon_u, host, slug_toks, id_key = canonicalize_url(primary_url)
            cids = (t.get("provenance") or {}).get("cluster_ids") or []
            src_cid = str(cids[0]) if cids else ""
            items.append(
                ItemRecord(
                    uid=f"{date}:t:{tid}",
                    date=date,
                    ed_num=ed_num,
                    kind="t",
                    local_id=tid,
                    item_param=f"trend:{tid}",
                    anchor=f"trend-{slugify(tid, 60)}",
                    rank=int(t.get("rank", 0)),
                    pillar=str(t.get("category") or "industry"),
                    heat=int(t.get("heat", 50)),
                    velocity=int(t.get("velocity", 50)),
                    stage=str(t.get("stage") or "emerging"),
                    headline=str(t.get("headline") or "").strip(),
                    why=str(t.get("why_it_matters") or "").strip(),
                    detail=str(t.get("detail") or "").strip(),
                    kicker=str(t.get("kicker") or "").strip(),
                    metric=str(t.get("key_metric") or "").strip(),
                    url=primary_url,
                    canon_url=canon_u,
                    host=host,
                    slug_tokens=slug_toks,
                    identity_key=id_key,
                    source_cluster_id=src_cid,
                    family_count=int((t.get("cross_source") or {}).get("family_count", 1)),
                    source_labels=src_labels,
                )
            )

        # 1b. Builder radar
        for rad in doc.get("radar") or []:
            slot = str(rad.get("slot") or "item")
            url = str(rad.get("url") or "").strip()
            if not is_safe_https_url(url):
                url = ""
            canon_u, host, slug_toks, id_key = canonicalize_url(url)
            cids = (rad.get("provenance") or {}).get("cluster_ids") or []
            src_cid = str(cids[0]) if cids else ""
            if slot == "figure":
                hl = f"{rad.get('big_figure', '')} — {rad.get('note', '')}".strip(" —")
                why = str(rad.get("plain_note") or rad.get("note") or "").strip()
                metric = str(rad.get("source_label") or rad.get("big_figure") or "").strip()
            else:
                hl = str(rad.get("title") or "").strip()
                if hl.lower() in ("hf space", "hf model", "hf dataset") and id_key.startswith("hf:"):
                    parts_hf = id_key.split("/")
                    hl = f"{hl}: {'/'.join(parts_hf[-2:])}" if len(parts_hf) >= 2 else hl
                why = str(rad.get("note") or "").strip()
                metric = str(rad.get("metric") or "").strip()
            items.append(
                ItemRecord(
                    uid=f"{date}:r:{slot}",
                    date=date,
                    ed_num=ed_num,
                    kind="r",
                    local_id=slot,
                    item_param=f"radar:{slot}",
                    anchor=f"radar-{slugify(slot, 32)}",
                    rank=slot,
                    pillar=str(rad.get("category") or "industry"),
                    heat=78,
                    velocity=50,
                    stage="radar",
                    headline=hl,
                    why=why,
                    detail=str(rad.get("detail") or "").strip(),
                    kicker=str(rad.get("kicker") or slot.upper()).strip(),
                    metric=metric,
                    url=url,
                    canon_url=canon_u,
                    host=host,
                    slug_tokens=slug_toks,
                    identity_key=id_key,
                    source_cluster_id=src_cid,
                    family_count=1,
                    source_labels=[],
                )
            )

        # 1c. Ambient signals
        for amb in doc.get("ambient_signals") or []:
            aid = str(amb.get("id") or slugify(str(amb.get("headline") or "amb")))
            url = str(amb.get("url") or "").strip()
            if not is_safe_https_url(url):
                url = ""
            canon_u, host, slug_toks, id_key = canonicalize_url(url)
            src_cid = str(amb.get("cluster_id") or "")
            amb_hl = str(amb.get("headline") or "").strip()
            if amb_hl.lower() in ("hf space", "hf model", "hf dataset") and id_key.startswith("hf:"):
                parts_hf = id_key.split("/")
                amb_hl = f"{amb_hl}: {'/'.join(parts_hf[-2:])}" if len(parts_hf) >= 2 else amb_hl
            items.append(
                ItemRecord(
                    uid=f"{date}:a:{aid}",
                    date=date,
                    ed_num=ed_num,
                    kind="a",
                    local_id=aid,
                    item_param=f"ambient:{aid}",
                    anchor=f"ambient-{slugify(aid, 60)}",
                    rank=None,
                    pillar=str(amb.get("category") or "industry"),
                    heat=int(amb.get("heat", 55)),
                    velocity=int(amb.get("velocity", 15)),
                    stage="ambient",
                    headline=amb_hl,
                    why="",
                    detail="",
                    kicker="AMBIENT",
                    metric=str(amb.get("metric_label") or "").strip(),
                    url=url,
                    canon_url=canon_u,
                    host=host,
                    slug_tokens=slug_toks,
                    identity_key=id_key,
                    source_cluster_id=src_cid,
                    family_count=1,
                    source_labels=[],
                )
            )

    # Collapse exact same-story duplicates via Union-Find on source_cluster_id / identity_key / canon_url
    parent: dict[int, int] = {i: i for i in range(len(items))}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    by_cid: dict[str, int] = {}
    by_idkey: dict[str, int] = {}
    by_url: dict[str, int] = {}
    for idx, it in enumerate(items):
        if it.source_cluster_id:
            if it.source_cluster_id in by_cid:
                union(idx, by_cid[it.source_cluster_id])
            else:
                by_cid[it.source_cluster_id] = idx
        if it.identity_key:
            if it.identity_key in by_idkey:
                union(idx, by_idkey[it.identity_key])
            else:
                by_idkey[it.identity_key] = idx
        if it.canon_url:
            if it.canon_url in by_url:
                union(idx, by_url[it.canon_url])
            else:
                by_url[it.canon_url] = idx

    groups: dict[int, list[ItemRecord]] = defaultdict(list)
    for idx, it in enumerate(items):
        groups[find(idx)].append(it)

    story_units: list[StoryUnit] = []
    for root_idx in sorted(groups.keys()):
        grp = groups[root_idx]
        # Prefer trend > radar > ambient when sorting
        kind_ord = {"t": 0, "r": 1, "a": 2}
        grp.sort(key=lambda x: (x.date, kind_ord.get(x.kind, 9), -(x.heat), x.uid))
        rep = grp[0]
        skey = (
            rep.source_cluster_id
            or rep.identity_key
            or f"u_{slugify(rep.headline, 24)}_{rep.date}"
        )
        # Ensure unique story_key
        skey = f"{skey}#{root_idx}"
        dates = sorted({x.date for x in grp})
        pillar_counts = Counter(x.pillar for x in grp)
        best_pillar = sorted(
            pillar_counts.items(),
            key=lambda kv: (-kv[1], PILLAR_ORDER.index(kv[0]) if kv[0] in PILLAR_ORDER else 99),
        )[0][0]

        hl_parts: list[str] = []
        body_parts: list[str] = []
        slug_parts: list[str] = []
        hosts: set[str] = set()
        id_keys: set[str] = set()
        seen_hl: set[str] = set()
        seen_body: set[str] = set()
        for x in grp:
            x.story_key = skey
            if x.headline and x.headline not in seen_hl:
                seen_hl.add(x.headline)
                hl_parts.append(x.headline)
            for b in (x.why, x.detail, *x.source_labels):
                if b and b not in seen_body:
                    seen_body.add(b)
                    body_parts.append(b)
            slug_parts.extend(x.slug_tokens)
            if x.host:
                hosts.add(x.host)
            if x.identity_key:
                id_keys.add(x.identity_key)

        story_units.append(
            StoryUnit(
                story_key=skey,
                items=grp,
                dates=dates,
                first_date=dates[0],
                last_date=dates[-1],
                peak_heat=max(x.heat for x in grp),
                pillar=best_pillar,
                headline_text=" ".join(hl_parts),
                body_text=" ".join(body_parts),
                url_slug_text=" ".join(dict.fromkeys(slug_parts)),
                hosts=hosts,
                identity_keys=id_keys,
            )
        )

    return items, story_units


# ---------------------------------------------------------------------------
# Stage 2: Entity Extraction (Seed + Automatic Emergent Discovery)
# ---------------------------------------------------------------------------


def _extract_entities(
    story_units: list[StoryUnit],
    bucket_index: dict[str, int],
    n_buckets: int,
) -> tuple[list[dict[str, Any]], dict[str, set[str]]]:
    compiled_seed: list[tuple[EntitySpec, list[re.Pattern[str]], list[re.Pattern[str]]]] = []
    for spec in SEED_ENTITIES:
        flags = 0 if spec.case_sensitive else re.I
        pats = [re.compile(p, flags) for p in spec.patterns]
        antis = [re.compile(p, re.I) for p in spec.anti_patterns]
        compiled_seed.append((spec, pats, antis))

    story_entities: dict[str, set[str]] = defaultdict(set)
    entity_aliases: dict[str, Counter[str]] = defaultdict(Counter)

    # Emergent entity candidates
    repo_stories: dict[str, list[StoryUnit]] = defaultdict(list)
    hf_stories: dict[str, list[StoryUnit]] = defaultdict(list)
    ver_stories: dict[str, list[StoryUnit]] = defaultdict(list)
    ver_surface: dict[str, Counter[str]] = defaultdict(Counter)

    seed_lower_names = {e.name.lower() for e in SEED_ENTITIES} | {e.id.replace("-", " ") for e in SEED_ENTITIES}

    for su in story_units:
        raw_text = f"{su.headline_text} {su.body_text}"
        folded_text = _fold_ascii(raw_text)
        url_text = su.url_slug_text

        matched_seed: set[str] = set()
        for spec, pats, antis in compiled_seed:
            if antis and any(ap.search(folded_text) for ap in antis):
                continue
            hit = False
            if spec.hosts and any(any(h == sh or h.endswith("." + sh) for sh in spec.hosts) for h in su.hosts):
                hit = True
            if not hit and pats:
                search_str = raw_text if spec.case_sensitive else f"{folded_text} {url_text}"
                for pat in pats:
                    m = pat.search(search_str)
                    if m:
                        hit = True
                        surf = m.group(0).strip()
                        if surf.lower() != spec.name.lower():
                            entity_aliases[spec.id][surf] += 1
                        break
            if hit:
                matched_seed.add(spec.id)

        # Parent rollup (keep direct child AND add parent for traversal)
        expanded = set(matched_seed)
        for eid in list(matched_seed):
            cur = SEED_ENTITY_MAP.get(eid)
            while cur and cur.parent:
                expanded.add(cur.parent)
                cur = SEED_ENTITY_MAP.get(cur.parent)

        story_entities[su.story_key] = expanded

        # Gather emergent entity candidates from URL identity keys & versioned names
        noisy_repos = {"math", "google-ai", "research-sources", "blog", "docs", "examples", "models", "papers"}
        for ik in su.identity_keys:
            if ik.startswith("gh:"):
                gh_parts = ik[3:].split("/")
                repo_name = gh_parts[1] if len(gh_parts) >= 2 else ""
                if (
                    3 <= len(repo_name) <= 24
                    and repo_name not in seed_lower_names
                    and repo_name not in noisy_repos
                ):
                    repo_stories[repo_name].append(su)
            elif ik.startswith("hf:"):
                parts = ik.split("/")
                mname = parts[-1]
                if 4 <= len(mname) <= 26 and mname.lower() not in seed_lower_names:
                    hf_stories[mname].append(su)

        for m in VERSIONED_ENTITY_RE.finditer(su.headline_text):
            cand = m.group(1).strip()
            lc = cand.lower()
            if any(
                lc.startswith(pref)
                for pref in ("qwen", "gpt", "gemini", "claude", "llama", "deepseek", "kimi", "glm", "opus", "sonnet", "vidu", "fable", "mythos", "sol ")
            ):
                continue
            if re.match(r"^(?:dec|nov|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|top|day|rank|heat|ed)\b", lc):
                continue
            if re.match(r"^[A-Za-z]+\s+\d{4}$", cand):
                continue
            key = slugify(cand, 24)
            if key and key not in SEED_ENTITY_MAP:
                ver_stories[key].append(su)
                ver_surface[key][cand] += 1

    # Promote emergent entities deterministically
    emergent_specs: dict[str, dict[str, Any]] = {}

    for repo_name, sus in sorted(repo_stories.items()):
        days = {d for su in sus for d in su.dates}
        peak = max(su.peak_heat for su in sus)
        eid = slugify(repo_name, 32)
        if eid in SEED_ENTITY_MAP or eid in emergent_specs:
            continue
        if len(days) >= 2 or (peak >= 80 and len(sus) >= 1):
            emergent_specs[eid] = {"id": eid, "name": repo_name, "type": "tool", "origin": "emergent"}
            for su in sus:
                story_entities[su.story_key].add(eid)

    for mname, sus in sorted(hf_stories.items()):
        days = {d for su in sus for d in su.dates}
        eid = slugify(mname, 32)
        if eid in SEED_ENTITY_MAP or eid in emergent_specs:
            continue
        if len(days) >= 2:
            # Skip generic qwen/cellgemma sub-variants that are already aliases of seed models
            if any(k in eid for k in ("qwen", "cellgemma", "ergo", "deepseek", "llama")):
                continue
            emergent_specs[eid] = {"id": eid, "name": mname, "type": "model", "origin": "emergent"}
            for su in sus:
                story_entities[su.story_key].add(eid)

    for key, sus in sorted(ver_stories.items()):
        uniq_sus = {su.story_key: su for su in sus}
        if len(uniq_sus) < 2 or key in SEED_ENTITY_MAP or key in emergent_specs:
            continue
        surf = sorted(ver_surface[key].items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        emergent_specs[key] = {"id": key, "name": surf, "type": "model", "origin": "emergent"}
        for su in uniq_sus.values():
            story_entities[su.story_key].add(key)

    # Attach entity lists to StoryUnits and ItemRecords
    for su in story_units:
        eids = sorted(story_entities.get(su.story_key, set()))
        su.entities = eids
        for it in su.items:
            it.entities = list(eids)

    # Aggregate entity statistics
    ent_sus: dict[str, list[StoryUnit]] = defaultdict(list)
    for su in story_units:
        for eid in su.entities:
            ent_sus[eid].append(su)

    entities_out: list[dict[str, Any]] = []
    for eid in sorted(ent_sus.keys()):
        sus = ent_sus[eid]
        if not sus:
            continue
        spec = SEED_ENTITY_MAP.get(eid)
        emg = emergent_specs.get(eid)
        if spec:
            name, etype, parent_id, origin = spec.name, spec.etype, spec.parent, "seed"
        elif emg:
            name, etype, parent_id, origin = emg["name"], emg["type"], None, "emergent"
        else:
            continue

        all_dates = sorted({d for su in sus for d in su.dates})
        spark = [0] * n_buckets
        for su in sus:
            for d in su.dates:
                bi = bucket_index.get(d)
                if bi is not None:
                    spark[bi] += 1
        top_aliases = [
            a for a, _ in sorted(entity_aliases[eid].items(), key=lambda kv: (-kv[1], kv[0]))[:5]
        ]
        entities_out.append(
            {
                "id": eid,
                "name": name,
                "type": etype,
                "parent": parent_id,
                "origin": origin,
                "aliases": top_aliases,
                "story_count": len(sus),
                "item_count": sum(len(su.items) for su in sus),
                "day_count": len(all_dates),
                "first_seen": all_dates[0],
                "last_seen": all_dates[-1],
                "peak_heat": max(su.peak_heat for su in sus),
                "domains": [],  # populated after concept inference
                "concepts": [],  # populated after concept inference
                "cluster_ids": [],  # populated after clustering
                "spark": spark,
            }
        )

    entities_out.sort(key=lambda e: (-e["story_count"], -e["peak_heat"], e["name"].lower()))
    return entities_out, story_entities


# ---------------------------------------------------------------------------
# Stage 3: Concept Inference + Automatic Emergent Concept Discovery + Lifecycle
# ---------------------------------------------------------------------------


def _extract_candidate_phrases(su: StoryUnit) -> list[tuple[str, str]]:
    """Return list of (normalized_phrase, surface_phrase) 2-gram/3-gram & technical 1-gram candidates."""
    sources = [su.headline_text, su.body_text[:240]]
    found: dict[str, str] = {}
    seed_ent_names = {e.name.lower() for e in SEED_ENTITIES}

    for src in sources:
        clauses = re.split(r"[.!?;:()\[\]\"'\u2014\u2013,/|·]+", _fold_ascii(src))
        for clause in clauses:
            raw_tokens = re.findall(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", clause)
            norm_tokens: list[tuple[str, str]] = []
            for rt in raw_tokens:
                lt = rt.lower()
                base = lt[:-1] if len(lt) >= 5 and lt.endswith("s") and not lt.endswith(("ss", "us", "is", "as")) else lt
                norm_tokens.append((base, rt))

            # Technical hyphenated 1-grams (e.g. post-quantum, weight-space, sub-n-log-n)
            for base, surf in norm_tokens:
                if "-" in base and len(base) >= 7 and not base[0].isdigit():
                    parts = base.split("-")
                    if (
                        all(len(p) >= 2 for p in parts)
                        and not all(p in STOPWORDS for p in parts)
                        and not any(p in GENERIC_EMERGENT_TOKENS for p in parts)
                        and base not in BOILERPLATE_PHRASES
                    ):
                        found.setdefault(base, surf)

            # 2-grams and 3-grams
            for n in (2, 3):
                for i in range(len(norm_tokens) - n + 1):
                    window = norm_tokens[i : i + n]
                    bases = [w[0] for w in window]
                    surfs = [w[1] for w in window]
                    if bases[0] in STOPWORDS or bases[-1] in STOPWORDS:
                        continue
                    if any(len(b) < 2 or b.isdigit() or b in GENERIC_EMERGENT_TOKENS for b in bases):
                        continue
                    if n == 3 and bases[1] in STOPWORDS and bases[1] not in ("of", "for", "in", "on", "to", "and", "vs"):
                        continue
                    phrase = " ".join(bases)
                    if phrase in BOILERPLATE_PHRASES or phrase in seed_ent_names:
                        continue
                    found.setdefault(phrase, " ".join(surfs))

    return list(found.items())


def _compute_lifecycle(
    sus: list[StoryUnit],
    latest_date: dt.date,
    corpus_days: int,
    origin: str,
) -> tuple[str, float]:
    d_latest = latest_date
    c7 = 0
    p7 = 0
    heats_7d: list[int] = []
    first_d = min(dt.date.fromisoformat(su.first_date) for su in sus)
    last_d = max(dt.date.fromisoformat(su.last_date) for su in sus)
    for su in sus:
        su_last = dt.date.fromisoformat(su.last_date)
        delta = (d_latest - su_last).days
        if 0 <= delta <= 6:
            c7 += 1
            heats_7d.append(su.peak_heat)
        elif 7 <= delta <= 13:
            p7 += 1

    total = len(sus)
    expected_7d = max(0.5, 0.6 * p7 + 0.4 * (7.0 * total / max(7, corpus_days)))
    momentum = round((c7 + 0.5) / (expected_7d + 0.5), 2)
    recency_gap = (d_latest - last_d).days
    age_days = (d_latest - first_d).days + 1
    mean_h7 = (sum(heats_7d) / len(heats_7d)) if heats_7d else 0.0

    if age_days <= 10 and recency_gap <= 5 and (c7 >= 2 or origin == "emergent"):
        status = "emerging"
    elif recency_gap <= 3 and c7 >= 3 and (momentum >= 1.50 or (mean_h7 >= 84 and momentum >= 1.20)):
        status = "surging"
    elif recency_gap >= 8 or (c7 == 0 and total >= 3) or (recency_gap >= 5 and momentum <= 0.45):
        status = "cooling"
    elif recency_gap <= 5 and c7 >= 2:
        status = "active"
    else:
        status = "steady"
    return status, momentum


def _infer_concepts(
    story_units: list[StoryUnit],
    latest_date: dt.date,
    earliest_date: dt.date,
    bucket_index: dict[str, int],
    n_buckets: int,
) -> tuple[list[dict[str, Any]], dict[str, list[str]]]:
    corpus_days = max(1, (latest_date - earliest_date).days + 1)

    compiled_rules: list[tuple[ConceptRule, list[re.Pattern[str]], list[re.Pattern[str]]]] = []
    for rule in SEED_CONCEPTS:
        compiled_rules.append(
            (
                rule,
                [re.compile(p, re.I) for p in rule.strong],
                [re.compile(p, re.I) for p in rule.weak],
            )
        )

    # 3a. Score every StoryUnit against the 18 seed concepts
    seed_members: dict[str, set[str]] = defaultdict(set)
    su_by_key = {su.story_key: su for su in story_units}

    for su in story_units:
        hl_fold = _fold_ascii(su.headline_text)
        body_fold = _fold_ascii(f"{su.body_text} {su.url_slug_text.replace('-', ' ')}")
        ent_set = set(su.entities)

        scores: list[tuple[float, ConceptRule]] = []
        for rule, strong_pats, weak_pats in compiled_rules:
            sc = 0.0
            for pat in strong_pats:
                if pat.search(hl_fold):
                    sc += 3.0 * 1.6
                elif pat.search(body_fold):
                    sc += 3.0
            for pat in weak_pats:
                if pat.search(hl_fold):
                    sc += 1.2 * 1.4
                elif pat.search(body_fold):
                    sc += 1.2
            if rule.hosts and any(any(h == rh or h.endswith("." + rh) for rh in rule.hosts) for h in su.hosts):
                sc += 1.5
            if rule.entities and (ent_set & set(rule.entities)):
                sc += 1.5
            if sc > 0:
                scores.append((sc, rule))

        scores.sort(key=lambda pair: (-pair[0], pair[1].id))
        if scores:
            su.max_seed_score = scores[0][0]

        assigned: list[str] = []
        if scores and scores[0][0] >= 2.2:
            assigned.append(scores[0][1].id)
            su.domain = scores[0][1].domain
            if len(scores) >= 2 and scores[1][0] >= 2.6 and scores[1][0] >= 0.65 * scores[0][0]:
                assigned.append(scores[1][1].id)
        else:
            su.domain = su.pillar if su.pillar in DOMAIN_MAP else "industry"

        su.concepts = assigned
        for cid in assigned:
            seed_members[cid].add(su.story_key)

    # 3b. Automatic Emergent Concept Discovery (deterministic n-gram / burst mining)
    phrase_stories: dict[str, set[str]] = defaultdict(set)
    phrase_surfaces: dict[str, Counter[str]] = defaultdict(Counter)
    for su in story_units:
        for norm_p, surf_p in _extract_candidate_phrases(su):
            phrase_stories[norm_p].add(su.story_key)
            phrase_surfaces[norm_p][surf_p] += 1

    # Filter to phrases appearing in >= 3 Story Units and >= 2 distinct dates
    raw_cands: list[tuple[str, set[str]]] = []
    for p, skeys in sorted(phrase_stories.items()):
        if len(skeys) < 3:
            continue
        days = {d for sk in skeys for d in su_by_key[sk].dates}
        if len(days) < 2:
            continue
        raw_cands.append((p, skeys))

    # Subsumption pruning (keep longer phrase if >=75% overlap with shorter substring)
    cand_map = dict(raw_cands)
    dropped: set[str] = set()
    sorted_by_len = sorted(cand_map.keys(), key=lambda x: (-len(x), x))
    for p_short in sorted(cand_map.keys(), key=lambda x: (len(x), x)):
        s_short = cand_map[p_short]
        for p_long in sorted_by_len:
            if len(p_long) <= len(p_short):
                break
            if p_short in p_long and p_long not in dropped:
                if len(cand_map[p_long] & s_short) / max(1, len(s_short)) >= 0.75:
                    dropped.add(p_short)
                    break

    # Evaluate promotion criteria
    n_total_stories = max(1, len(story_units))
    promoted_raw: list[tuple[float, str, set[str]]] = []
    for p, skeys in raw_cands:
        if p in dropped:
            continue
        # Reject duplicates of existing seed concepts (Jaccard >= 0.55)
        max_jacc = 0.0
        for s_set in seed_members.values():
            inter = len(skeys & s_set)
            if inter:
                j = inter / len(skeys | s_set)
                if j > max_jacc:
                    max_jacc = j
        if max_jacc >= 0.55:
            continue

        sus = [su_by_key[sk] for sk in skeys]
        days = {d for su in sus for d in su.dates}
        weak_share = sum(1 for su in sus if su.max_seed_score < 2.8) / len(sus)
        recent_14d = sum(1 for su in sus if (latest_date - dt.date.fromisoformat(su.last_date)).days <= 13) / len(sus)
        mean_heat = sum(su.peak_heat for su in sus) / len(sus)

        qualifies_gap = weak_share >= 0.50
        qualifies_burst = len(sus) >= 4 and len(days) >= 3 and (recent_14d >= 0.60 or mean_heat >= 78.0)
        if qualifies_gap or qualifies_burst:
            idf = math.log((n_total_stories + 1.0) / (len(skeys) + 1.0)) + 1.0
            score = len(skeys) * idf * (mean_heat / 50.0) * (1.3 if qualifies_gap else 1.0)
            promoted_raw.append((score, p, skeys))

    promoted_raw.sort(key=lambda x: (-x[0], x[1]))

    emergent_concepts: list[dict[str, Any]] = []
    emergent_sets: list[set[str]] = []
    for _, p, skeys in promoted_raw:
        if len(emergent_concepts) >= 8:
            break
        if any((len(skeys & prev) / max(1, len(skeys | prev))) >= 0.65 for prev in emergent_sets):
            continue
        emergent_sets.append(skeys)
        cid = f"emg-{slugify(p, 36)}"
        surf = sorted(phrase_surfaces[p].items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        label = _format_phrase_title(surf)
        sus = [su_by_key[sk] for sk in skeys]
        dom_counts = Counter(su.domain for su in sus)
        dom_heat: dict[str, int] = defaultdict(int)
        for su in sus:
            dom_heat[su.domain] += su.peak_heat
        best_dom = sorted(
            dom_counts.keys(),
            key=lambda d: (-dom_counts[d], -dom_heat[d], DOMAIN_ORDER.index(d) if d in DOMAIN_ORDER else 99),
        )[0]
        emergent_concepts.append(
            {
                "id": cid,
                "label": label,
                "domain": best_dom,
                "origin": "emergent",
                "keywords": [p, *p.split()],
                "story_keys": skeys,
            }
        )
        for sk in skeys:
            su = su_by_key[sk]
            if cid not in su.concepts:
                su.concepts.append(cid)
            if su.max_seed_score < 2.2:
                su.domain = best_dom

    # Fallback for any StoryUnit still without a concept -> domain's primary seed concept
    for su in story_units:
        if not su.concepts:
            fb = PILLAR_FALLBACK_CONCEPT.get(su.pillar, "policy-culture-work")
            su.concepts = [fb]
            su.domain = SEED_CONCEPT_MAP[fb].domain
            seed_members[fb].add(su.story_key)
        for it in su.items:
            it.domain = su.domain
            it.concepts = list(su.concepts)

    # Assemble all concept objects with lifecycle, sparklines, co-occurring concepts, and top entities
    concept_sus: dict[str, list[StoryUnit]] = defaultdict(list)
    for su in story_units:
        for cid in su.concepts:
            concept_sus[cid].append(su)

    all_concept_meta: list[dict[str, Any]] = [
        {
            "id": r.id,
            "label": r.label,
            "domain": r.domain,
            "origin": "seed",
            "keywords": list(r.keywords),
        }
        for r in SEED_CONCEPTS
    ] + [
        {
            "id": ec["id"],
            "label": ec["label"],
            "domain": ec["domain"],
            "origin": "emergent",
            "keywords": list(dict.fromkeys(ec["keywords"]))[:6],
        }
        for ec in emergent_concepts
    ]

    concepts_out: list[dict[str, Any]] = []
    cooccur: dict[str, Counter[str]] = defaultdict(Counter)
    for su in story_units:
        for i, c1 in enumerate(su.concepts):
            for c2 in su.concepts[i + 1 :]:
                cooccur[c1][c2] += 1
                cooccur[c2][c1] += 1

    # Also build entity-mediated concept relatedness so even single-concept stories have rich neighbors
    ent_to_concepts: dict[str, Counter[str]] = defaultdict(Counter)
    for su in story_units:
        for eid in su.entities:
            for cid in su.concepts:
                ent_to_concepts[eid][cid] += 1
    for eid, c_cnt in ent_to_concepts.items():
        if len(c_cnt) > 10:  # skip ultra-broad entities
            continue
        cids = sorted(c_cnt.keys())
        for i, c1 in enumerate(cids):
            for c2 in cids[i + 1 :]:
                cooccur[c1][c2] += min(c_cnt[c1], c_cnt[c2])
                cooccur[c2][c1] += min(c_cnt[c1], c_cnt[c2])

    for meta in all_concept_meta:
        cid = meta["id"]
        sus = concept_sus.get(cid, [])
        if not sus:
            continue
        all_dates = sorted({d for su in sus for d in su.dates})
        spark = [0] * n_buckets
        ent_cnt: Counter[str] = Counter()
        for su in sus:
            for d in su.dates:
                bi = bucket_index.get(d)
                if bi is not None:
                    spark[bi] += 1
            for eid in su.entities:
                ent_cnt[eid] += 1

        status, momentum = _compute_lifecycle(sus, latest_date, corpus_days, meta["origin"])
        top_ents = [e for e, _ in sorted(ent_cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:6]]
        rel_concepts = [
            c for c, _ in sorted(cooccur[cid].items(), key=lambda kv: (-kv[1], kv[0]))[:4]
            if c in concept_sus
        ]

        concepts_out.append(
            {
                "id": cid,
                "label": meta["label"],
                "domain": meta["domain"],
                "origin": meta["origin"],
                "status": status,
                "momentum": momentum,
                "story_count": len(sus),
                "item_count": sum(len(su.items) for su in sus),
                "day_count": len(all_dates),
                "first_seen": all_dates[0],
                "last_seen": all_dates[-1],
                "peak_heat": max(su.peak_heat for su in sus),
                "avg_heat": round(sum(su.peak_heat for su in sus) / len(sus)),
                "keywords": meta["keywords"],
                "spark": spark,
                "top_entities": top_ents,
                "cluster_ids": [],  # populated after clustering
                "related_concepts": rel_concepts,
            }
        )

    status_rank = {"surging": 0, "emerging": 1, "active": 2, "steady": 3, "cooling": 4}
    concepts_out.sort(key=lambda c: (status_rank.get(c["status"], 9), -c["story_count"], -c["peak_heat"], c["id"]))
    story_to_concepts = {su.story_key: su.concepts for su in story_units}
    return concepts_out, story_to_concepts


# ---------------------------------------------------------------------------
# Stage 4: Cross-Day Story Clustering (Sparse TF-IDF + Entity + UPGMA)
# ---------------------------------------------------------------------------


def _cluster_stories(
    story_units: list[StoryUnit],
    latest_date: dt.date,
    entity_name_map: dict[str, str],
) -> list[dict[str, Any]]:
    n_su = len(story_units)
    if n_su == 0:
        return []

    # Build weighted term frequencies (unigrams + bigrams) per Story Unit
    doc_tf: list[dict[str, float]] = []
    df: Counter[str] = Counter()
    ent_df: Counter[str] = Counter()

    for su in story_units:
        tf: dict[str, float] = defaultdict(float)
        fields = [
            (su.headline_text, 2.5),
            (su.body_text[:400], 1.5),
            (su.url_slug_text.replace("-", " "), 1.2),
        ]
        for text, weight in fields:
            toks = tokenize_words(text)
            for t in toks:
                tf[t] += weight
            for i in range(len(toks) - 1):
                bg = f"{toks[i]}_{toks[i + 1]}"
                tf[bg] += weight * 1.15
        doc_tf.append(tf)
        for term in tf:
            df[term] += 1
        for eid in set(su.entities):
            ent_df[eid] += 1

    idf = {t: math.log((n_su + 1.0) / (c + 1.0)) + 1.0 for t, c in df.items()}
    ent_idf = {e: math.log((n_su + 1.0) / (c + 1.0)) + 1.0 for e, c in ent_df.items()}

    # Normalized TF-IDF vectors + sparse inverted index on high-IDF terms & specific entities
    vecs: list[dict[str, float]] = []
    posting_terms: dict[str, list[int]] = defaultdict(list)
    posting_ents: dict[str, list[int]] = defaultdict(list)
    posting_ids: dict[str, list[int]] = defaultdict(list)

    for idx, su in enumerate(story_units):
        v: dict[str, float] = {}
        norm_sq = 0.0
        for term, raw_w in doc_tf[idx].items():
            w = raw_w * idf[term]
            v[term] = w
            norm_sq += w * w
        norm = math.sqrt(norm_sq) or 1.0
        for term in list(v.keys()):
            v[term] /= norm
            if idf[term] >= 2.2 and df[term] <= max(25, int(n_su * 0.12)):
                posting_terms[term].append(idx)
        vecs.append(v)

        for eid in su.entities:
            if eid not in UMBRELLA_ENTITIES and ent_idf.get(eid, 0.0) >= 3.2:
                posting_ents[eid].append(idx)
        for ik in su.identity_keys:
            posting_ids[ik].append(idx)

    # Candidate pairs via inverted indexes
    cand_pairs: set[tuple[int, int]] = set()
    for postings in (posting_terms, posting_ents, posting_ids):
        for idxs in postings.values():
            if len(idxs) < 2 or len(idxs) > 60:
                continue
            for i in range(len(idxs)):
                a = idxs[i]
                for j in range(i + 1, len(idxs)):
                    b = idxs[j]
                    cand_pairs.add((a, b) if a < b else (b, a))

    su_dates = [
        (dt.date.fromisoformat(su.first_date), dt.date.fromisoformat(su.last_date))
        for su in story_units
    ]
    su_spec_ents = [
        {e for e in su.entities if e not in UMBRELLA_ENTITIES and ent_idf.get(e, 0.0) >= 3.2}
        for su in story_units
    ]
    su_concepts = [set(su.concepts) for su in story_units]

    pair_sim: dict[tuple[int, int], float] = {}
    for a, b in sorted(cand_pairs):
        a0, a1 = su_dates[a]
        b0, b1 = su_dates[b]
        if a1 < b0:
            gap = (b0 - a1).days
        elif b1 < a0:
            gap = (a0 - b1).days
        else:
            gap = 0

        url_hit = bool(story_units[a].identity_keys & story_units[b].identity_keys)
        shared_ents = su_spec_ents[a] & su_spec_ents[b]
        generic_formats = {"gguf", "mcp", "lora", "mlx", "vllm", "ollama", "llama-cpp", "onnx"}
        has_ultra_ent = any(ent_idf.get(e, 0.0) >= 4.4 and e not in generic_formats for e in shared_ents)

        if gap > 21 and not url_hit and not has_ultra_ent:
            continue

        if url_hit:
            sim = 1.0
        else:
            va, vb = vecs[a], vecs[b]
            if len(va) > len(vb):
                va, vb = vb, va
            cos = sum(w * vb[t] for t, w in va.items() if t in vb)

            union_ents = su_spec_ents[a] | su_spec_ents[b]
            if union_ents and shared_ents:
                num = sum(ent_idf[e] ** 2 for e in shared_ents)
                den = sum(ent_idf[e] ** 2 for e in union_ents)
                esim = num / den if den else 0.0
            else:
                esim = 0.0

            # Guard: require real lexical overlap OR an ultra-specific non-format entity with a lexical floor
            if cos < 0.14 and not (has_ultra_ent and cos >= 0.05):
                continue

            c_bonus = 0.06 if ((cos >= 0.12 or esim > 0) and (su_concepts[a] & su_concepts[b])) else 0.0
            time_factor = math.exp(-gap / 14.0)
            sim = time_factor * (0.60 * cos + 0.34 * esim + c_bonus)

        if sim >= 0.28:
            pair_sim[(a, b)] = sim

    # Deterministic UPGMA (average-linkage) clustering
    clusters_mem: dict[int, list[int]] = {i: [i] for i in range(n_su)}
    active_ids: set[int] = set(range(n_su))

    # Adjacency map of active cluster IDs with positive pairwise similarity
    adj: dict[int, set[int]] = defaultdict(set)
    for a, b in pair_sim:
        adj[a].add(b)
        adj[b].add(a)

    def _sim(i: int, j: int) -> float:
        return pair_sim.get((i, j) if i < j else (j, i), 0.0)

    def _span_days(members: list[int]) -> int:
        f_d = min(su_dates[m][0] for m in members)
        l_d = max(su_dates[m][1] for m in members)
        return (l_d - f_d).days + 1

    # Maintain candidate cluster pairs via exact graph contraction
    while True:
        best_score = 0.0
        best_pair: tuple[int, int] | None = None
        checked: set[tuple[int, int]] = set()

        for cid_a in sorted(active_ids):
            mem_a = clusters_mem[cid_a]
            for cid_b in sorted(adj.get(cid_a, ())):
                if cid_b not in active_ids or cid_b == cid_a:
                    continue
                key = (cid_a, cid_b) if cid_a < cid_b else (cid_b, cid_a)
                if key in checked:
                    continue
                checked.add(key)
                mem_b = clusters_mem[cid_b]
                if len(mem_a) + len(mem_b) > 14:
                    continue
                if _span_days(mem_a + mem_b) > 30:
                    continue
                total_s = 0.0
                for ia in mem_a:
                    for ib in mem_b:
                        total_s += _sim(ia, ib)
                avg_s = total_s / (len(mem_a) * len(mem_b))
                if avg_s >= 0.30 and (
                    avg_s > best_score + 1e-12
                    or (abs(avg_s - best_score) <= 1e-12 and (best_pair is None or key < best_pair))
                ):
                    best_score = avg_s
                    best_pair = key

        if best_pair is None:
            break

        ca, cb = best_pair
        clusters_mem[ca] = sorted(clusters_mem[ca] + clusters_mem[cb])
        del clusters_mem[cb]
        active_ids.remove(cb)
        cb_nbs = adj.pop(cb, set())
        ca_nbs = (adj.get(ca, set()) | cb_nbs) - {ca, cb}
        ca_nbs = {nb for nb in ca_nbs if nb in active_ids}
        for nb in cb_nbs:
            if nb in active_ids and nb != ca:
                adj[nb].discard(cb)
                adj[nb].add(ca)
        adj[ca] = ca_nbs

    # Build StoryCluster outputs (emit only arcs with >=2 distinct dates OR >=2 Story Units)
    clusters_out: list[dict[str, Any]] = []
    used_cluster_ids: set[str] = set()

    for cid in sorted(active_ids):
        members = [story_units[i] for i in clusters_mem[cid]]
        distinct_dates = sorted({d for su in members for d in su.dates})
        if len(distinct_dates) < 2 and len(members) < 2:
            continue

        all_items: list[ItemRecord] = [it for su in members for it in su.items]

        def _anchor_score(it: ItemRecord) -> tuple[float, str]:
            is_fig = it.kind == "r" and it.rank == "figure"
            sc = (
                float(it.heat)
                + (16.0 if it.kind == "t" else (4.0 if (it.kind == "r" and not is_fig) else (-14.0 if is_fig else 0.0)))
                + 6.0 * it.family_count
                - (24.0 if _is_noisy_headline(it.headline) else 0.0)
            )
            return (-sc, it.uid)

        anchor_item = sorted(all_items, key=_anchor_score)[0]

        # Clean editorial cluster naming: prefer crisp anchor headline unless a high-coverage specific entity+phrase shines
        anchor_clean = _clean_headline_for_cluster(anchor_item.headline, 58)
        if len(members) == 1 or (not _is_noisy_headline(anchor_item.headline) and len(members) <= 2):
            title = anchor_clean
        else:
            ent_cov: Counter[str] = Counter()
            for su in members:
                for e in set(su.entities):
                    if e in UMBRELLA_ENTITIES and any(
                        SEED_ENTITY_MAP.get(other) and SEED_ENTITY_MAP[other].parent == e
                        for other in su.entities
                    ):
                        continue
                    ent_cov[e] += 1
            best_ent_id = ""
            best_ent_sc = 0.0
            for e, cnt in sorted(ent_cov.items()):
                cov = cnt / len(members)
                if cov >= 0.60:
                    sc = cov * ent_idf.get(e, 1.0) * (1.25 if e not in UMBRELLA_ENTITIES else 0.85)
                    if sc > best_ent_sc:
                        best_ent_sc = sc
                        best_ent_id = e

            phrase_cov: Counter[str] = Counter()
            phrase_surf: dict[str, Counter[str]] = defaultdict(Counter)
            for su in members:
                seen_p: set[str] = set()
                for np, sp in _extract_candidate_phrases(su):
                    if np not in seen_p:
                        seen_p.add(np)
                        phrase_cov[np] += 1
                        phrase_surf[np][sp] += 1

            best_phrase = ""
            best_p_sc = 0.0
            ent_name_low = entity_name_map.get(best_ent_id, "").lower()
            for np, cnt in sorted(phrase_cov.items()):
                cov = cnt / len(members)
                if cov >= 0.55 and (not ent_name_low or np != ent_name_low):
                    sc = cov * (1.2 if " " in np else 0.95) * (1.0 + 0.04 * len(np))
                    if sc > best_p_sc:
                        best_p_sc = sc
                        best_phrase = np

            if best_ent_id and best_phrase:
                e_lbl = entity_name_map.get(best_ent_id, best_ent_id)
                p_lbl = _format_phrase_title(
                    sorted(phrase_surf[best_phrase].items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
                )
                if e_lbl.lower() in p_lbl.lower():
                    title = p_lbl
                else:
                    title = f"{e_lbl}: {p_lbl}"
            else:
                title = anchor_clean

        title = _clean_headline_for_cluster(title, 62)

        # Unique deterministic cluster ID
        base_id = f"arc-{slugify(title, 36)}"
        cl_id = base_id
        suffix = 2
        while cl_id in used_cluster_ids:
            cl_id = f"{base_id}-{suffix}"
            suffix += 1
        used_cluster_ids.add(cl_id)

        first_d = distinct_dates[0]
        last_d = distinct_dates[-1]
        day_span = (dt.date.fromisoformat(last_d) - dt.date.fromisoformat(first_d)).days + 1
        recency = (latest_date - dt.date.fromisoformat(last_d)).days
        age = (latest_date - dt.date.fromisoformat(first_d)).days
        if age <= 2 and recency == 0:
            status = "breaking"
        elif recency <= 3:
            status = "active"
        else:
            status = "cooling"

        dom_cnt = Counter(su.domain for su in members)
        best_dom = sorted(
            dom_cnt.keys(),
            key=lambda d: (-dom_cnt[d], DOMAIN_ORDER.index(d) if d in DOMAIN_ORDER else 99),
        )[0]
        conc_cnt = Counter(c for su in members for c in su.concepts)
        top_concepts = [c for c, _ in sorted(conc_cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:4]]
        ent_all = Counter(e for su in members for e in su.entities)
        top_entities = [e for e, _ in sorted(ent_all.items(), key=lambda kv: (-kv[1], kv[0]))[:6]]

        timeline_entries: list[dict[str, Any]] = []
        by_date_story: dict[tuple[str, str], list[ItemRecord]] = defaultdict(list)
        for su in members:
            su.cluster_id = cl_id
            for it in su.items:
                it.cluster_id = cl_id
                by_date_story[(it.date, su.story_key)].append(it)

        kind_ord = {"t": 0, "r": 1, "a": 2}
        for (d_str, _), day_items in sorted(by_date_story.items()):
            day_items.sort(key=lambda x: (kind_ord.get(x.kind, 9), -x.heat, x.uid))
            best = day_items[0]
            timeline_entries.append(
                {
                    "d": best.date,
                    "k": best.kind,
                    "id": best.local_id,
                    "ip": best.item_param,
                    "r": best.rank,
                    "h": best.heat,
                    "hl": best.headline,
                }
            )
        timeline_entries.sort(key=lambda x: (x["d"], -x["h"], x["id"]))

        clusters_out.append(
            {
                "id": cl_id,
                "title": title,
                "summary": _clean_snippet(anchor_item.why or anchor_item.detail, anchor_item.headline, 120),
                "domain": best_dom,
                "status": status,
                "first_date": first_d,
                "last_date": last_d,
                "day_span": day_span,
                "edition_dates": distinct_dates,
                "story_count": len(members),
                "item_count": len(all_items),
                "peak_heat": max(su.peak_heat for su in members),
                "concepts": top_concepts,
                "entities": top_entities,
                "timeline": timeline_entries,
            }
        )

    # Disambiguate any duplicate cluster titles deterministically (e.g., Qwen4-35B-A3B vs GGUF variants)
    title_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for cl in clusters_out:
        title_groups[cl["title"].lower()].append(cl)
    for grp in title_groups.values():
        if len(grp) <= 1:
            continue
        grp.sort(key=lambda c: (-c["peak_heat"], -len(c["edition_dates"]), c["id"]))
        for idx, cl in enumerate(grp):
            if idx == 0:
                continue
            tl_text = " ".join(x["hl"].lower() for x in cl["timeline"])
            if "gguf" in tl_text or "abliterated" in tl_text or "uncensored" in tl_text:
                cl["title"] = f"{cl['title']} (GGUF & Quantized)"
            else:
                cl["title"] = f"{cl['title']} ({cl['first_date'][5:]}–{cl['last_date'][5:]})"

    st_ord = {"breaking": 0, "active": 1, "cooling": 2}
    clusters_out.sort(
        key=lambda cl: (
            st_ord.get(cl["status"], 9),
            -len(cl["edition_dates"]),
            -cl["peak_heat"],
            -int(cl["last_date"].replace("-", "")),
            cl["id"],
        ),
    )
    return clusters_out


# ---------------------------------------------------------------------------
# Public Builder API
# ---------------------------------------------------------------------------


def build_ontology(records: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build deterministic (ontology_payload, items_payload) from loaded edition records."""
    if not records:
        empty = {"schema_version": "1.0", "counts": {}, "domains": [], "concepts": [], "clusters": [], "entities": [], "editions": []}
        return empty, {"schema_version": "1.0", "concept_keys": [], "entity_keys": [], "cluster_keys": [], "items": []}

    ordered = sorted(records, key=lambda r: r["date"])
    earliest_str = ordered[0]["date"]
    latest_str = ordered[-1]["date"]
    earliest_d = dt.date.fromisoformat(earliest_str)
    latest_d = dt.date.fromisoformat(latest_str)
    generated_at = str(ordered[-1]["doc"].get("generated_at") or f"{latest_str}T08:00:00Z")

    # Timeline buckets: daily up to 60 editions, ISO-week thereafter
    use_weekly = len(ordered) > 60
    buckets: list[str] = []
    bucket_index: dict[str, int] = {}
    pulse_series: list[int] = []

    if not use_weekly:
        for idx, r in enumerate(ordered):
            buckets.append(r["date"])
            bucket_index[r["date"]] = idx
            pulse_series.append(int(r["doc"]["masthead"]["pulse_index"]))
    else:
        wk_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in ordered:
            if "iso_year" in r and "iso_week" in r:
                iy, iw = int(r["iso_year"]), int(r["iso_week"])
            else:
                d_obj = r.get("date_obj") or dt.date.fromisoformat(r["date"])
                iy, iw, _ = d_obj.isocalendar()
            wk_lbl = f"{iy}-W{iw:02d}"
            wk_groups[wk_lbl].append(r)
        for idx, wk_lbl in enumerate(sorted(wk_groups.keys())):
            buckets.append(wk_lbl)
            grp = wk_groups[wk_lbl]
            pulse_series.append(round(sum(int(x["doc"]["masthead"]["pulse_index"]) for x in grp) / len(grp)))
            for x in grp:
                bucket_index[x["date"]] = idx

    n_buckets = len(buckets)

    # Run 4-layer pipeline
    items, story_units = _ingest_items(ordered)
    entities_out, _ = _extract_entities(story_units, bucket_index, n_buckets)
    entity_name_map = {e["id"]: e["name"] for e in entities_out}
    concepts_out, _ = _infer_concepts(story_units, latest_d, earliest_d, bucket_index, n_buckets)
    clusters_out = _cluster_stories(story_units, latest_d, entity_name_map)

    # Back-populate cross-references (concept.cluster_ids, entity.domains/concepts/cluster_ids)
    concept_map = {c["id"]: c for c in concepts_out}
    entity_map = {e["id"]: e for e in entities_out}

    for cl in clusters_out:
        for cid in cl["concepts"]:
            if cid in concept_map and cl["id"] not in concept_map[cid]["cluster_ids"]:
                concept_map[cid]["cluster_ids"].append(cl["id"])
        for eid in cl["entities"]:
            if eid in entity_map and cl["id"] not in entity_map[eid]["cluster_ids"]:
                entity_map[eid]["cluster_ids"].append(cl["id"])

    ent_doms: dict[str, Counter[str]] = defaultdict(Counter)
    ent_concs: dict[str, Counter[str]] = defaultdict(Counter)
    for su in story_units:
        for eid in su.entities:
            ent_doms[eid][su.domain] += 1
            for cid in su.concepts:
                ent_concs[eid][cid] += 1

    for e in entities_out:
        eid = e["id"]
        e["domains"] = [d for d, _ in sorted(ent_doms[eid].items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
        e["concepts"] = [c for c, _ in sorted(ent_concs[eid].items(), key=lambda kv: (-kv[1], kv[0]))[:4]]

    # Domain summaries
    dom_sus: dict[str, list[StoryUnit]] = defaultdict(list)
    for su in story_units:
        dom_sus[su.domain].append(su)

    domains_out: list[dict[str, Any]] = []
    for dspec in DOMAINS:
        did = dspec["id"]
        sus = dom_sus.get(did, [])
        spark = [0] * n_buckets
        for su in sus:
            for d in su.dates:
                bi = bucket_index.get(d)
                if bi is not None:
                    spark[bi] += 1
        d_concepts = [c["id"] for c in concepts_out if c["domain"] == did]
        domains_out.append(
            {
                "id": did,
                "label": dspec["label"],
                "short": dspec["short"],
                "colors": dspec["colors"],
                "story_count": len(sus),
                "item_count": sum(len(su.items) for su in sus),
                "concept_ids": d_concepts,
                "spark": spark,
            }
        )

    # Compact editions directory (newest first for date picker & search)
    editions_out: list[dict[str, Any]] = []
    for r in reversed(ordered):
        doc = r["doc"]
        mh = doc["masthead"]
        hero = sorted(doc["trends"], key=lambda t: int(t["rank"]))[0]
        editions_out.append(
            {
                "d": r["date"],
                "n": int(doc.get("edition_number", 1)),
                "p": int(mh["pulse_index"]),
                "b": str(mh["pulse_band"]),
                "m": str(mh["mood_label"]),
                "dp": str(mh.get("dominant_pillar") or "industry"),
                "hl": str(hero.get("headline") or ""),
                "tg": str(mh.get("tagline") or ""),
            }
        )

    # Build compact integer-indexed items-index.json (ip derived client-side from k + id)
    concept_keys = [c["id"] for c in concepts_out]
    entity_keys = [e["id"] for e in entities_out]
    cluster_keys = [cl["id"] for cl in clusters_out]
    c_idx = {k: i for i, k in enumerate(concept_keys)}
    e_idx = {k: i for i, k in enumerate(entity_keys)}
    cl_idx = {k: i for i, k in enumerate(cluster_keys)}

    items_out: list[dict[str, Any]] = []
    kind_ord = {"t": 0, "r": 1, "a": 2}
    for it in sorted(items, key=lambda x: (x.date, kind_ord.get(x.kind, 9), -(x.heat), x.uid), reverse=False):
        row: dict[str, Any] = {
            "d": it.date,
            "k": it.kind,
            "id": it.local_id,
            "r": it.rank,
            "p": it.pillar,
            "dom": it.domain,
            "h": it.heat,
            "hl": it.headline,
            "c": [c_idx[c] for c in it.concepts if c in c_idx],
            "e": [e_idx[e] for e in it.entities if e in e_idx],
            "cl": cl_idx[it.cluster_id] if it.cluster_id in cl_idx else None,
        }
        w_clean = _clean_snippet(it.why or it.detail, "", 120)
        if w_clean:
            row["w"] = w_clean
        if it.metric:
            row["m"] = it.metric
        items_out.append(row)
    items_out.reverse()

    ontology_payload = {
        "schema_version": "1.0",
        "generated_at": generated_at,
        "latest_date": latest_str,
        "earliest_date": earliest_str,
        "counts": {
            "editions": len(ordered),
            "items": len(items_out),
            "stories": len(story_units),
            "domains": len(domains_out),
            "concepts": len(concepts_out),
            "emergent_concepts": sum(1 for c in concepts_out if c["origin"] == "emergent"),
            "clusters": len(clusters_out),
            "entities": len(entities_out),
        },
        "item_shards": ["assets/items-index.json"],
        "timeline": {
            "bucket_mode": "week" if use_weekly else "day",
            "buckets": buckets,
            "pulse": pulse_series,
        },
        "domains": domains_out,
        "concepts": concepts_out,
        "clusters": clusters_out,
        "entities": entities_out,
        "editions": editions_out,
    }

    items_payload = {
        "schema_version": "1.0",
        "generated_at": generated_at,
        "concept_keys": concept_keys,
        "entity_keys": entity_keys,
        "cluster_keys": cluster_keys,
        "items": items_out,
    }
    return ontology_payload, items_payload


def _item_param_for(kind: str, local_id: str) -> str:
    prefix = "trend" if kind == "t" else ("radar" if kind == "r" else "ambient")
    return f"{prefix}:{local_id}"


def build_edition_ontology_slice(
    date: str,
    ontology_payload: dict[str, Any],
    items_payload: dict[str, Any],
) -> dict[str, Any]:
    """Return a tiny per-edition inline lookup map so the broadsheet drawer shows ontology tags instantly."""
    c_keys = items_payload.get("concept_keys") or []
    e_keys = items_payload.get("entity_keys") or []
    cl_keys = items_payload.get("cluster_keys") or []

    c_labels = {c["id"]: {"l": c["label"], "dom": c["domain"], "st": c["status"]} for c in ontology_payload.get("concepts") or []}
    e_labels = {e["id"]: {"n": e["name"], "t": e["type"]} for e in ontology_payload.get("entities") or []}
    cl_meta = {
        cl["id"]: {
            "t": cl["title"],
            "dom": cl["domain"],
            "st": cl["status"],
            "span": cl["day_span"],
            "n": cl["item_count"],
            "dates": cl["edition_dates"],
            "tl": [
                {"d": x["d"], "ip": x["ip"], "h": x["h"], "hl": x["hl"], "r": x["r"], "k": x["k"]}
                for x in cl["timeline"]
            ],
        }
        for cl in ontology_payload.get("clusters") or []
    }

    item_map: dict[str, dict[str, Any]] = {}
    used_c: set[str] = set()
    used_e: set[str] = set()
    used_cl: set[str] = set()

    for it in items_payload.get("items") or []:
        if it["d"] != date:
            continue
        cids = [c_keys[i] for i in it["c"] if 0 <= i < len(c_keys)]
        eids = [e_keys[i] for i in it["e"] if 0 <= i < len(e_keys)]
        clid = cl_keys[it["cl"]] if it["cl"] is not None and 0 <= it["cl"] < len(cl_keys) else None
        used_c.update(cids)
        used_e.update(eids)
        if clid:
            used_cl.add(clid)
        ip = _item_param_for(str(it["k"]), str(it["id"]))
        item_map[ip] = {
            "dom": it["dom"],
            "c": cids,
            "e": eids[:5],
            "cl": clid,
        }

    return {
        "items": item_map,
        "concepts": {cid: c_labels[cid] for cid in sorted(used_c) if cid in c_labels},
        "entities": {eid: e_labels[eid] for eid in sorted(used_e) if eid in e_labels},
        "clusters": {clid: cl_meta[clid] for clid in sorted(used_cl) if clid in cl_meta},
    }


def write_ontology_artifacts(
    records: list[dict[str, Any]],
    out_dir: Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build and write minified assets/ontology.json & assets/items-index.json."""
    target = (out_dir or site_root()).resolve()
    assets_dir = target / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    ontology_payload, items_payload = build_ontology(records)
    (assets_dir / "ontology.json").write_text(
        json.dumps(ontology_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    (assets_dir / "items-index.json").write_text(
        json.dumps(items_payload, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    return ontology_payload, items_payload


def _load_records_cli() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for day, json_path in list_committed_editions():
        doc = json.loads(json_path.read_text(encoding="utf-8"))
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
                "src_dir": json_path.parent,
                "doc": doc,
            }
        )
    records.sort(key=lambda r: r["date"])
    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build evolving ontology & item search index.")
    parser.add_argument("--output", help="Output directory (defaults to _site/)")
    parser.add_argument("--stats", action="store_true", help="Print detailed ontology summary")
    args = parser.parse_args(argv)

    records = _load_records_cli()
    out = Path(args.output).expanduser().resolve() if args.output else None
    ont, items = write_ontology_artifacts(records, out_dir=out)
    ont_bytes = len(json.dumps(ont, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    itm_bytes = len(json.dumps(items, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    print(f"ONTOLOGY_BUILT: counts={ont['counts']} bytes={ont_bytes}+{itm_bytes}={ont_bytes + itm_bytes}")
    if args.stats:
        print("\n=== CONCEPTS ===")
        for c in ont["concepts"]:
            print(
                f"  [{c['domain']:10}] ({c['origin']:8} / {c['status']:8} m={c['momentum']:<4}) "
                f"{c['label']:<38} stories={c['story_count']:<3} days={c['day_count']:<2} "
                f"({c['first_seen']}..{c['last_seen']})"
            )
        print("\n=== TOP CLUSTERS ===")
        for cl in ont["clusters"][:20]:
            print(
                f"  [{cl['domain']:10}] ({cl['status']:8}) {cl['title']:<54} "
                f"stories={cl['story_count']:<2} days={len(cl['edition_dates']):<2} "
                f"span={cl['day_span']:<2}d ({cl['first_date']}..{cl['last_date']}) H{cl['peak_heat']}"
            )
        print("\n=== TOP ENTITIES ===")
        for e in ont["entities"][:20]:
            print(
                f"  [{e['type']:6}] ({e['origin']:8}) {e['name']:<22} "
                f"stories={e['story_count']:<3} days={e['day_count']:<2} H{e['peak_heat']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
