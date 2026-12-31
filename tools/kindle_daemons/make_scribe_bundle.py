#!/usr/bin/env python3
"""Build kingul_bundle.tar for the Kindle Scribe (unpacked by emergency_scribe.sh on first boot).

Contents (paths relative to /mnt/us):
  kingul/bin/kingul                 0.5 s idle-poll patched Korean keyboard (scratch/kingul/kingul_fast)
  kingul/kingul_daemon.sh           respawn + keyboard.conf repair
  kingul/telnet_trigger_daemon.sh   documents telnet-15min.* / calibre-connect.*
  kingul/calibre/calibre_wireless.py + calibre_wireless.conf (password read from local calibre prefs)
  kingul/py3_slim/…                 portable ARMv7 Python 3.12 (scratch/py3_arm/py3_slim)
  kingul/thumbnails/*.jpg           home thumbnails for the two trigger books (ASIN-keyed, same files)

The tar contains the Calibre wireless password — keep it out of git (written to the scratch dir).
    python make_scribe_bundle.py OUT.tar [--hosts 192.168.0.232,192.168.1.172] [--port 9090]
"""
import argparse
import io
import json
import tarfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
D = REPO / "tools" / "kindle_daemons"


def add(tf, src: Path, arc: str, mode=0o755):
    ti = tf.gettarinfo(str(src), arc)
    ti.mode, ti.uid, ti.gid, ti.uname, ti.gname = mode, 0, 0, "root", "root"
    with open(src, "rb") as fh:
        tf.addfile(ti, fh)


def add_bytes(tf, data: bytes, arc: str, mode=0o644):
    ti = tarfile.TarInfo(arc)
    ti.size, ti.mode, ti.mtime = len(data), mode, int(time.time())
    tf.addfile(ti, io.BytesIO(data))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--hosts", default="192.168.0.232,192.168.1.172")
    ap.add_argument("--port", default="9090")
    a = ap.parse_args()
    prefs = Path.home() / "Library/Preferences/calibre/device_drivers_SMART_DEVICE_APP.py.json"
    pw = json.loads(prefs.read_text())["extra_customization"][2]
    if not pw:
        raise SystemExit("calibre wireless password is empty")
    conf = "\n".join([f"password={pw}", "inbox=/mnt/us/documents/calibre", "state_dir=/mnt/us/kingul/calibre",
                      "extensions=kfx,azw3,mobi,pdf,txt", "device_name=Kindle Scribe", "idle_timeout=180",
                      "log=/mnt/us/kingul/calibre/calibre.log", f"host={a.hosts}", f"port={a.port}", ""])
    with tarfile.open(a.out, "w") as tf:
        add(tf, REPO / "scratch/kingul/kingul_fast", "kingul/bin/kingul")
        add(tf, D / "kingul_daemon.sh", "kingul/kingul_daemon.sh")
        add(tf, D / "telnet_trigger_daemon.sh", "kingul/telnet_trigger_daemon.sh")
        add(tf, REPO / "tools/calibre_wireless/calibre_wireless.py", "kingul/calibre/calibre_wireless.py")
        add_bytes(tf, conf.encode(), "kingul/calibre/calibre_wireless.conf", 0o600)
        py = REPO / "scratch/py3_arm/py3_slim"
        for p in sorted(py.rglob("*")):
            if p.is_file() and not p.is_symlink():
                add(tf, p, "kingul/py3_slim/" + str(p.relative_to(py)), 0o755)
        for t in sorted((D / "trigger_books").glob("thumbnail_*.jpg")):
            add(tf, t, "kingul/thumbnails/" + t.name, 0o644)
    names = tarfile.open(a.out).getnames()
    print(f"{a.out}: {Path(a.out).stat().st_size / 1e6:.1f} MB, {len(names)} entries")


if __name__ == "__main__":
    main()
