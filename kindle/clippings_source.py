"""Kindle clippings TSV (clippings_full.tsv) from the private backup repo — read-only view.

This is the Kindle-side *upstream* the on-device pipeline pushes to GitHub. The canonical store is
the Notion Clippings DB (which also holds paper clippings and can differ: skip_existing, re-keyed
empty-author books, Bible rendering blacklist — reading_manager/HANDOVER.md §8-0). Use this for a
quick per-book view only; for clip identity/dedup use kindle/keys.py, not a new key.

Fetched with the user's `gh` login (no token handling here); cached under ~/.cache/kindle_mgr/.
"""
from __future__ import annotations

import os
import subprocess
from collections import defaultdict
from pathlib import Path

REPO = os.environ.get("KINDLE_BACKUP_REPO", "jaewookahn/kindle-clippings-backup")
TSV_PATH = "clippings_full.tsv"
CACHE = Path.home() / ".cache" / "kindle_mgr" / "clippings_full.tsv"


def _unescape(v: str) -> str:
    out, i = [], 0
    while i < len(v):
        c = v[i]
        if c == "\\" and i + 1 < len(v):
            n = v[i + 1]
            out.append({"n": "\n", "t": "\t", "\\": "\\"}.get(n, "\\" + n))
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def parse_tsv(text: str) -> list[dict]:
    lines = text.splitlines()
    if not lines:
        return []
    header = lines[0].split("\t")
    rows = []
    for line in lines[1:]:
        if not line.strip():
            continue
        cols = line.split("\t")
        cols += [""] * (len(header) - len(cols))
        rows.append({h: _unescape(c) for h, c in zip(header, cols)})
    return rows


def fetch(refresh: bool = True) -> tuple[list[dict], str]:
    """Return (rows, source). Falls back to the cache when gh/network fails."""
    if refresh:
        try:
            raw = subprocess.run(
                ["gh", "api", "-H", "Accept: application/vnd.github.raw", f"repos/{REPO}/contents/{TSV_PATH}"],
                capture_output=True, check=True, timeout=60).stdout
            CACHE.parent.mkdir(parents=True, exist_ok=True)
            CACHE.write_bytes(raw)
            return parse_tsv(raw.decode("utf-8")), "GitHub"
        except (OSError, subprocess.SubprocessError):
            pass
    if CACHE.exists():
        return parse_tsv(CACHE.read_text(encoding="utf-8")), "캐시"
    return [], "없음"


def by_book(rows: list[dict]) -> dict[str, dict]:
    """asin (= cc.db p_cdeKey) → {"title", "author", "clips": [...] (chronological)}."""
    books: dict[str, dict] = defaultdict(lambda: {"title": "", "author": "", "clips": []})
    for r in rows:
        b = books[r.get("asin", "")]
        b["title"] = b["title"] or r.get("title", "")
        b["author"] = b["author"] or r.get("author", "")
        b["clips"].append(r)
    for b in books.values():
        b["clips"].sort(key=lambda r: int(r.get("raw_start") or 0))
    return dict(books)


def last_upload() -> str:
    """ISO time of the latest commit touching the TSV (pipeline heartbeat)."""
    try:
        out = subprocess.run(["gh", "api", f"repos/{REPO}/commits?path={TSV_PATH}&per_page=1",
                              "--jq", ".[0].commit.committer.date"],
                             capture_output=True, text=True, check=True, timeout=30).stdout.strip()
        return out
    except (OSError, subprocess.SubprocessError):
        return ""


def last_actions() -> list[dict]:
    try:
        out = subprocess.run(["gh", "run", "list", "--repo", REPO, "-L", "5",
                              "--json", "status,conclusion,createdAt,displayTitle"],
                             capture_output=True, text=True, check=True, timeout=30).stdout
        import json
        return json.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
