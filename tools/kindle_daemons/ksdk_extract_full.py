#!/usr/bin/env python3
"""On-device KSDK + KFX full-text TSV extractor for Kindle (stdlib + kfxlib only).

Reads ksdk_annotation_v1.db, incrementally indexes /mnt/us/documents/**/*.kfx,
caches extracted book text/page_map/kl_offsets/toc per ASIN (~250KB gzipped),
and writes a complete human-readable + machine-parseable clippings_full.tsv.
"""

from __future__ import annotations

import argparse
import bisect
import gzip
import importlib.abc
import importlib.machinery
import json
import logging
import os
import re
import sqlite3
import sys
import time
import types
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple


# ── Stdlib-only stubs for optional kfxlib dependencies (PIL/lxml/pypdf/etc.) ──
_STUB_ROOTS = ("PIL", "pypdf", "lxml", "cryptography", "Crypto")


class _DummyMod(types.ModuleType):
    __path__ = []  # type: ignore[assignment]

    def __getattr__(self, name: str):
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        return _DummyMod(f"{self.__name__}.{name}")

    def __iter__(self):
        return iter(())

    def __call__(self, *args, **kwargs):
        return self


class _StubFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, fullname, path, target=None):
        if fullname.split(".")[0] in _STUB_ROOTS:
            return importlib.machinery.ModuleSpec(fullname, self, is_package=True)
        return None

    def create_module(self, spec):
        return _DummyMod(spec.name)

    def exec_module(self, module):
        pass


def install_kfxlib_stubs() -> None:
    if not any(isinstance(f, _StubFinder) for f in sys.meta_path):
        sys.meta_path.insert(0, _StubFinder())
    # Suppress noisy image warnings emitted by kfxlib when PIL is stubbed
    logging.getLogger().setLevel(logging.ERROR)


# ── Helpers ───────────────────────────────────────────────────────────────────
_SAFE_RE = re.compile(r"[^A-Za-z0-9_.-]")
_WS_RE = re.compile(r"\s+")
_SKIP_DATASETS = (7, 8, 18)


def safe_key(asin: str) -> str:
    return _SAFE_RE.sub("_", asin.strip())[:64]


def esc_tsv(val: Optional[str]) -> str:
    if not val:
        return ""
    return (
        val.replace("\\", "\\\\")
        .replace("\r\n", "\\n")
        .replace("\r", "\\n")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )


def _walk_toc(entries, book, pos_info, unannotated, out: list, parents: list) -> None:
    for entry in entries or []:
        ep = unannotated(entry)
        label_obj = ep.get("$241", {})
        label = (
            label_obj.get("$244", "") if isinstance(label_obj, dict) else ""
        ) or ""
        label = str(label).strip()
        pos = ep.get("$246", {})
        if isinstance(pos, dict) and label:
            eid = pos.get("$155")
            eid_offset = pos.get("$143", 0)
            pid = book.pid_for_eid(eid, eid_offset, pos_info)
            if pid is not None:
                crumb = " › ".join(parents + [label])
                out.append((int(pid), crumb))
        children = ep.get("$247")
        if children:
            _walk_toc(
                children,
                book,
                pos_info,
                unannotated,
                out,
                parents + ([label] if label else []),
            )


def extract_kfx_metadata_only(kfx_path: Path) -> Dict[str, str]:
    install_kfxlib_stubs()
    from kfxlib import yj_book  # type: ignore

    book = yj_book.YJ_Book(str(kfx_path))
    mi = book.get_metadata()
    title = (getattr(mi, "title", None) or "").strip() or kfx_path.stem
    authors = getattr(mi, "authors", None) or []
    author = ", ".join(a for a in authors if a and str(a).lower() != "unknown")
    asin = (getattr(mi, "asin", None) or "").strip()
    return {"title": title, "author": author, "asin": asin}


