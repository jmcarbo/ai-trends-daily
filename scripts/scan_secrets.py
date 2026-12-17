#!/usr/bin/env python3
"""Detect credentials in tracked files and in git history.

Design rules:
- Never print the matching line, only the location.
- Treat binary files as text so a token pasted into a PNG or a NUL-containing
  file cannot hide.
- Check the exact values from .secrets/ as well as generic patterns, because a
  leaked client secret does not have to look like a LinkedIn token.
- Include unreachable commits (git fsck) so a reset or force-push cannot hide a
  leaked value.
- Exit 0 when clean, 1 when findings exist, 2 on tooling errors.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# POSIX ERE: git grep runs these with -i against every tracked file/commit.
PATTERNS = [
    r"AQV[A-Za-z0-9_-]{60,}",
    r"gh[pousr]_[A-Za-z0-9]{36,}",
    r"github_pat_[A-Za-z0-9_]{60,}",
    r"AKIA[0-9A-Z]{16}",
    r"AIza[0-9A-Za-z_-]{35}",
    r"sk-ant-[A-Za-z0-9_-]{20,}",
    r"sk-[A-Za-z0-9_-]{20,}",
    r"xox[baprs]-[A-Za-z0-9-]{10,}",
    r"FlyV1[[:space:]]+fm2_[A-Za-z0-9+/=_-]{40,}",
    r"fm2_[A-Za-z0-9+/=_-]{40,}",
    r"fo1_[A-Za-z0-9_-]{32,}",
    r"fm1[ar]_[A-Za-z0-9+/=_-]{40,}",
    r"-----BEGIN (RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----",
    r"""(client_secret|clientsecret|access_token|accesstoken|refresh_token|api_key|apikey|password|passwd)[[:space:]]*[:=][[:space:]]*["']?[A-Za-z0-9_/+=-]{16,}""",
]

SECRET_FILES = ("linkedin-token.json", "linkedin-app.json")


def _git(args: list[str], root: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


def _patterns_file() -> str:
    handle = tempfile.NamedTemporaryFile("w", suffix=".patterns", delete=False, encoding="utf-8")
    handle.write("\n".join(PATTERNS))
    handle.write("\n")
    handle.close()
    return handle.name


def _known_secret_values(root: Path) -> list[str]:
    values: list[str] = []
    for name in SECRET_FILES:
        path = root / ".secrets" / name
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for key in ("accessToken", "clientSecret"):
            value = data.get(key)
            if isinstance(value, str) and len(value) >= 20:
                values.append(value)

    # CI has no .secrets/; still check live tokens when provided in env.
    for env_name in (
        "LINKEDIN_ACCESS_TOKEN",
        "SPRITE_TRIGGER_TOKEN",
        "FLY_API_TOKEN",
        "FLY_ACCESS_TOKEN",
        "SPRITE_TOKEN",
        "GITHUB_TOKEN",
        "GH_TOKEN",
        "GEMINI_API_KEY",
        "OLLAMA_API_KEY",
    ):
        env_val = os.environ.get(env_name, "")
        if len(env_val) >= 20:
            values.append(env_val)
    return sorted(set(values))


def _grep(
    patterns_path: str,
    root: Path,
    revs: list[str] | None,
    *,
    fixed: bool = False,
    stdin_patterns: str | None = None,
) -> list[str]:
    mode = "-F" if fixed else "-E"
    matches: list[str] = []
    chunks = [revs[i : i + 40] for i in range(0, len(revs), 40)] if revs else [[]]
    for chunk in chunks:
        if stdin_patterns is not None:
            result = subprocess.run(
                ["git", "grep", "-a", "-i", "-n", mode, "-f", "-", *chunk, "--", "."],
                cwd=root,
                input=stdin_patterns,
                capture_output=True,
                text=True,
                check=False,
            )
        else:
            result = _git(["grep", "-a", "-i", "-n", mode, "-f", patterns_path, *chunk, "--", "."], root)
        if result.returncode not in (0, 1):
            raise RuntimeError(result.stderr.strip() or "git grep failed")
        if result.stdout:
            matches.extend(line for line in result.stdout.splitlines() if line.strip())
    return matches


def _known_findings(root: Path, revs: list[str] | None) -> list[str]:
    values = _known_secret_values(root)
    if not values:
        return []
    # Pass live secret values over stdin (-f -) so they are never materialized on disk.
    return _grep("-", root, revs, fixed=True, stdin_patterns="\n".join(values) + "\n")


def _location(line: str, *, history: bool) -> str:
    if history:
        rev, _, rest = line.partition(":")
        path = rest.split(":", 1)[0]
        return f"history {rev[:12]}:{path}"
    path = line.partition(":")[0]
    return path


def scan_tree(root: Path = REPO_ROOT) -> list[str]:
    findings: list[str] = []
    patterns_path = _patterns_file()
    try:
        for line in _grep(patterns_path, root, None):
            findings.append(f"credential-pattern in {_location(line, history=False)}")
    finally:
        Path(patterns_path).unlink(missing_ok=True)

    for line in _known_findings(root, None):
        findings.append(f"known-secret in {_location(line, history=False)}")

    tracked = _git(["ls-files", ".secrets"], root).stdout.strip()
    if tracked:
        findings.append(f"tracked secret directory: {tracked.splitlines()[0]}")

    return sorted(set(findings))


def _fsck_objects(root: Path) -> tuple[list[str], list[str]]:
    commits: set[str] = set()
    blobs: set[str] = set()
    fsck = _git(["fsck", "--unreachable", "--no-reflogs"], root)
    for line in fsck.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] in ("dangling", "unreachable") and parts[1] in ("commit", "blob"):
            (commits if parts[1] == "commit" else blobs).add(parts[2])
    return sorted(commits), sorted(blobs)


