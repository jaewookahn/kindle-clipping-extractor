#!/usr/bin/env python3
"""Read-only full backup of everything a Kindle exposes over MTP (e.g. before jailbreaking).

Walks every storage recursively with full paths, downloads each file, verifies the size and
writes a manifest (path, size, sha256, mtime). Nothing is written to the device.

    python tools/mtp_full_backup.py [dest_dir] [device_label]
    (default dest: ~/kindle_annotation_backup/<device>-mtp-<timestamp>/)

MacDroid must be off — it holds the USB interface (libusb_claim_interface = -3).
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kindle.device import _LIBMTP_FILETYPE_FOLDER, _MTP_ROOT, mtp_direct_session  # noqa: E402


def walk(lib, dev, sid, parent, rel, out, depth=0):
    head = lib.LIBMTP_Get_Files_And_Folders(dev, sid, parent)
    cur, folders = head, []
    while cur:
        n = cur.contents
        name = n.filename.decode(errors="replace") if n.filename else f"_id{n.item_id}"
        path = f"{rel}/{name}" if rel else name
        if n.filetype == _LIBMTP_FILETYPE_FOLDER:
            folders.append((n.item_id, path))
        else:
            out.append({"id": n.item_id, "path": path, "size": int(n.filesize), "mtime": int(n.modificationdate)})
        cur = n.next
    cur = head
    while cur:
        nxt = cur.contents.next
        lib.LIBMTP_destroy_file_t(cur)
        cur = nxt
    if depth < 12:
        for fid, path in folders:
            walk(lib, dev, sid, fid, path, out, depth + 1)


def main():
    stamp = time.strftime("%Y%m%d-%H%M%S")
    with mtp_direct_session() as s:
        lib, dev = s._lib, s._dev
        name = sys.argv[2] if len(sys.argv) > 2 else "KindleScribe"
        dest = Path(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] != "-" else \
            Path.home() / "kindle_annotation_backup" / f"{name.replace(' ', '_')}-mtp-{stamp}"
        entries = []
        st = dev.contents.storage
        while st:
            sid = st.contents.id
            label = (st.contents.StorageDescription or b"storage").decode(errors="replace") \
                if hasattr(st.contents, "StorageDescription") else f"storage-{sid}"
            sub = []
            walk(lib, dev, sid, _MTP_ROOT, "", sub)
            for e in sub:
                e["path"] = f"{label}/{e['path']}"
            entries += sub
            st = st.contents.next
        total = sum(e["size"] for e in entries)
        print(f"{len(entries)} files, {total / 1e6:.1f} MB → {dest}", flush=True)
        dest.mkdir(parents=True, exist_ok=True)
        failed = []
        for i, e in enumerate(entries, 1):
            target = dest / e["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            ok = s._download(e["id"], target)
            if not ok or target.stat().st_size != e["size"]:
                failed.append(e["path"])
                continue
            e["sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
            if i % 50 == 0:
                print(f"  {i}/{len(entries)}", flush=True)
        (dest / "MANIFEST.json").write_text(json.dumps({"device": name, "taken_at": stamp, "files": entries,
                                                        "failed": failed}, ensure_ascii=False, indent=1),
                                            encoding="utf-8")
        print(f"done: {len(entries) - len(failed)} ok, {len(failed)} failed", flush=True)
        for f in failed[:20]:
            print("  FAILED", f)


if __name__ == "__main__":
    main()