def extract_kfx_full(kfx_path: Path) -> Dict[str, object]:
    install_kfxlib_stubs()
    from kfxlib import yj_book  # type: ignore
    from kfxlib.ion import IonSymbol, ion_type, unannotated  # type: ignore

    book = yj_book.YJ_Book(str(kfx_path))
    title = kfx_path.stem
    author = ""
    asin = ""
    try:
        mi = book.get_metadata()
        title = (getattr(mi, "title", None) or "").strip() or title
        authors = getattr(mi, "authors", None) or []
        author = ", ".join(a for a in authors if a and str(a).lower() != "unknown")
        asin = (getattr(mi, "asin", None) or "").strip()
    except Exception:
        pass

    book.decode_book(set_metadata=None)
    pos_info = book.collect_position_map_info()

    loc_info = book.collect_location_map_info(pos_info)
    kl_offsets = [int(entry.pid) for entry in loc_info] if loc_info else None

    page_map: List[Tuple[str, int]] = []
    toc: List[Tuple[int, str]] = []
    nav_fragment = book.fragments.get("$389")
    if nav_fragment is not None:
        for book_navigation in nav_fragment.value:
            book_navigation = unannotated(book_navigation)
            for nav_container in book_navigation.get("$392", []):
                if ion_type(nav_container) is IonSymbol:
                    nav_container = book.fragments.get(ftype="$391", fid=nav_container)
                if nav_container is None:
                    continue
                nav_container = unannotated(nav_container)
                nav_type = nav_container.get("$235", None)
                if nav_type == "$237":
                    for entry in nav_container.get("$247", []):
                        ep = unannotated(entry)
                        label = ep.get("$241", {}).get("$244", "")
                        pos = ep.get("$246", {})
                        eid = pos.get("$155")
                        eid_offset = pos.get("$143", 0)
                        pid = book.pid_for_eid(eid, eid_offset, pos_info)
                        if pid is not None and label:
                            page_map.append((str(label), int(pid)))
                elif nav_type == "$212":
                    _walk_toc(
                        nav_container.get("$247", []),
                        book,
                        pos_info,
                        unannotated,
                        toc,
                        parents=[],
                    )
        page_map.sort(key=lambda x: x[1])
        toc.sort(key=lambda x: x[0])

    content_chunks = book.collect_content_position_info()
    chunks_with_text = sorted(
        [c for c in content_chunks if c.text],
        key=lambda c: c.pid,
    )
    parts: List[str] = []
    pos = 0
    for c in chunks_with_text:
        if c.pid > pos:
            parts.append(" " * (c.pid - pos))
        parts.append(c.text)
        pos = c.pid + len(c.text)
    book_text = "".join(parts)

    st = kfx_path.stat()
    return {
        "version": 1,
        "asin": asin,
        "title": title,
        "author": author,
        "source_name": kfx_path.name,
        "source_size": st.st_size,
        "text": book_text,
        "page_map": page_map or None,
        "kl_offsets": kl_offsets,
        "toc": toc or None,
        "saved_at": datetime.now(timezone.utc).isoformat(),
    }


def load_cache(cache_dir: Path, asin: str) -> Optional[dict]:
    p = cache_dir / f"{safe_key(asin)}.json.gz"
    if not p.exists():
        return None
    try:
        with gzip.open(p, "rt", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and d.get("text"):
            return d
    except Exception:
        return None
    return None


def save_cache(cache_dir: Path, asin: str, data: dict) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    p = cache_dir / f"{safe_key(asin)}.json.gz"
    tmp = cache_dir / f".{safe_key(asin)}.json.gz.tmp"
    with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, p)
    return p


def load_index(index_path: Path) -> dict:
    if not index_path.exists():
        return {"files": {}, "drm": {}}
    try:
        d = json.loads(index_path.read_text(encoding="utf-8"))
        if isinstance(d, dict):
            d.setdefault("files", {})
            d.setdefault("drm", {})
            return d
    except Exception:
        pass
    return {"files": {}, "drm": {}}


