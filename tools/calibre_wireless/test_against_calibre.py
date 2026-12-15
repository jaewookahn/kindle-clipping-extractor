"""E2E test: drive calibre's real SMART_DEVICE_APP driver headlessly and attach calibre_wireless.py.

Isolation: calibre config/cache go to a temp dir, every socket is bound to 127.0.0.1, mDNS is
disabled and the UDP discovery ports are replaced with test-only ports, so a calibre GUI that is
running on the same Mac is never contacted.

    T=$(mktemp -d)
    CALIBRE_CONFIG_DIRECTORY=$T/cfg CALIBRE_CACHE_DIRECTORY=$T/cache CW_TMP=$T \
    CLIENT_PYTHON=/path/to/python3 \
    /Applications/calibre.app/Contents/MacOS/calibre-debug -e tools/calibre_wireless/test_against_calibre.py
"""
import argparse
import importlib.util
import io
import json
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import uuid

import calibre.devices.smart_device_app.driver as drv
from calibre.devices.smart_device_app.driver import SMART_DEVICE_APP
from calibre.ebooks.metadata.book.base import Metadata
from calibre.library.field_metadata import FieldMetadata

HERE = os.path.dirname(os.path.abspath(__file__))
CLIENT = os.path.join(HERE, "calibre_wireless.py")
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
TMP = os.environ["CW_TMP"]
PY = os.environ.get("CLIENT_PYTHON", "python3")
BASE = 20000 + os.getpid() % 15000          # fresh ports every run (calibre has no SO_REUSEADDR)
PW = "testpw"
signal.alarm(240)  # never hang forever

drv.publish_zeroconf = lambda *a, **k: None    # no mDNS on the LAN during tests
drv.unpublish_zeroconf = lambda *a, **k: None

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def make_driver(password, port, bports):
    SMART_DEVICE_APP.BROADCAST_PORTS = list(bports)
    d = SMART_DEVICE_APP(None)
    cfg = d._configProxy()
    ec = list(d.EXTRA_CUSTOMIZATION_DEFAULT)
    ec[d.OPT_PASSWORD] = password
    ec[d.OPT_USE_PORT] = True
    ec[d.OPT_PORT_NUMBER] = str(port)
    ec[d.OPT_FORCE_IP_ADDRESS] = "127.0.0.1"
    cfg["extra_customization"] = ec
    d.startup()
    msg = d.start_plugin()
    if msg is not None:  # calibre-debug may run with asserts stripped
        raise SystemExit(f"driver failed to start on port {port}: {msg}")
    d.set_progress_reporter(None)
    return d


def layout(name):
    base = os.path.join(TMP, name)
    return {"root": os.path.join(base, "documents"), "state": os.path.join(base, "state"),
            "ccdb": os.path.join(base, "cc.db"), "log": base + ".log"}


def start_client(name, password, bports, extra=()):
    L = layout(name)
    cmd = [PY, CLIENT, "--conf", "/nonexistent", "--root", L["root"], "--state-dir", L["state"],
           "--ccdb", L["ccdb"], "--broadcast", "127.0.0.1", "--broadcast-ports", ",".join(map(str, bports)),
           "--discover-timeout", "2", "--log", L["log"]]
    if password is not None:
        cmd += ["--password", password]
    return subprocess.Popen(cmd + list(extra)), L


def wait_device(d, secs=12):
    end = time.time() + secs
    while time.time() < end:
        dev = d.detect_managed_devices([])
        if dev:
            return dev
        time.sleep(0.2)
    return None


def wait_proc(proc, secs=12):
    try:
        return proc.wait(secs)
    except subprocess.TimeoutExpired:
        proc.kill()
        return "hung"


def book(title, authors, n):
    mi = Metadata(title, authors)
    mi.uuid = str(uuid.uuid4())
    mi.set("id", n)
    mi.tags = []
    return mi


def write(path, data=b"x" * 100):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


