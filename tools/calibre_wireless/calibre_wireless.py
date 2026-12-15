#!/usr/bin/env python3
"""Calibre "wireless device connection" client for a jailbroken Kindle.

Speaks calibre's Smart Device App protocol (calibre/devices/smart_device_app/driver.py)
so calibre can list / send / fetch / delete books over WiFi without USB.

Behaviour mirrors calibre's USB Kindle driver (user decision 2026-12-14):
- the whole library under /mnt/us/documents is listed (from the Kindle's own
  catalogue /var/local/cc.db; dictionaries excluded)
- deleting a book removes the file plus the same sidecars the USB driver removes
  (.sdr folder, .apnx, .mbp, ...)
- books sent by calibre land in /mnt/us/documents/calibre/

Other properties:
- stdlib only (runs on the device's py3_slim and on the Mac for tests)
- the Kindle only makes OUTGOING connections; nothing listens on the device
- `host=` in the config pins which calibre machine(s) may be used
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import struct
import sys
import time
from datetime import datetime, timezone

APP_NAME = "KindleCalibreWireless"
APP_VERSION = 2
BROADCAST_PORTS = (54982, 48123, 39001, 44044, 59678)
REPLY_RE = re.compile(r"calibre wireless device client \(on (.*)\);(\d*),(\d+)$")
PACKET_LEN = 4096
DEFAULT_EXTS = "kfx,azw3,mobi,pdf,txt"
# formats the USB Kindle driver knows (listing / deletion allow-list)
BOOK_EXTS = {"azw", "mobi", "azw3", "prc", "azw1", "tpz", "azw4", "kfx", "pobi", "pdf", "txt", "azw8"}
# calibre KINDLE2.DELETE_EXTS
DELETE_EXTS = [".mbp", ".tan", ".pdr", ".ea", ".apnx", ".phl", ".mbp1", ".mbs", ".sdr", ".han"]
MIN_FREE_MARGIN = 1024 * 1024  # keep 1 MiB free on top of the book size

OPCODES = {
    "OK": 0, "SET_CALIBRE_DEVICE_INFO": 1, "SET_CALIBRE_DEVICE_NAME": 2,
    "GET_DEVICE_INFORMATION": 3, "TOTAL_SPACE": 4, "FREE_SPACE": 5,
    "GET_BOOK_COUNT": 6, "SEND_BOOKLISTS": 7, "SEND_BOOK": 8,
    "GET_INITIALIZATION_INFO": 9, "BOOK_DONE": 11, "NOOP": 12,
    "DELETE_BOOK": 13, "GET_BOOK_FILE_SEGMENT": 14, "GET_BOOK_METADATA": 15,
    "SEND_BOOK_METADATA": 16, "DISPLAY_MESSAGE": 17, "CALIBRE_BUSY": 18,
    "SET_LIBRARY_INFO": 19, "ERROR": 20,
}
OPNAMES = {v: k for k, v in OPCODES.items()}

EXIT_OK, EXIT_CONFIG, EXIT_AUTH, EXIT_PROTOCOL = 0, 2, 3, 4


# ---------------------------------------------------------------- utilities

def _sha1_pure(data: bytes) -> str:
    """Fallback SHA-1 (in case a stripped runtime lacks _hashlib/_sha1)."""
    h = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0]
    ml = len(data) * 8
    data += b"\x80" + b"\x00" * ((55 - len(data)) % 64) + struct.pack(">Q", ml)
    rol = lambda x, n: ((x << n) | (x >> (32 - n))) & 0xFFFFFFFF
    for i in range(0, len(data), 64):
        w = list(struct.unpack(">16I", data[i:i + 64]))
        for t in range(16, 80):
            w.append(rol(w[t - 3] ^ w[t - 8] ^ w[t - 14] ^ w[t - 16], 1))
        a, b, c, d, e = h
        for t in range(80):
            if t < 20:
                f, k = (b & c) | (~b & d), 0x5A827999
            elif t < 40:
                f, k = b ^ c ^ d, 0x6ED9EBA1
            elif t < 60:
                f, k = (b & c) | (b & d) | (c & d), 0x8F1BBCDC
            else:
                f, k = b ^ c ^ d, 0xCA62C1D6
            a, b, c, d, e = (rol(a, 5) + f + e + k + w[t]) & 0xFFFFFFFF, a, rol(b, 30), c, d
        h = [(x + y) & 0xFFFFFFFF for x, y in zip(h, (a, b, c, d, e))]
    return "".join(f"{x:08x}" for x in h)


def sha1_hex(text: str) -> str:
    data = text.encode("utf-8")
    try:
        import hashlib
        return hashlib.sha1(data).hexdigest()
    except Exception:
        return _sha1_pure(data)


class Log:
    def __init__(self, path: str | None, max_bytes: int = 256 * 1024):
        self.path, self.max_bytes = path, max_bytes

    def __call__(self, *parts) -> None:
        line = time.strftime("[%Y-%m-%d %H:%M:%S] ") + " ".join(str(p) for p in parts)
        if not self.path:
            print(line, file=sys.stderr, flush=True)
            return
        try:
            if os.path.exists(self.path) and os.path.getsize(self.path) > self.max_bytes:
                os.replace(self.path, self.path + ".1")
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass


def load_conf(path: str | None) -> dict:
    conf: dict = {}
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    conf[k.strip()] = v.strip()
    return conf


def atomic_write_json(path: str, obj) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def safe_lpath(lpath, exts: set | None = None) -> bool:
    """Relative path, no traversal / NUL / backslash / drive letter; optional ext check."""
    if not isinstance(lpath, str) or not lpath or "\0" in lpath or "\\" in lpath:
        return False
    if lpath.startswith("/") or re.match(r"^[A-Za-z]:", lpath):
        return False
    parts = [p for p in lpath.split("/") if p]
    if not parts or any(p in ("..", ".") for p in parts):
        return False
    if exts is not None:
        return ext_of(parts[-1]) in exts
    return True


def ext_of(name: str) -> str:
    return os.path.splitext(name)[1].lower().lstrip(".")


def inside(root: str, path: str) -> bool:
    real_root = os.path.realpath(root)
    real = os.path.realpath(path)
    return real.startswith(real_root + os.sep)


def iso_utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


# ---------------------------------------------------------------- discovery

def discover(timeout: float, bcast: str, log: Log, ports=BROADCAST_PORTS) -> list:
    """UDP 'hello' to all calibre broadcast ports; return every (host, port, name) that answers."""
    found: list = []
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for p in ports:
            try:
                sock.sendto(b"hello", (bcast, p))
            except OSError as e:
                log("broadcast send failed", p, e)
        end = time.time() + timeout
        while True:
            left = end - time.time()
            if left <= 0:
                break
            sock.settimeout(left)
            try:
                data, (host, _) = sock.recvfrom(1024)
            except socket.timeout:
                break
            m = REPLY_RE.search(data.decode("utf-8", "replace"))
            if m and (host, int(m.group(3))) not in [(h, pt) for h, pt, _ in found]:
                found.append((host, int(m.group(3)), m.group(1)))
                log("calibre answered:", host, "port", m.group(3), "name", m.group(1))
    finally:
        sock.close()
    return found


# ---------------------------------------------------------------- connection

class Conn:
    def __init__(self, sock: socket.socket, log: Log):
        self.sock, self.log, self.buf = sock, log, b""

    def _fill(self) -> None:
        chunk = self.sock.recv(65536)
        if not chunk:
            raise ConnectionError("calibre closed the connection")
        self.buf += chunk

    def recv_message(self):
        while b"[" not in self.buf:
            if len(self.buf) > 32:
                raise ValueError("bad frame header")
            self._fill()
        idx = self.buf.index(b"[")
        size = int(self.buf[:idx])
        while len(self.buf) < idx + size:
            self._fill()
        raw, self.buf = self.buf[idx:idx + size], self.buf[idx + size:]
        op, arg = json.loads(raw.decode("utf-8"))
        return OPNAMES.get(op, op), arg

    def recv_to_file(self, n: int, fh) -> None:
        """Consume exactly n raw bytes; write them to fh (or discard if fh is None)."""
        while n > 0:
            if not self.buf:
                self._fill()
            take, self.buf = self.buf[:n], self.buf[n:]
            if fh is not None:
                fh.write(take)
            n -= len(take)

    def send(self, opname: str, arg: dict) -> None:
        s = json.dumps([OPCODES[opname], arg], ensure_ascii=True).encode("ascii")
        self.sock.sendall(str(len(s)).encode("ascii") + s)

    def send_raw(self, data: bytes) -> None:
        self.sock.sendall(data)


# ---------------------------------------------------------------- library

def read_ccdb(path: str, root: str, log: Log) -> dict:
    """Kindle catalogue -> {lpath: {title, authors}} for books under root (dictionaries excluded)."""
    out: dict = {}
    if not path or not os.path.exists(path):
        return out
    try:
        import sqlite3
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
        try:
            rows = conn.execute(
                "SELECT p_location, p_titles_0_nominal, j_credits FROM Entries "
                "WHERE p_type = 'Entry:Item' AND p_location LIKE ?", (root.rstrip("/") + "/%",)).fetchall()
        finally:
            conn.close()
    except Exception as e:  # never fail the session because of the catalogue
        log("cc.db read failed:", e)
        return out
    prefix = root.rstrip("/") + "/"
    for loc, title, credits in rows:
        lpath = loc[len(prefix):]
        authors = []
        try:
            for c in json.loads(credits or "[]"):
                if c.get("kind", "Author") == "Author":
                    name = (c.get("name") or {}).get("display")
                    if name:
                        authors.append(name)
        except ValueError:
            pass
        out[lpath] = {"title": title or os.path.splitext(os.path.basename(lpath))[0],
                      "authors": authors or ["Unknown"]}
    return out


# ---------------------------------------------------------------- client

class Client:
    def __init__(self, args, conf: dict, log: Log):
        self.log = log
        self.root = (args.root or conf.get("root", "/mnt/us/documents")).rstrip("/")
        self.inbox = (args.inbox or conf.get("inbox", self.root + "/calibre")).rstrip("/")
        if not inside(self.root, self.inbox):
            raise SystemExit(f"inbox {self.inbox} must be inside root {self.root}")
        self.inbox_rel = os.path.relpath(self.inbox, self.root).replace(os.sep, "/")
        self.state_dir = args.state_dir or conf.get("state_dir", "/mnt/us/kingul/calibre")
        self.ccdb = args.ccdb if args.ccdb is not None else conf.get("ccdb", "/var/local/cc.db")
        self.password = args.password if args.password is not None else conf.get("password", "")
        self.allow_no_password = conf.get("allow_no_password", "0") == "1" or args.allow_no_password
        self.exts = [e.strip().lower() for e in conf.get("extensions", DEFAULT_EXTS).split(",") if e.strip()]
        self.device_name = conf.get("device_name", "Kindle")
        self.rescan_cmd = conf.get("rescan_cmd", "")
        self.idle_timeout = float(conf.get("idle_timeout", "180"))
        self.books_path = os.path.join(self.state_dir, "books.json")
        self.drive_path = os.path.join(self.state_dir, "driveinfo.json")
        os.makedirs(self.state_dir, exist_ok=True)
        os.makedirs(self.inbox, exist_ok=True)
        self.records = self._load_records()
        self.drive = self._load(self.drive_path, {})
        if not self.drive.get("device_store_uuid"):
            self.drive["device_store_uuid"] = os.urandom(16).hex()
            atomic_write_json(self.drive_path, self.drive)
        self.listing: dict = {}
        self.changed = False
        self.auth_failed = False

    @staticmethod
    def _load(path, default):
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return default

    def _load_records(self) -> dict:
        """books.json: list of calibre metadata dicts keyed by root-relative lpath.

        v1 stored inbox-relative lpaths; migrate them by prefixing the inbox folder."""
        recs, migrated = {}, False
        for md in self._load(self.books_path, []):
            lp = md.get("lpath", "")
            if lp and not os.path.exists(os.path.join(self.root, lp)) \
                    and os.path.exists(os.path.join(self.inbox, lp)):
                lp = f"{self.inbox_rel}/{lp}"
                md["lpath"], migrated = lp, True
            if lp:
                recs[lp] = md
        if migrated:
            self.log("migrated v1 lpaths in books.json")
            atomic_write_json(self.books_path, list(recs.values()))
        return recs

    def _save_records(self):
        atomic_write_json(self.books_path, list(self.records.values()))

    @staticmethod
    def _slim(md: dict) -> dict:
        md = dict(md)
        md.pop("thumbnail", None)
        md.pop("_series_sort_", None)
        return md

    def _free(self):
        st = os.statvfs(self.root)
        return st.f_bavail * st.f_frsize, st.f_blocks * st.f_frsize

    def _abs(self, lpath: str) -> str:
        return os.path.join(self.root, lpath)

    def build_listing(self) -> dict:
        """Everything calibre may see: catalogue books + files calibre sent (even if not yet indexed)."""
        listing = {}
        for lp, meta in read_ccdb(self.ccdb, self.root, self.log).items():
            if safe_lpath(lp, BOOK_EXTS) and os.path.isfile(self._abs(lp)):
                listing[lp] = meta
        for lp in list(self.records):
            if os.path.isfile(self._abs(lp)):
                listing.setdefault(lp, {})
            else:
                self.records.pop(lp)  # file vanished (deleted on the Kindle itself)
        self.listing = listing
        return listing

    def book_record(self, lp: str) -> dict:
        st = os.stat(self._abs(lp))
        if lp in self.records:
            md = dict(self.records[lp])
        else:
            meta = self.listing.get(lp, {})
            md = {"title": meta.get("title") or os.path.splitext(os.path.basename(lp))[0],
                  "authors": meta.get("authors") or ["Unknown"]}
        md["lpath"] = lp
        md["size"] = st.st_size
        md.setdefault("last_modified", iso_utc(st.st_mtime))
        return md

    # -- handlers ---------------------------------------------------------
    def h_init(self, c: Conn, arg):
        challenge = arg.get("passwordChallenge") or ""
        if not challenge and not self.allow_no_password:
            self.log("refusing: calibre has no wireless password set (set one, or allow_no_password=1)")
            raise PermissionError("calibre has no password")
        c.send("OK", {
            "appName": APP_NAME, "ccVersionNumber": APP_VERSION, "versionOK": True,
            "acceptedExtensions": self.exts,
            "extensionPathLengths": {e: 30 for e in self.exts},
            "maxBookContentPacketLen": PACKET_LEN,
            "canStreamBooks": True, "canStreamMetadata": True,
            "canReceiveBookBinary": True, "canDeleteMultipleBooks": True,
            "canSendOkToSendbook": True, "canAcceptLibraryInfo": True,
            "canUseCachedMetadata": False, "cacheUsesLpaths": True,
            "useUuidFileNames": False, "coverHeight": 240,
            "deviceKind": "Kindle", "deviceName": self.device_name,
            "passwordHash": sha1_hex(self.password + challenge) if self.password and challenge else "",
        })

    def h_device_info(self, c, arg):
        info = dict(self.drive)
        info["device_name"] = self.device_name
        c.send("OK", {"device_info": info, "version": str(APP_VERSION), "device_version": str(APP_VERSION)})

    def h_set_device_info(self, c, arg):
        if isinstance(arg, dict) and arg.get("device_store_uuid") == self.drive["device_store_uuid"]:
            self.drive = arg
            atomic_write_json(self.drive_path, self.drive)
        c.send("OK", {})

    def h_space(self, c, arg, which):
        free, total = self._free()
        c.send("OK", {"free_space_on_device": free} if which == "free" else {"total_space_on_device": total})

    def h_book_count(self, c, arg):
        listing = self.build_listing()
        self._save_records()
        books = []
        for lp in sorted(listing):
            try:
                books.append(self.book_record(lp))
            except OSError:
                continue
        self.log("listing", len(books), "books (", len(self.records), "with calibre metadata )")
        c.send("OK", {"count": len(books), "willStream": True, "willScan": True})
        for b in books:
            c.send("OK", b)

    def h_send_book(self, c: Conn, arg):
        lpath, length = arg.get("lpath"), int(arg.get("length") or 0)
        md = arg.get("metadata")
        reason = None
        if isinstance(lpath, str) and not lpath.startswith(self.inbox_rel + "/"):
            lpath = f"{self.inbox_rel}/{lpath}"  # everything calibre sends goes to the inbox
        if not safe_lpath(lpath, set(self.exts)):
            reason = "invalid file name"
        elif not isinstance(md, dict):
            reason = "invalid metadata"
        else:
            dest = self._abs(lpath)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if not inside(self.inbox, dest):
                reason = "path outside inbox"
            elif self._free()[0] < length + MIN_FREE_MARGIN:
                reason = "no space left on device"
        if reason:
            self.log("refuse SEND_BOOK", arg.get("lpath"), reason)
            c.send("ERROR", {"message": f"Kindle refused {arg.get('lpath')}: {reason}"})
            return  # calibre raises on ERROR and does not stream
        c.send("OK", {"lpath": lpath})
        part = dest + ".part"
        try:
            with open(part, "wb") as fh:
                c.recv_to_file(length, fh)
            os.replace(part, dest)
        except Exception:
            try:
                os.remove(part)
            except OSError:
                pass
            raise
        md = self._slim(md)
        md["lpath"] = lpath
        self.records[lpath] = md
        self.listing.setdefault(lpath, {})
        self._save_records()
        self.changed = True
        self.log("received", lpath, length, "bytes")

    def h_book_metadata(self, c, arg):
        data = arg.get("data") if isinstance(arg, dict) else None
        if isinstance(data, dict):
            lp = data.get("lpath")
            # adopt calibre metadata for any listed book (gives it a calibre uuid next time)
            if lp in self.records or lp in self.listing:
                self.records[lp] = self._slim(data)
        if isinstance(arg, dict) and arg.get("index", 0) + 1 >= arg.get("count", 0):
            self._save_records()

    def _delete_book_files(self, lp: str) -> bool:
        """Same files the USB Kindle driver removes: the book, then DELETE_EXTS sidecars."""
        path = self._abs(lp)
        if not (safe_lpath(lp, BOOK_EXTS) and inside(self.root, path) and os.path.isfile(path)):
            return False
        os.remove(path)
        stem = os.path.splitext(path)[0]
        for ext in DELETE_EXTS:
            for x in (stem + ext, path + ext):
                if not inside(self.root, x) or not os.path.exists(x):
                    continue
                if os.path.isdir(x):
                    shutil.rmtree(x, ignore_errors=True)
                else:
                    os.remove(x)
        d = os.path.dirname(path)  # remove now-empty sub folders, never root itself
        while d != self.root and inside(self.root, d) and d != self.inbox:
            try:
                os.rmdir(d)
            except OSError:
                break
            d = os.path.dirname(d)
        return True

    def h_delete(self, c, arg):
        lpaths = arg.get("lpaths") or []
        if not self.listing:
            self.build_listing()
        c.send("OK", {})
        for lp in lpaths:
            uuid = (self.records.get(lp) or {}).get("uuid", "none")
            if lp in self.listing and self._delete_book_files(lp):
                self.records.pop(lp, None)
                self.listing.pop(lp, None)
                self.changed = True
                self.log("deleted", lp)
            else:
                self.log("ignored delete (not listed / unsafe)", lp)
            c.send("OK", {"uuid": uuid})
        self._save_records()

    def h_get_file(self, c, arg):
        lp = arg.get("lpath")
        if not self.listing:
            self.build_listing()
        path = self._abs(lp) if safe_lpath(lp) else None
        if not path or lp not in self.listing or not inside(self.root, path) or not os.path.isfile(path):
            c.send("NOOP", {})  # calibre treats non-OK as failure
            return
        c.send("OK", {"fileLength": os.path.getsize(path)})
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(PACKET_LEN * 16)
                if not chunk:
                    break
                c.send_raw(chunk)

    def h_noop(self, c, arg):
        if arg.get("ejecting"):
            c.send("OK", {})
            raise StopIteration("ejected")
        if "count" in arg or "priKey" in arg:
            return  # cached-metadata flow; we never advertise caching
        c.send("OK", {})

    def h_message(self, c, arg):
        if arg.get("messageKind") == 1:
            self.auth_failed = True
            self.log("calibre says: wrong password")
        c.send("OK", {})

    # -- session ------------------------------------------------------------
    def serve(self, host: str, port: int) -> int:
        sock = socket.create_connection((host, port), timeout=10)
        sock.settimeout(self.idle_timeout)
        c = Conn(sock, self.log)
        self.log("connected to", host, port)
        table = {
            "GET_INITIALIZATION_INFO": self.h_init,
            "GET_DEVICE_INFORMATION": self.h_device_info,
            "SET_CALIBRE_DEVICE_INFO": self.h_set_device_info,
            "SET_CALIBRE_DEVICE_NAME": lambda c, a: c.send("OK", {}),
            "SET_LIBRARY_INFO": lambda c, a: c.send("OK", {}),
            "FREE_SPACE": lambda c, a: self.h_space(c, a, "free"),
            "TOTAL_SPACE": lambda c, a: self.h_space(c, a, "total"),
            "GET_BOOK_COUNT": self.h_book_count,
            "SEND_BOOK": self.h_send_book,
            "SEND_BOOKLISTS": lambda c, a: None,
            "SEND_BOOK_METADATA": self.h_book_metadata,
            "DELETE_BOOK": self.h_delete,
            "GET_BOOK_FILE_SEGMENT": self.h_get_file,
            "NOOP": self.h_noop,
            "DISPLAY_MESSAGE": self.h_message,
        }
        rc = EXIT_OK
        try:
            while True:
                op, arg = c.recv_message()
                h = table.get(op)
                if h is None:
                    self.log("unhandled opcode", op)
                    continue
                h(c, arg if isinstance(arg, dict) else {})
                if self.auth_failed:
                    rc = EXIT_AUTH
                    break
        except StopIteration:
            self.log("calibre ejected the device")
        except PermissionError:
            rc = EXIT_AUTH
        except socket.timeout:
            self.log("idle timeout, disconnecting")
        except (ConnectionError, OSError) as e:
            self.log("connection ended:", e)
        except ValueError as e:
            self.log("protocol error:", e)
            rc = EXIT_PROTOCOL
        finally:
            sock.close()
            if self.changed:
                self.after_change()
        return rc

    def after_change(self):
        if self.rescan_cmd:
            self.log("library changed; running rescan_cmd")
            os.system(self.rescan_cmd + " >/dev/null 2>&1")


def candidates(args, conf: dict, log: Log) -> list:
    """Ordered (host, port) list to try. `host=` (comma list) pins the allowed calibre machines."""
    pinned = [h.strip() for h in (args.host or conf.get("host", "")).split(",") if h.strip()]
    port = args.port or (int(conf["port"]) if conf.get("port") else None)
    ports = [int(x) for x in args.broadcast_ports.split(",")] if args.broadcast_ports else BROADCAST_PORTS
    found = discover(args.discover_timeout, args.broadcast, log, ports) if not (pinned and port) else []
    if pinned:
        allowed = [(h, p) for h, p, _ in found if h in pinned]
        for h, p, _ in found:
            if h not in pinned:
                log("ignoring calibre at", h, "(not in host=)")
        if port:  # direct fallback when discovery is skipped or blocked
            allowed += [(h, port) for h in pinned if (h, port) not in allowed]
        return allowed
    return [(h, p) for h, p, _ in found]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--conf", default="/mnt/us/kingul/calibre/calibre_wireless.conf")
    ap.add_argument("--root")
    ap.add_argument("--inbox")
    ap.add_argument("--state-dir")
    ap.add_argument("--ccdb")
    ap.add_argument("--password")
    ap.add_argument("--allow-no-password", action="store_true")
    ap.add_argument("--host", help="comma list of allowed calibre hosts")
    ap.add_argument("--port", type=int)
    ap.add_argument("--broadcast", default="255.255.255.255")
    ap.add_argument("--discover-timeout", type=float, default=3.0)
    ap.add_argument("--broadcast-ports", help="comma list (tests only; default: calibre's 5 ports)")
    ap.add_argument("--log", help="log file (default: stderr)")
    args = ap.parse_args(argv)

    conf = load_conf(args.conf)
    log = Log(args.log if args.log is not None else conf.get("log"))
    client = Client(args, conf, log)
    if os.path.exists(os.path.join(client.state_dir, "disabled")):
        log("disabled flag present; exiting")
        return EXIT_OK

    pidfile = os.path.join(client.state_dir, "client.pid")
    try:
        old = int(open(pidfile).read().strip())
        os.kill(old, 0)
        log("another client is running", old)
        return EXIT_OK
    except (OSError, ValueError):
        pass
    with open(pidfile, "w") as fh:
        fh.write(str(os.getpid()))
    try:
        cands = candidates(args, conf, log)
        if not cands:
            log("no usable calibre wireless server found")
            return EXIT_OK
        for host, port in cands:
            try:
                return client.serve(host, port)
            except OSError as e:
                log("cannot connect to", host, port, "-", e)
        return EXIT_OK
    finally:
        try:
            os.remove(pidfile)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