def save_index(index_path: Path, idx: dict) -> None:
    index_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = index_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, index_path)


def load_cc_db_map(cc_db_path: Path) -> Tuple[Dict[str, Path], Dict[str, Tuple[str, str]]]:
    """Instant (<10ms) ASIN -> (kfx_path, title, author) lookup via Kindle's /var/local/cc.db."""
    asin_to_path: Dict[str, Path] = {}
    asin_meta: Dict[str, Tuple[str, str]] = {}
    if not cc_db_path.exists():
        return asin_to_path, asin_meta
    uri = f"file:{cc_db_path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10)
    try:
        cur = conn.execute(
            """
            SELECT p_cdeKey, p_location, p_titles_0_nominal, j_credits
            FROM Entries
            WHERE p_cdeKey IS NOT NULL AND p_cdeKey != ''
            """
        )
        for cde_key, loc, title, j_credits in cur:
            key = str(cde_key).strip()
            t = str(title or "").strip()
            author = ""
            if j_credits:
                try:
                    creds = json.loads(j_credits)
                    if isinstance(creds, list):
                        names = []
                        for c in creds:
                            if isinstance(c, dict):
                                nm = c.get("name") or {}
                                val = nm.get("display") or nm.get("pronunciation") or ""
                                if isinstance(nm, str):
                                    val = nm
                                if val:
                                    names.append(str(val).strip())
                        author = ", ".join(names)
                except Exception:
                    pass
            if t or author:
                asin_meta[key] = (t, author)
            if loc and str(loc).lower().endswith(".kfx"):
                asin_to_path[key] = Path(str(loc))
    finally:
        conn.close()
    return asin_to_path, asin_meta


def update_kfx_index(docs_dir: Path, idx: dict) -> Dict[str, Path]:
    """Incrementally index .kfx files under docs_dir by ASIN."""
    files_map = idx["files"]
    present = set()
    dirty = False

    if docs_dir.exists():
        for kfx in docs_dir.rglob("*.kfx"):
            if not kfx.is_file():
                continue
            key = str(kfx)
            present.add(key)
            try:
                st = kfx.stat()
            except OSError:
                continue
            rec = files_map.get(key)
            if rec and rec.get("size") == st.st_size and rec.get("mtime") == int(st.st_mtime):
                continue
            try:
                meta = extract_kfx_metadata_only(kfx)
                files_map[key] = {
                    "size": st.st_size,
                    "mtime": int(st.st_mtime),
                    "asin": meta.get("asin", ""),
                    "title": meta.get("title", kfx.stem),
                    "author": meta.get("author", ""),
                }
                dirty = True
            except Exception as exc:
                files_map[key] = {
                    "size": st.st_size,
                    "mtime": int(st.st_mtime),
                    "asin": "",
                    "title": kfx.stem,
                    "author": "",
                    "error": str(exc)[:120],
                }
                dirty = True

    # Prune removed files
    for dead in [k for k in list(files_map.keys()) if k not in present]:
        del files_map[dead]
        dirty = True

    asin_to_path: Dict[str, Path] = {}
    for k, rec in files_map.items():
        a = rec.get("asin")
        if a:
            asin_to_path[a] = Path(k)
    return asin_to_path