def fake_library(L):
    """Existing Kindle library + its catalogue, shaped like the real /var/local/cc.db."""
    r = L["root"]
    write(f"{r}/dalgwa 6penseu - seomeosis mom.kfx", b"K" * 5000)
    write(f"{r}/dalgwa 6penseu - seomeosis mom.sdr/assets/metadata.kfx")
    write(f"{r}/dalgwa 6penseu - seomeosis mom.apnx")
    write(f"{r}/Downloads/Items01/walk_OVTA.azw", b"W" * 3000)
    write(f"{r}/dictionaries/ko_dict.azw")
    os.makedirs(os.path.dirname(L["ccdb"]), exist_ok=True)
    con = sqlite3.connect(L["ccdb"])
    con.execute("CREATE TABLE Entries (p_type TEXT, p_location TEXT, p_titles_0_nominal TEXT, j_credits TEXT)")
    cred = lambda n: json.dumps([{"name": {"display": n}, "kind": "Author"}], ensure_ascii=False)
    con.executemany("INSERT INTO Entries VALUES (?,?,?,?)", [
        ("Entry:Item", f"{r}/dalgwa 6penseu - seomeosis mom.kfx", "달과 6펜스", cred("몸, 서머싯")),
        ("Entry:Item", f"{r}/Downloads/Items01/walk_OVTA.azw", "A walk in the woods", cred("Bill Bryson")),
        ("Entry:Item:Dictionary", f"{r}/dictionaries/ko_dict.azw", "Korean Dictionary", cred("X")),
        ("Entry:Item", f"{r}/ghost.kfx", "Ghost (file missing)", cred("Nobody")),
        ("Entry:Item", "/mnt/us/elsewhere/other.kfx", "Outside root", cred("Nobody")),
    ])
    con.commit()
    con.close()


