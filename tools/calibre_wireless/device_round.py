#!/usr/bin/env python3
"""Real-device round for the Calibre wireless client, over the existing telnet shell.

Phases (run one at a time; every phase except `check`/`status` writes to the device
and needs the user's explicit approval first):

  check   read-only: py3_slim modules, free space, scanner props, reachability of calibre
  deploy  WRITE: /mnt/us/kingul/calibre/{calibre_wireless.py, calibre_wireless.conf(600)}
          (password is read from the local calibre prefs and never printed)
  run     WRITE: start the client once in the background (no boot hook)
  stop    WRITE: stop a running client (kill the pid in client.pid)
  status  read-only: client log, inbox listing, books.json summary

Usage: python device_round.py <phase> [kindle_ip]
Env CW_PIN_HOSTS=ip1,ip2 adds `host=` (allowed calibre machines), CW_PORT=9090 adds `port=` (skip discovery).
"""
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "kindle_daemons"))
from deploy import KindleTelnet  # noqa: E402

PY = "/mnt/us/kingul/py3_slim/bin/python3.12"
CW = "/mnt/us/kingul/calibre"
INBOX = "/mnt/us/documents/calibre"
CALIBRE_PREFS = Path.home() / "Library/Preferences/calibre/device_drivers_SMART_DEVICE_APP.py.json"


def calibre_settings():
    ec = json.loads(CALIBRE_PREFS.read_text())["extra_customization"]
    return {"password": ec[2], "use_port": ec[4], "port": ec[5]}


def check(kt):
    cmds = [
        ("py3_slim modules", f"{PY} -c \"import socket,select,json,hashlib,struct,re,argparse,os; "
                             f"print('mods ok', hashlib.sha1(b'x').hexdigest()[:8])\" 2>&1 | tail -3"),
        ("free space", "df -k /mnt/us | tail -1"),
        ("wlan0", "ip -4 addr show wlan0 2>/dev/null | grep inet || ifconfig wlan0 | grep 'inet '"),
        # UDP discovery only (a bare TCP probe would count as a failed device connection in calibre)
        ("calibre discovery (UDP)", f"{PY} -c \"import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); "
                                    f"s.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1); s.settimeout(3); "
                                    f"s.sendto(b'hello',('255.255.255.255',54982)); print(s.recvfrom(200))\" 2>&1 | tail -2"),
        ("scanner props", "lipc-probe -v com.lab126.scanner 2>&1 | head -40"),
        ("existing daemons", "for p in /var/run/kingul_daemon.pid /var/run/ksdk_sync_daemon.pid; do "
                             "echo $p=$(cat $p 2>/dev/null); done"),
        ("inbox exists?", f"ls -la {INBOX} 2>&1 | head -5; ls -la {CW} 2>&1 | head -5"),
    ]
    for title, cmd in cmds:
        print(f"--- {title}")
        print(kt.run(cmd, timeout=20).strip())


def deploy(kt):
    s = calibre_settings()
    if not s["password"]:
        raise SystemExit("calibre wireless password is empty — set one in calibre first")
    print(kt.run(f"mkdir -p {CW} && chmod 700 {CW} && echo mkdir-ok"))
    kt.upload(HERE / "calibre_wireless.py", f"{CW}/calibre_wireless.py", "755")
    conf = "\n".join([
        f"password={s['password']}",
        f"inbox={INBOX}",
        f"state_dir={CW}",
        "extensions=kfx,azw3,mobi,pdf,txt",
        "device_name=Kindle Colorsoft",
        "idle_timeout=180",
        f"log={CW}/calibre.log",
        *( [f"host={os.environ['CW_PIN_HOSTS']}"] if os.environ.get('CW_PIN_HOSTS') else [] ),
        *( [f"port={os.environ['CW_PORT']}"] if os.environ.get('CW_PORT') else [] ),
        "",
    ])
    fd, tmp = tempfile.mkstemp(prefix="cwconf_")
    try:
        os.write(fd, conf.encode("utf-8"))
        os.close(fd)
        os.chmod(tmp, 0o600)
        kt.upload(Path(tmp), f"{CW}/calibre_wireless.conf", "600")
    finally:
        os.remove(tmp)
    print(kt.run(f"ls -la {CW}"))


def run(kt):
    print(kt.run(f"nohup {PY} {CW}/calibre_wireless.py --conf {CW}/calibre_wireless.conf "
                 f"</dev/null >/dev/null 2>&1 & echo started pid=$!"))


def stop(kt):
    print(kt.run(f"P=$(cat {CW}/client.pid 2>/dev/null); [ -n \"$P\" ] && kill $P && echo stopped $P || echo not-running"))


def status(kt):
    print(kt.run(f"tail -n 25 {CW}/calibre.log 2>&1; echo ---; ls -la {INBOX} 2>&1 | head -20; echo ---; "
                 f"{PY} -c \"import json; b=json.load(open('{CW}/books.json')); "
                 f"print(len(b), 'books:', [x.get('lpath') for x in b])\" 2>&1 | tail -2; "
                 f"echo client_pid=$(cat {CW}/client.pid 2>/dev/null)", timeout=20))


def main():
    phase = sys.argv[1] if len(sys.argv) > 1 else "check"
    ip = sys.argv[2] if len(sys.argv) > 2 else "192.168.0.205"
    kt = KindleTelnet(ip, 2323)
    try:
        {"check": check, "deploy": deploy, "run": run, "stop": stop, "status": status}[phase](kt)
    finally:
        kt.close()


if __name__ == "__main__":
    main()