def read_ksdk_rows(db_path: Path) -> List[dict]:
    uri = f"file:{db_path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10)
    try:
        cur = conn.execute(
            """
            SELECT serialized_payload, created_time
            FROM nonsyncable_annotations
            WHERE dataset NOT IN (7, 8, 18)
            ORDER BY created_time
            """
        )
        rows = []
        for payload_str, fallback_ts in cur:
            if not payload_str:
                continue
            try:
                p = json.loads(payload_str)
            except Exception:
                continue
            clip_type = p.get("type") or ""
            book_data = p.get("book_data") or {}
            asin = (book_data.get("asin") or "").strip()
            s_pos = (p.get("start_position") or {}).get("shortPosition")
            e_pos = (p.get("end_position") or {}).get("shortPosition")
            created_ms = p.get("created_time") or fallback_ts or 0
            jm_raw = p.get("json_metadata")
            jm = {}
            if isinstance(jm_raw, str) and jm_raw:
                try:
                    jm = json.loads(jm_raw)
                except Exception:
                    jm = {}
            elif isinstance(jm_raw, dict):
                jm = jm_raw
            rows.append(
                {
                    "type": clip_type,
                    "asin": asin,
                    "raw_start": int(s_pos) if s_pos is not None else None,
                    "raw_end": int(e_pos) if e_pos is not None else None,
                    "created_ms": int(created_ms) if created_ms else 0,
                    "color": (jm.get("mchl_color") or "").strip(),
                    "note": (jm.get("note_text") or "").strip(),
                }
            )
        return rows
    finally:
        conn.close()


def lookup_page(page_map: Optional[list], offset: Optional[int]) -> str:
    if not page_map or offset is None:
        return ""
    offsets = [int(p[1]) for p in page_map]
    idx = bisect.bisect_right(offsets, offset) - 1
    if idx < 0:
        return ""
    return str(page_map[idx][0])


def lookup_kl(kl_offsets: Optional[List[int]], offset: Optional[int]) -> str:
    if not kl_offsets or offset is None:
        return ""
    return str(max(1, bisect.bisect_right(kl_offsets, offset)))


def lookup_chapter(toc: Optional[list], offset: Optional[int]) -> str:
    if not toc or offset is None:
        return ""
    offsets = [int(t[0]) for t in toc]
    idx = bisect.bisect_right(offsets, offset) - 1
    if idx < 0:
        return ""
    return str(toc[idx][1])


