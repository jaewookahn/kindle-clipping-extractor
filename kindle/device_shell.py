"""Root shell on the Kindle over telnet (port 2323) — shared by tools and the Mac app.

The device opens telnet only on demand (document "텔넷 켜기 (15분)" → telnet_trigger_daemon.sh,
ON_DEVICE_AUTO_SYNC.md §5). This module never opens it by itself; `telnet_open()` only checks.

Output parsing: busybox telnetd echoes every command we type, and long command lines come back
wrapped. So results are always fenced by markers whose literal text is split in the command we
send (`'<<''OUT'`), which means only the real output contains the whole marker.
"""
from __future__ import annotations

import base64
import hashlib
import socket
import time
from pathlib import Path

DEFAULT_IP = "192.168.0.205"
DEFAULT_PORT = 2323
TELNET_DEADLINE = "/var/run/telnet_trigger.deadline"


def telnet_open(ip: str = DEFAULT_IP, port: int = DEFAULT_PORT, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


class DeviceShell:
    def __init__(self, ip: str = DEFAULT_IP, port: int = DEFAULT_PORT):
        self.s = socket.create_connection((ip, port), timeout=10)
        self.s.settimeout(1.5)
        time.sleep(0.4)
        self._drain()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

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
        """Run a shell command; return everything the shell printed (echo included)."""
        ts = str(int(time.time() * 1000))
        self.s.sendall(f"{cmd}; printf '\\n%s%s:%s\\n' 'DONE_' '{ts}' \"$?\"\n".encode("utf-8"))
        buf = b""
        deadline = time.time() + timeout
        self.s.settimeout(0.5)
        needle = f"\nDONE_{ts}:".encode()
        while time.time() < deadline:
            try:
                chunk = self.s.recv(65536)
                if not chunk:
                    break
                buf += chunk
                if needle in buf:
                    time.sleep(0.05)
                    break
            except socket.timeout:
                continue
        return buf.decode("utf-8", errors="replace")

    def output(self, cmd: str, timeout: float = 30.0) -> str:
        """Run cmd and return only its stdout, fenced by split markers (no echo, no prompt)."""
        out = self.run(f"printf '%s\\n' '<<''OUT'; {{ {cmd} ; }} 2>&1; printf '\\n%s\\n' 'OUT''>>'", timeout)
        if "<<OUT" not in out or "OUT>>" not in out:
            raise RuntimeError(f"device output not received (timeout?): {out[-200:]!r}")
        body = out.split("<<OUT", 1)[1].split("OUT>>", 1)[0]
        return body.strip("\r\n")

    def read_bytes(self, remote: str, timeout: float = 60.0) -> bytes:
        """Fetch a (small) device file intact via base64."""
        b64 = self.output(f"base64 '{remote}' | tr -d '\\n'", timeout)
        return base64.b64decode("".join(b64.split()))

    def upload(self, local_path: Path, remote_path: str, mode: str = "755") -> str:
        """Upload via base64 chunks (short lines survive the telnet line editor) + sha256 check."""
        raw = Path(local_path).read_bytes()
        expected = hashlib.sha256(raw).hexdigest()
        b64 = base64.b64encode(raw).decode("ascii")
        tmp = "/tmp/_upload.b64"
        self.run(f"rm -f {tmp} '{remote_path}.tmp'", timeout=5)
        for i in range(0, len(b64), 600):
            self.run(f"printf '%s' '{b64[i:i + 600]}' >> {tmp}", timeout=5)
        res = self.run(f"base64 -d {tmp} > '{remote_path}.tmp' && mv '{remote_path}.tmp' '{remote_path}' && "
                       f"chmod {mode} '{remote_path}' && rm -f {tmp} && sha256sum '{remote_path}'", timeout=15)
        if expected not in res:
            raise RuntimeError(f"SHA mismatch for {remote_path}: expected={expected}\ngot={res[-300:]}")
        print(f"OK {remote_path} ({len(raw)} B, sha256={expected[:12]})")
        return expected

    def close_telnet_after(self) -> None:
        """Ask the trigger daemon to close telnet now (takes effect within ~60s, after we disconnect)."""
        self.run(f"date +%s > {TELNET_DEADLINE}", timeout=5)

    def close(self) -> None:
        try:
            self.s.close()
        except OSError:
            pass
