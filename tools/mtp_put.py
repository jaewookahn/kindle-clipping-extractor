#!/usr/bin/env python3
"""Copy local files into a top-level Kindle folder over MTP (default: documents/).

`mtp-sendfile` cannot find folders on Kindles libmtp does not know (e.g. Scribe PID 0x9981),
because it lists without the BROKEN_MTPGETOBJECTPROPLIST_ALL flag. This uses the repo's
mtp_direct_session (which applies the flag), replaces a same-named file (Delete + Send — the only
write path that reliably reaches the device), and re-lists to verify names and sizes.

    python tools/mtp_put.py FILE [FILE ...] [--folder documents | --folder /]

Every written file is downloaded again and compared by sha256 (DATA_MODEL §0.5: verify, don't assume).

Calibre and macOS ptpcamerad must not hold the USB interface (see KINDLE_ANNOTATION_OUTAGE.md §20).
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kindle.device import _LIBMTP_FILETYPE_FOLDER, _MTP_ROOT, _File, mtp_direct_session  # noqa: E402

LIBMTP_FILETYPE_UNKNOWN = 44


def children(lib, dev, sid, parent):
    out = []
    head = lib.LIBMTP_Get_Files_And_Folders(dev, sid, parent)
    cur = head
    while cur:
        n = cur.contents
        out.append({"id": n.item_id, "name": (n.filename or b"").decode(errors="replace"),
                    "folder": n.filetype == _LIBMTP_FILETYPE_FOLDER, "size": int(n.filesize)})
        cur = n.next
    cur = head
    while cur:
        nxt = cur.contents.next
        lib.LIBMTP_destroy_file_t(cur)
        cur = nxt
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--folder", default="documents")
    ap.add_argument("--remove", action="append", default=[], help="also delete this name (file or folder) in the same folder")
    a = ap.parse_args()
    with mtp_direct_session() as s:
        lib, dev = s._lib, s._dev
        lib.LIBMTP_Send_File_From_File.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(_File),
                                                   ctypes.c_void_p, ctypes.c_void_p]
        st = dev.contents.storage
        sid = st.contents.id
        if a.folder in ("/", ""):
            folder = {"id": 0, "list_id": _MTP_ROOT, "name": ""}       # send to root = parent 0
        else:
            folder = next((c for c in children(lib, dev, sid, _MTP_ROOT) if c["folder"] and c["name"] == a.folder), None)
            if not folder:
                sys.exit(f"folder {a.folder!r} not found at the storage root")
            folder["list_id"] = folder["id"]
        existing = {c["name"]: c for c in children(lib, dev, sid, folder["list_id"]) if not c["folder"]}
        everything = {c["name"]: c for c in children(lib, dev, sid, folder["list_id"])}
        for name in a.remove:
            if name in everything:
                rc = lib.LIBMTP_Delete_Object(dev, everything[name]["id"])
                print(f"removed {name} (rc={rc})")
            else:
                print(f"remove: {name} not present")
        for f in map(Path, a.files):
            if f.name in existing:
                rc = lib.LIBMTP_Delete_Object(dev, existing[f.name]["id"])
                print(f"replaced existing {f.name} (delete rc={rc})")
            meta = _File()
            meta.item_id = 0
            meta.parent_id = folder["id"]
            meta.storage_id = sid
            meta.filename = f.name.encode()
            meta.filesize = f.stat().st_size
            meta.modificationdate = int(time.time())
            meta.filetype = LIBMTP_FILETYPE_UNKNOWN
            rc = lib.LIBMTP_Send_File_From_File(ctypes.cast(dev, ctypes.c_void_p), str(f).encode(),
                                                ctypes.byref(meta), None, None)
            try:
                lib.LIBMTP_Clear_Errorstack(dev)
            except Exception:
                pass
            print(f"send {f.name}: rc={rc}")
        after = {c["name"]: c for c in children(lib, dev, sid, folder["list_id"]) if not c["folder"]}
        bad = 0
        for f in map(Path, a.files):
            got = after.get(f.name)
            want = hashlib.sha256(f.read_bytes()).hexdigest()
            have = None
            if got:
                with tempfile.TemporaryDirectory() as td:
                    back = Path(td) / "back"
                    if s._download(got["id"], back):
                        have = hashlib.sha256(back.read_bytes()).hexdigest()
            ok = have == want
            bad += not ok
            print(f"verify {a.folder.strip('/') or '(root)'}/{f.name}: {'OK sha256 ' + want[:12] if ok else 'MISMATCH'} "
                  f"({got['size'] if got else '-'} / {f.stat().st_size} B)")
        sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
