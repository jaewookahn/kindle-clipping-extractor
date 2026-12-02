#!/usr/bin/env python3
"""Sync on-device clippings_full.tsv directly to Notion Clippings DB + Books DB.

Designed to run both locally and inside GitHub Actions (zero Kindle / Calibre
dependency; requires only `requests`).
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Set

# Ensure sibling `kindle/` package is importable whether run from repo root or sync/
_HERE = Path(__file__).resolve().parent
for _cand in (_HERE, _HERE.parent):
    if (_cand / "kindle").is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from kindle.clippings_db import diff_against_notion, upsert_clippings
from kindle.keys import book_key
from kindle.models import Clipping
from kindle.notion_export import _NotionAPI, _clean_id

_TYPE_MAP = {
    "HIGHLIGHT": "highlight",
    "NOTE": "note",
    "BOOKMARK": "bookmark",
}


def _unesc_tsv(s: str) -> str:
    out: List[str] = []
    i = 0
    n = len(s)
    while i < n:
        if s[i] == "\\" and i + 1 < n:
            nxt = s[i + 1]
            if nxt == "n":
                out.append("\n")
                i += 2
                continue
            if nxt == "t":
                out.append("\t")
                i += 2
                continue
            if nxt == "\\":
                out.append("\\")
                i += 2
                continue
        out.append(s[i])
        i += 1
    return "".join(out)


def parse_full_tsv(tsv_path: Path) -> List[Clipping]:
    """Parse clippings_full.tsv produced by ksdk_extract_full.py into Clipping objects."""
    lines = tsv_path.read_text(encoding="utf-8").splitlines()
    if not lines:
        return []
    start_idx = 1 if lines[0].startswith("type\tasin\t") else 0
    clips: List[Clipping] = []

    for line in lines[start_idx:]:
        cols = line.split("\t")
        if len(cols) < 15:
            continue
        ctype = _TYPE_MAP.get(cols[0].strip().upper())
        if not ctype:
            continue

        asin = cols[1].strip()
        title = _unesc_tsv(cols[2]).strip()
        author = _unesc_tsv(cols[3]).strip()
        page_s = cols[4].strip()
        kl_s = cols[5].strip()
        kl_e = cols[6].strip()
        raw_s = cols[7].strip()
        chapter = _unesc_tsv(cols[9]).strip() or None
        created_ms = int(cols[10]) if cols[10].strip().isdigit() else 0
        color = _unesc_tsv(cols[12]).strip()
        text = _unesc_tsv(cols[13]).strip()
        note = _unesc_tsv(cols[14]).strip()

        if not title:
            continue  # Unmatched book without title -> skip safely

        if ctype == "note":
            content = note
        elif ctype == "bookmark":
            content = ""
        else:
            if not text:
                continue  # §6.1.1 body guard: never upload empty highlight shells
            content = f"[{color}] {text}" if color else text

        page = int(page_s) if page_s.isdigit() else None
        loc_s = int(kl_s) if kl_s.isdigit() else None
        loc_e = None if ctype == "bookmark" else (int(kl_e) if kl_e.isdigit() else None)
        char_s = int(raw_s) if raw_s.isdigit() else None

        added = None
        if 0 < created_ms <= 4_000_000_000_000:
            added = (
                datetime.fromtimestamp(created_ms / 1000.0, tz=timezone.utc)
                .astimezone()
                .strftime("%Y-%m-%d %H:%M:%S")
            )

        clips.append(
            Clipping(
                book_title=title,
                author=author,
                clip_type=ctype,
                page=page,
                location_start=loc_s,
                location_end=loc_e,
                added_date=added,
                content=content,
                source_file=asin,
                chapter=chapter,
                char_start=char_s,
                kl_converted=loc_s is not None,
            )
        )
    return clips


def _existing_empty_author_books(token: str, books_db: str) -> Set[str]:
    """Return book_keys of existing Books DB rows whose author was ingested empty.

    Prevents duplicate book/clipping rows when an older ingest had empty author
    (e.g., '벨킨 이야기, 스페이드 여왕') while KFX metadata now provides the author.
    """
    api = _NotionAPI(token)
    empty_bks: Set[str] = set()
    cursor = None
    while True:
        body: Dict[str, object] = {"page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        r = api.post(f"/databases/{_clean_id(books_db)}/query", json=body)
        if r.status_code >= 400:
            return empty_bks
        data = r.json()
        for page in data.get("results", []):
            props = page.get("properties", {})

            def _plain(prop_name: str) -> str:
                arr = (
                    props.get(prop_name, {}).get("title")
                    or props.get(prop_name, {}).get("rich_text")
                    or []
                )
                return "".join(x.get("plain_text", "") for x in arr).strip()

            bk = _plain("Book Key")
            auth = _plain("Author") or _plain("Kindle Author")
            if bk and not auth:
                empty_bks.add(bk)
        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")
    return empty_bks


def reconcile_legacy_empty_authors(clips: List[Clipping], token: str, books_db: str) -> int:
    """Align author='' on books that already exist in Books DB with empty author."""
    empty_bks = _existing_empty_author_books(token, books_db)
    if not empty_bks:
        return 0
    aligned = 0
    for c in clips:
        if c.author and book_key(c.book_title, "") in empty_bks:
            c.author = ""
            aligned += 1
    return aligned


def main() -> int:
    ap = argparse.ArgumentParser(description="Sync clippings_full.tsv to Notion Clippings/Books DB")
    ap.add_argument("tsv", help="Path to clippings_full.tsv")
    ap.add_argument("--dry-run", action="store_true", help="Read-only diff against Notion")
    ap.add_argument("--update-existing", action="store_true", help="Also PATCH existing Clip Keys")
    ap.add_argument("--no-render", action="store_true", help="Skip book page body rendering")
    ap.add_argument("--book", default=None, help="Only sync books whose title contains this substring")
    args = ap.parse_args()

    token = os.environ.get("NOTION_TOKEN", "").strip()
    clippings_db = os.environ.get("NOTION_CLIPPINGS_DB", "").strip()
    books_db = os.environ.get("NOTION_BOOKS_DB", "").strip()
    if not token or not clippings_db or not books_db:
        print(
            "ERROR: NOTION_TOKEN, NOTION_CLIPPINGS_DB, NOTION_BOOKS_DB env vars are required.",
            file=sys.stderr,
        )
        return 1

    tsv_path = Path(args.tsv)
    if not tsv_path.exists():
        print(f"ERROR: file not found: {tsv_path}", file=sys.stderr)
        return 1

    clips = parse_full_tsv(tsv_path)
    if args.book:
        needle = args.book.lower()
        clips = [c for c in clips if needle in c.book_title.lower()]

    aligned = reconcile_legacy_empty_authors(clips, token, books_db)
    books = sorted({(c.book_title, c.author) for c in clips})
    print(f"Loaded {len(clips)} clippings across {len(books)} books (legacy author aligned: {aligned})")

    extracted_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    if args.dry_run:
        diff = diff_against_notion(
            clips,
            token=token,
            clippings_db=clippings_db,
            primary_source="kindle-ksdk",
            extracted_at=extracted_at,
        )
        print(f"DRY-RUN: new={diff['new']} existing={diff['existing']}")
        for title, info in sorted(diff["per_book"].items()):
            if info["new"] > 0:
                print(f"  + {title[:45]:45s} new={info['new']:4d} (existing={info['existing']})")
        return 0

    res = upsert_clippings(
        clips,
        token=token,
        clippings_db=clippings_db,
        books_db=books_db,
        primary_source="kindle-ksdk",
        extracted_at=extracted_at,
        render=not args.no_render,
        skip_existing=not args.update_existing,
    )
    print(
        f"DONE: created={res.created} skipped_or_updated={res.updated} "
        f"keyless={res.keyless} excluded={res.excluded} errors={len(res.errors)}"
    )
    for err in res.errors[:20]:
        print(f"  ERR: {err}", file=sys.stderr)
    return 1 if res.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