def _python_patterns() -> list[re.Pattern[str]]:
    # POSIX character classes do not exist in Python's re.
    return [re.compile(pattern.replace("[[:space:]]", r"\s"), re.IGNORECASE) for pattern in PATTERNS]


def _scan_dangling_blobs(root: Path, blobs: list[str]) -> list[str]:
    findings: list[str] = []
    patterns = _python_patterns()
    known = [value.encode() for value in _known_secret_values(root)]
    for sha in blobs:
        result = subprocess.run(
            ["git", "cat-file", "-p", sha], cwd=root, capture_output=True, check=False
        )
        if result.returncode != 0:
            continue
        text = result.stdout.decode("latin-1", errors="replace")
        if any(pattern.search(text) for pattern in patterns) or any(value in result.stdout for value in known):
            findings.append(f"credential-pattern in dangling blob {sha[:12]}")
    return findings


def scan_history(root: Path = REPO_ROOT) -> list[str]:
    unreachable_commits, dangling_blobs = _fsck_objects(root)
    revs = sorted(set(filter(None, _git(["rev-list", "--all", "--reflog"], root).stdout.splitlines())) | set(unreachable_commits))
    if not revs and not dangling_blobs:
        return []

    findings: list[str] = _scan_dangling_blobs(root, dangling_blobs)
    if revs:
        patterns_path = _patterns_file()
        try:
            for line in _grep(patterns_path, root, revs):
                findings.append(f"credential-pattern in {_location(line, history=True)}")
        finally:
            Path(patterns_path).unlink(missing_ok=True)

        for line in _known_findings(root, revs):
            findings.append(f"known-secret in {_location(line, history=True)}")

    return sorted(set(findings))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan tracked files and git history for credentials.")
    parser.add_argument("--fast", action="store_true", help="skip git history")
    args = parser.parse_args(argv)

    try:
        findings = scan_tree()
        if not args.fast:
            findings.extend(scan_history())
    except Exception as exc:  # noqa: BLE001 - report tooling failures distinctly
        print(f"SECRET_SCAN_ERROR: {exc}", file=sys.stderr)
        return 2

    findings = sorted(set(findings))
    if findings:
        for finding in findings:
            print(f"LEAK: {finding}", file=sys.stderr)
        print(f"SECRET_SCAN: FAIL ({len(findings)} finding(s))", file=sys.stderr)
        return 1

    scope = "tracked files" if args.fast else "tracked files and full history"
    print(f"SECRET_SCAN: PASS ({scope})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