def fake_responder(port, dead_port, stop):
    """A second 'calibre' on the LAN that answers discovery but refuses TCP (seen on the real LAN)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", port))
    s.settimeout(0.2)
    while not stop.is_set():
        try:
            _, addr = s.recvfrom(100)
            s.sendto(f"calibre wireless device client (on fake);8080,{dead_port}".encode(), addr)
        except socket.timeout:
            pass
    s.close()


def lp_of(bl, title):
    return next(b.lpath for b in bl if b.title == title)


# ------------------------------------------------------------------ main flow
PORT, DEAD = BASE, BASE + 1
BP_REAL, BP_FAKE = BASE + 2, BASE + 3
d = make_driver(PW, PORT, [BP_REAL])
stop = threading.Event()
threading.Thread(target=fake_responder, args=(BP_FAKE, DEAD, stop), daemon=True).start()
L = layout("main")
fake_library(L)
proc, L = start_client("main", PW, [BP_FAKE, BP_REAL])
dev = wait_device(d)
check("discovery + TCP connect", dev is not None)
check("handshake (open)", d.open(dev, "lib-uuid-test"))
log_txt = open(L["log"], encoding="utf-8").read()
check("refused first responder -> fell back to real calibre", f"cannot connect to 127.0.0.1 {DEAD}" in log_txt)
name, dver, ver, _, drives = d.get_device_information()
check("device information", "main" in drives and drives["main"].get("device_store_uuid"), name)
check("free space reported", d.free_space()[0] > 0)
d.set_library_info("TestLib", "lib-uuid-test", FieldMetadata())
bl = d.books()
titles = sorted(b.title for b in bl)
check("existing library listed (dictionary / missing / outside-root excluded)",
      titles == sorted(["달과 6펜스", "A walk in the woods"]), titles)
check("authors from cc.db credits", [b.authors for b in bl if b.title == "달과 6펜스"] == [["몸, 서머싯"]])

kfx = os.path.join(REPO, "examples", "gongsandangseoneon - kareul mareukeuseu _ peurideurihi enggelseu.kfx")
txt = os.path.join(TMP, "sample.txt")
with open(txt, "w", encoding="utf-8") as fh:
    fh.write("시험용 텍스트 책\n" * 50)
mi1, mi2 = book("공산당선언", ["카를 마르크스", "프리드리히 엥겔스"], 1), book("시험 책", ["홍길동"], 2)
locs = d.upload_books([kfx, txt], ["a.kfx", "b.txt"], metadata=[mi1, mi2])
d.add_books_to_metadata(locs, [mi1, mi2], [bl, None, None])
d.sync_booklists([bl, None, None])
sent = [lp for lp, _ in locs]
check("sent books go to calibre/ inbox", all(lp.startswith("calibre/") for lp in sent), sent)
with open(kfx, "rb") as a, open(os.path.join(L["root"], sent[0]), "rb") as b:
    check("KFX bytes identical", a.read() == b.read())

bl2 = d.books()
check("listing = library + sent books", len(bl2) == 4, sorted(b.title for b in bl2))
buf = io.BytesIO()
d.get_file(lp_of(bl2, "A walk in the woods"), buf)
check("fetch an existing (non-calibre) book", buf.getvalue() == b"W" * 3000)

base_args = {"thisBook": 0, "totalBooks": 1, "willStreamBooks": True, "willStreamBinary": True,
             "wantsSendOkToSendbook": True, "canSupportLpathChanges": True, "metadata": {"title": "x"}}
op, _ = d._call_client("SEND_BOOK", dict(base_args, lpath="../escape.kfx", length=5))
check("path traversal refused", op == "ERROR" and not os.path.exists(os.path.join(L["root"], "escape.kfx")), op)
op, _ = d._call_client("SEND_BOOK", dict(base_args, lpath="evil.exe", length=5))
check("unknown extension refused", op == "ERROR", op)

dalgwa = next(b for b in bl2 if b.title == "달과 6펜스")
dalgwa.uuid = "adopted-uuid-1"
dalgwa.set("_force_send_metadata_", True)
d.sync_booklists([bl2, None, None])
bl3 = d.books()
check("calibre metadata adopted for an existing book (uuid kept)",
      next(b.uuid for b in bl3 if b.title == "달과 6펜스") == "adopted-uuid-1")

r = L["root"]
outsider = os.path.join(r, "calibre", "not_listed.kfx")
write(outsider)
d.delete_books([lp_of(bl3, "달과 6펜스"), lp_of(bl3, "A walk in the woods"),
                "calibre/not_listed.kfx", "dictionaries/ko_dict.azw"])
d.remove_books_from_metadata([lp_of(bl3, "달과 6펜스"), lp_of(bl3, "A walk in the woods")], [bl3])
check("delete existing book: file + .sdr + .apnx removed (USB driver semantics)",
      not any(os.path.exists(f"{r}/dalgwa 6penseu - seomeosis mom{e}") for e in (".kfx", ".sdr", ".apnx")))
check("delete in sub folder removes now-empty folders, keeps root",
      not os.path.exists(f"{r}/Downloads") and os.path.isdir(r))
check("unlisted files are never deleted (dictionary, stray file)",
      os.path.exists(f"{r}/dictionaries/ko_dict.azw") and os.path.exists(outsider))
bl4 = d.books()
check("listing after delete", sorted(b.title for b in bl4) == sorted(["공산당선언", "시험 책"]),
      sorted(b.title for b in bl4))

d.eject()
check("client exits cleanly on eject", wait_proc(proc) == 0)
stored = json.load(open(os.path.join(L["state"], "books.json"), encoding="utf-8"))
check("books.json: only live records, no thumbnails",
      sorted(x["lpath"] for x in stored) == sorted(sent) and all("thumbnail" not in x for x in stored))

# ------------------------------------------------------------------ pinned host filter
proc, L2 = start_client("pinned", PW, [BP_REAL], extra=["--host", "10.9.9.9"])
rc = wait_proc(proc)
log2 = open(L2["log"], encoding="utf-8").read()
check("host= pin ignores other calibre machines", rc == 0 and "ignoring calibre at 127.0.0.1" in log2, rc)

# ------------------------------------------------------------------ wrong password
proc, _ = start_client("badpw", "wrong", [BP_REAL])
dev = wait_device(d)
try:
    opened = d.open(dev, "lib-uuid-test")
except Exception as e:
    opened = type(e).__name__
check("wrong password rejected by calibre", opened in (False, "OpenFailed"), opened)
check("client exits with auth code on wrong password", wait_proc(proc) == 3)
d.stop_plugin()
stop.set()

# ------------------------------------------------------------------ calibre without password
d = make_driver("", BASE + 4, [BASE + 5])
proc, _ = start_client("nopw", PW, [BASE + 5])
dev = wait_device(d)
try:
    opened = d.open(dev, "lib-uuid-test")
except Exception as e:
    opened = type(e).__name__
rc = wait_proc(proc)
check("client refuses a calibre with no password", opened is not True and rc == 3, f"open={opened} rc={rc}")
d.stop_plugin()

# ------------------------------------------------------------------ v1 -> v2 books.json migration (offline)
spec = importlib.util.spec_from_file_location("cw", CLIENT)
cw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cw)
L3 = layout("migrate")
write(os.path.join(L3["root"], "calibre", "old book (7).kfx"))
os.makedirs(L3["state"], exist_ok=True)
json.dump([{"lpath": "old book (7).kfx", "title": "옛 책", "uuid": "u-old"}],
          open(os.path.join(L3["state"], "books.json"), "w"))
ns = argparse.Namespace(root=L3["root"], inbox=None, state_dir=L3["state"], ccdb="", password=PW,
                        allow_no_password=False)
c = cw.Client(ns, {}, cw.Log(L3["log"]))
check("v1 inbox-relative lpaths migrated", list(c.records) == ["calibre/old book (7).kfx"], list(c.records))

ok = sum(1 for _, r in results if r)
print(f"\n{ok}/{len(results)} checks passed", flush=True)
sys.exit(0 if ok == len(results) else 1)
