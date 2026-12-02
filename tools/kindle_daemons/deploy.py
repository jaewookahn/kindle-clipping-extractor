#!/usr/bin/env python3
"""Deploy kingul (0.5s patch), watchdog, emergency.sh, and GitHub KSDK uploader to Kindle via telnet."""
import base64
import hashlib
import socket
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DAEMONS = ROOT / "tools" / "kindle_daemons"


class KindleTelnet:
    def __init__(self, ip: str, port: int = 2323):
        self.s = socket.create_connection((ip, port), timeout=10)
        self.s.settimeout(1.5)
        time.sleep(0.4)
        self._drain()

    def _drain(self) -> str:
        out = b""
        while True:
            try:
                chunk = self.s.recv(4096)
                if not chunk:
                    break
                out += chunk
            except socket.timeout:
                break
        return out.decode("utf-8", errors="replace")

    def run(self, cmd: str, timeout: float = 15.0) -> str:
        ts = str(int(time.time() * 1000))
        marker = f"DONE_{ts}"
        self.s.sendall(
            f"{cmd}; printf '\\n%s%s:%s\\n' 'DONE_' '{ts}' \"$?\"\n".encode("utf-8")
        )
        buf = b""
        deadline = time.time() + timeout
        self.s.settimeout(0.5)
        needle = f"\n{marker}:".encode()
        while time.time() < deadline:
            try:
                chunk = self.s.recv(4096)
                if not chunk:
                    break
                buf += chunk
                if needle in buf:
                    time.sleep(0.05)
                    break
            except socket.timeout:
                continue
        return buf.decode("utf-8", errors="replace")

    def upload(self, local_path: Path, remote_path: str, mode: str = "755"):
        raw = local_path.read_bytes()
        expected_sha = hashlib.sha256(raw).hexdigest()
        b64 = base64.b64encode(raw).decode("ascii")
        tmp_b64 = "/tmp/_upload.b64"
        self.run(f"rm -f {tmp_b64} '{remote_path}.tmp'", timeout=5)
        chunk_size = 600
        for i in range(0, len(b64), chunk_size):
            part = b64[i : i + chunk_size]
            self.run(f"printf '%s' '{part}' >> {tmp_b64}", timeout=5)
        res = self.run(
            f"base64 -d {tmp_b64} > '{remote_path}.tmp' && "
            f"mv '{remote_path}.tmp' '{remote_path}' && "
            f"chmod {mode} '{remote_path}' && "
            f"rm -f {tmp_b64} && "
            f"sha256sum '{remote_path}'",
            timeout=15,
        )
        if expected_sha not in res:
            raise RuntimeError(
                f"SHA mismatch for {remote_path}: expected={expected_sha}\ngot={res}"
            )
        print(f"OK {remote_path} ({len(raw)} B, sha256={expected_sha[:12]})")

    def close(self):
        self.s.close()


def main():
    ip = sys.argv[1] if len(sys.argv) > 1 else "192.168.0.205"
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 2323
    kt = KindleTelnet(ip, port)
    try:
        print(
            kt.run(
                "if [ -f /mnt/us/kingul/bin/kingul.orig ]; then echo BACKUP_EXISTS; "
                "elif [ -f /mnt/us/kingul/bin/kingul ]; then cp /mnt/us/kingul/bin/kingul /mnt/us/kingul/bin/kingul.orig && echo BACKED_UP; fi"
            )
        )
        kt.run(
            "killall kingul 2>/dev/null || true; "
            "for p in /var/run/kingul_daemon.pid /var/run/ksdk_sync_daemon.pid; do "
            "[ -f $p ] && kill $(cat $p) 2>/dev/null || true; rm -f $p; done"
        )

        kt.upload(ROOT / "scratch/kingul/kingul_fast", "/mnt/us/kingul/bin/kingul", "755")
        kt.upload(ROOT / "tools/ksdk_extract.sh", "/mnt/us/kingul/ksdk_extract.sh", "755")
        kt.upload(DAEMONS / "ksdk_extract_full.py", "/mnt/us/kingul/ksdk_extract_full.py", "755")
        kt.upload(DAEMONS / "kingul_daemon.sh", "/mnt/us/kingul/kingul_daemon.sh", "755")
        kt.upload(DAEMONS / "ksdk_sync_github.sh", "/mnt/us/kingul/ksdk_sync_github.sh", "755")
        kt.upload(DAEMONS / "ksdk_sync_daemon.sh", "/mnt/us/kingul/ksdk_sync_daemon.sh", "755")
        kt.upload(DAEMONS / "emergency.sh", "/mnt/us/emergency.sh", "755")

        has_conf = kt.run(
            "[ -f /mnt/us/kingul/github_sync.conf ] && echo CONF_EXISTS || echo CONF_MISSING"
        )
        if "CONF_MISSING" in has_conf:
            kt.upload(
                DAEMONS / "github_sync.conf.example",
                "/mnt/us/kingul/github_sync.conf",
                "600",
            )

        print("--- VERIFY KINGUL -v ---")
        print(kt.run("/mnt/us/kingul/bin/kingul -v"))

        print("--- VERIFY KSDK EXTRACT ---")
        print(
            kt.run(
                'DB=$(ls /mnt/us/system/ksdk/.annotations/amzn1.account.*/ksdk_annotation_v1.db | head -1); '
                'SQLITE_BIN=/usr/bin/sqlite3 sh /mnt/us/kingul/ksdk_extract.sh "$DB" > /tmp/test.tsv && '
                "wc -lc /tmp/test.tsv && rm -f /tmp/test.tsv",
                timeout=20,
            )
        )

        print("--- START EMERGENCY.SH ---")
        print(kt.run("sh /mnt/us/emergency.sh"))
        time.sleep(2.5)
        print("--- CHECK DAEMONS & KEYBOARD.CONF ---")
        print(
            kt.run(
                "echo kingul_pid=$(pidof kingul); "
                "echo kd=$(cat /var/run/kingul_daemon.pid 2>/dev/null); "
                "echo sd=$(cat /var/run/ksdk_sync_daemon.pid 2>/dev/null); "
                "grep -c Korean /var/local/system/keyboard.conf"
            )
        )

        print("--- TEST AUTO-RESPAWN (kill kingul -> wait 2.5s) ---")
        kt.run("killall kingul")
        time.sleep(2.5)
        print(
            kt.run(
                "echo new_kingul_pid=$(pidof kingul); "
                "tail -n 6 /mnt/us/kingul/daemon.log"
            )
        )
    finally:
        kt.close()


if __name__ == "__main__":
    main()