def slice_text(book_text: str, raw_start: Optional[int], raw_end: Optional[int]) -> str:
    if not book_text or raw_start is None or raw_start >= len(book_text):
        return ""
    end = raw_end if raw_end is not None else raw_start
    snippet = book_text[raw_start : min(end + 1, len(book_text))].strip()
    return _WS_RE.sub(" ", snippet)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, help="Path to ksdk_annotation_v1.db")
    ap.add_argument("--cc-db", default="/var/local/cc.db", help="Kindle Content Catalog DB for instant ASIN->KFX lookup")
    ap.add_argument("--docs", default="/mnt/us/documents", help="Fallback directory containing .kfx files")
    ap.add_argument("--cache", default="/mnt/us/kingul/text_cache", help="Per-ASIN text cache dir")
    ap.add_argument("--index", default="/mnt/us/kingul/kfx_index.json", help="KFX ASIN index JSON")
    ap.add_argument("--out", required=True, help="Output clippings_full.tsv path")
    ap.add_argument("--max-new", type=int, default=5, help="Max new KFX books to parse per run (0=unlimited)")
    args = ap.parse_args()

    t0 = time.time()
    db_path = Path(args.db)
    cc_db_path = Path(args.cc_db)
    docs_dir = Path(args.docs)
    cache_dir = Path(args.cache)
    index_path = Path(args.index)
    out_path = Path(args.out)

    rows = read_ksdk_rows(db_path)
    asins_needed = sorted({r["asin"] for r in rows if r["asin"]})

    # Load existing caches; only look up KFX paths if at least one ASIN is uncached
    caches: Dict[str, dict] = {}
    missing: List[str] = []
    for a in asins_needed:
        c = load_cache(cache_dir, a)
        if c is not None:
            caches[a] = c
        else:
            missing.append(a)

    idx = load_index(index_path)
    cc_paths, cc_meta = load_cc_db_map(cc_db_path)
    parsed_new = 0
    drm_skipped = 0
    unmatched = 0

    if missing:
        # Prefer instant /var/local/cc.db lookup; only fall back to slow rglob if cc.db absent
        if cc_paths:
            asin_to_path = cc_paths
        else:
            asin_to_path = update_kfx_index(docs_dir, idx)
        for a in missing:
            kfx = asin_to_path.get(a)
            if not kfx or not kfx.exists():
                unmatched += 1
                continue
            st_size = kfx.stat().st_size
            if idx["drm"].get(a) == st_size:
                drm_skipped += 1
                continue
            if args.max_new > 0 and parsed_new >= args.max_new:
                continue
            try:
                data = extract_kfx_full(kfx)
                if not data.get("asin"):
                    data["asin"] = a
                if not data.get("title") and a in cc_meta:
                    data["title"] = cc_meta[a][0]
                if not data.get("author") and a in cc_meta:
                    data["author"] = cc_meta[a][1]
                if data.get("text"):
                    save_cache(cache_dir, a, data)
                    caches[a] = data
                    parsed_new += 1
                else:
                    idx["drm"][a] = st_size
                    drm_skipped += 1
            except Exception as exc:
                if "DRM" in str(exc) or "encrypted" in str(exc).lower():
                    idx["drm"][a] = st_size
                    drm_skipped += 1
                else:
                    print(f"[warn] parse failed {a} ({kfx.name}): {exc}", file=sys.stderr)
        save_index(index_path, idx)

    # Also build fallback title/author map from cc.db + index for DRM/uncached books
    asin_meta: Dict[str, Tuple[str, str]] = dict(cc_meta)
    for rec in idx.get("files", {}).values():
        a = rec.get("asin")
        if a and a not in asin_meta:
            asin_meta[a] = (rec.get("title", ""), rec.get("author", ""))

    header = "\t".join(
        [
            "type",
            "asin",
            "title",
            "author",
            "page",
            "kl_start",
            "kl_end",
            "raw_start",
            "raw_end",
            "chapter",
            "created_ms",
            "created_iso",
            "color",
            "text",
            "note",
        ]
    )

    tmp_out = out_path.with_suffix(".tsv.tmp")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    text_filled = 0

    with tmp_out.open("w", encoding="utf-8", newline="\n") as f:
        f.write(header + "\n")
        for r in rows:
            a = r["asin"]
            c = caches.get(a)
            if c:
                title = c.get("title") or ""
                author = c.get("author") or ""
                page = lookup_page(c.get("page_map"), r["raw_start"])
                kl_s = lookup_kl(c.get("kl_offsets"), r["raw_start"])
                kl_e = lookup_kl(c.get("kl_offsets"), r["raw_end"])
                chapter = lookup_chapter(c.get("toc"), r["raw_start"])
                body = ""
                if r["type"].lower() != "bookmark":
                    body = slice_text(c.get("text") or "", r["raw_start"], r["raw_end"])
                    if body:
                        text_filled += 1
            else:
                title, author = asin_meta.get(a, ("", ""))
                page = kl_s = kl_e = chapter = body = ""

            ts_iso = ""
            if r["created_ms"]:
                ts_iso = datetime.fromtimestamp(r["created_ms"] / 1000.0).strftime(
                    "%Y-%m-%d %H:%M:%S"
                )

            cols = [
                r["type"],
                a,
                esc_tsv(title),
                esc_tsv(author),
                esc_tsv(page),
                kl_s,
                kl_e,
                "" if r["raw_start"] is None else str(r["raw_start"]),
                "" if r["raw_end"] is None else str(r["raw_end"]),
                esc_tsv(chapter),
                str(r["created_ms"]),
                ts_iso,
                esc_tsv(r["color"]),
                esc_tsv(body),
                esc_tsv(r["note"]),
            ]
            f.write("\t".join(cols) + "\n")

    os.replace(tmp_out, out_path)
    elapsed = time.time() - t0
    print(
        f"OK rows={len(rows)} text_filled={text_filled} cached_books={len(caches)}/{len(asins_needed)} "
        f"new_parsed={parsed_new} drm={drm_skipped} unmatched={unmatched} "
        f"bytes={out_path.stat().st_size} elapsed={elapsed:.2f}s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
