"""Device-side operations for the Kindle manager window (run them via workers.run_in_background).

All device access goes through the on-demand telnet shell (kindle.device_shell). Nothing here
opens telnet — the user opens it on the Kindle ("텔넷 켜기 (15분)"); we only wait for it.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from kindle import collection_plan as cp
from kindle.ccat import Catalog
from kindle.device_shell import DEFAULT_IP, DEFAULT_PORT, DeviceShell, telnet_open

CACHE_DIR = Path.home() / ".cache" / "kindle_mgr"
SNAPSHOT_CACHE = CACHE_DIR / "snapshot.json"
COVER_DIR = CACHE_DIR / "covers"            # <cde_key>.jpg — the Kindle's own home-screen thumbnails
THUMB_DIR = "/mnt/us/system/thumbnails"
BACKUP_DIR = Path.home() / "kindle_annotation_backup" / "collections"


def load_cached_snapshot() -> dict | None:
    try:
        return json.loads(SNAPSHOT_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _store(snap: dict) -> dict:
    snap["taken_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_CACHE.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
    return snap


def wait_for_telnet(cancel: threading.Event, timeout: float = 600, ip: str = DEFAULT_IP) -> bool:
    end = time.time() + timeout
    while time.time() < end and not cancel.is_set():
        if telnet_open(ip, DEFAULT_PORT):
            time.sleep(1.0)  # let telnetd settle
            return True
        time.sleep(3)
    return False


def cover_path(cde_key: str) -> Path | None:
    p = COVER_DIR / f"{_safe(cde_key)}.jpg"
    return p if p.exists() else None


def _safe(key: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in key)


def fetch_missing_covers(sh: DeviceShell, books: list[dict]) -> int:
    """Copy the Kindle's thumbnails for books we have no cover for (one tar over the shell)."""
    import io
    import tarfile
    import tempfile
    want = {b["cde_key"] for b in books if b.get("cde_key") and not cover_path(b["cde_key"])}
    if not want:
        return 0
    names = {}
    for name in sh.output(f"ls {THUMB_DIR}").split():
        if name.startswith("thumbnail_") and name.endswith("_portrait.jpg"):
            parts = name[len("thumbnail_"):-len("_portrait.jpg")].rsplit("_", 1)   # key, cdeType
            if len(parts) == 2 and parts[0] in want:
                names[name] = parts[0]
    if not names:
        return 0
    with tempfile.NamedTemporaryFile("w", suffix=".list", delete=False, encoding="utf-8") as fh:
        fh.write("\n".join(names) + "\n")
        local = Path(fh.name)
    try:
        sh.upload(local, "/tmp/_covers.list", "644")
    finally:
        local.unlink(missing_ok=True)
    sh.output(f"tar -C {THUMB_DIR} -cf /tmp/_covers.tar -T /tmp/_covers.list", timeout=120)
    data = sh.read_bytes("/tmp/_covers.tar", timeout=600)
    sh.output("rm -f /tmp/_covers.tar /tmp/_covers.list")
    COVER_DIR.mkdir(parents=True, exist_ok=True)
    n = 0
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        for m in tf.getmembers():
            key = names.get(Path(m.name).name)
            f = tf.extractfile(m) if key and m.isfile() else None
            if f:
                (COVER_DIR / f"{_safe(key)}.jpg").write_bytes(f.read())
                n += 1
    return n


def read_snapshot(close_after: bool, ip: str = DEFAULT_IP) -> dict:
    with DeviceShell(ip) as sh:
        snap = Catalog(sh).snapshot()
        try:
            snap["covers_fetched"] = fetch_missing_covers(sh, snap["books"])
        except Exception as e:  # covers are a nicety — never fail the refresh for them
            snap["covers_error"] = str(e)
        if close_after:
            sh.close_telnet_after()
    return _store(snap)


def online_cover(book: dict) -> str | None:
    """Fallback for books without a Kindle thumbnail: search online (kindle/covers.py) and cache by key."""
    import shutil
    from kindle.covers import load_book_cover
    path, _caption = load_book_cover({"title": book["title"], "author": ", ".join(book.get("authors", []))})
    if not path:
        return None
    COVER_DIR.mkdir(parents=True, exist_ok=True)
    dest = COVER_DIR / f"{_safe(book['cde_key'])}.jpg"
    shutil.copyfile(path, dest)
    return str(dest)


def apply_plan(current_wc: dict, desired_wc: dict, close_after: bool, ip: str = DEFAULT_IP) -> dict:
    """Re-read → refuse if the device changed since planning → backup → apply → read back → verify."""
    with DeviceShell(ip) as sh:
        cat = Catalog(sh)
        fresh = cat.snapshot()
        if cp.working_copy(fresh) != current_wc:
            _store(fresh)
            return {"status": "stale", "snapshot": fresh}
        backup = cp.save_backup(fresh, BACKUP_DIR)
        p = cp.plan(current_wc, desired_wc)
        done, error = 0, None
        try:
            for batch in cp.to_commands(p):
                cat.change(batch)
                done += 1
        except Exception as e:  # stop at the first refusal; report what got through
            error = str(e)
        after = cat.snapshot()
        # safety net: a book entry must never disappear because of a collection change (seen once,
        # not reproducible). If its file is still there, ask the indexer to pick it up again.
        lost = [b for b in fresh["books"] if b["uuid"] not in {x["uuid"] for x in after["books"]}
                and b["location"] not in {x["location"] for x in after["books"]}]
        restored = []
        for b in lost:
            if sh.output(f"[ -f '{b['location']}' ] && echo yes || echo no").strip() == "yes":
                sh.output(f"lipc-set-prop com.lab126.scanner reScanFile '{b['location']}'")
                restored.append(b["title"])
        if restored:
            time.sleep(5)
            after = cat.snapshot()
        if close_after:
            sh.close_telnet_after()
    issues = cp.verify(cp.working_copy(after), p.desired_after(current_wc))
    if lost:
        issues.append("책 항목이 사라졌다가 다시 색인함: " + ", ".join(restored) if restored
                      else "책 항목 사라짐(파일도 없음): " + ", ".join(b["title"] for b in lost))
    return {"status": "error" if error else "done", "error": error, "batches_done": done,
            "issues": issues, "backup": str(backup), "snapshot": _store(after)}


def device_status(close_after: bool, ip: str = DEFAULT_IP) -> str:
    logs = {
        "자동 업로드": "/mnt/us/kingul/sync.log",
        "표지 조명": "/mnt/us/kingul/coverlight/coverlight.log",
        "문서 트리거": "/mnt/us/kingul/telnettrigger/trigger.log",
        "Calibre 연결": "/mnt/us/kingul/calibre/calibre.log",
    }
    parts = []
    with DeviceShell(ip) as sh:
        parts.append("■ 데몬: " + sh.output(
            "for p in kingul_daemon ksdk_sync_daemon cover_light_daemon telnet_trigger_daemon; do "
            "f=/var/run/$p.pid; if [ -f $f ] && kill -0 $(cat $f) 2>/dev/null; then echo \"$p=실행\"; "
            "else echo \"$p=중지\"; fi; done | tr '\\n' ' '"))
        parts.append("■ 배터리: " + sh.output("lipc-get-prop com.lab126.powerd battStateInfo"))
        for name, path in logs.items():
            parts.append(f"■ {name} ({path})\n" + sh.output(f"tail -n 4 '{path}' 2>/dev/null || echo '(없음)'"))
        if close_after:
            sh.close_telnet_after()
    return "\n\n".join(parts)
