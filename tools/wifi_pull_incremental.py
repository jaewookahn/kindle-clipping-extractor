"""
telnetd(루트 쉘) + busybox nc 로 KSDK 증분 추출을 그때그때 받는다.

전제: 기기에 이미 mrinstaller_httpd.sh 가 배포돼 있고, ;log mrpi 로
telnetd 를 띄운 뒤 USB 를 뽑은 상태(USB 연결 중엔 wlan0 이 실제로 안
나간다 — KINDLE_ANNOTATION_OUTAGE.md §18.4).

기기에다 미리 전체 추출을 만들어 두지 않는다 — since_ms 를 여기서 정해서
ksdk_extract.sh 를 그 자리에서 돌리고, 표준출력을 곧장 busybox nc 로
넘겨 받는다. 기기에 중간 파일이 안 남는다.

사용법:
    python3 wifi_pull_incremental.py <기기IP> [since_ms] [출력파일]
"""
import socket
import sys
import time
from pathlib import Path

TELNET_PORT = 2323
XFER_PORT = 9098


def _telnet_recv(sock, wait=0.3):
    time.sleep(wait)
    sock.settimeout(2)
    data = b""
    try:
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    except socket.timeout:
        pass
    return data


def pull_incremental(ip, since_ms, out_path,
                      telnet_port=TELNET_PORT, xfer_port=XFER_PORT):
    t = socket.create_connection((ip, telnet_port), timeout=5)
    _telnet_recv(t, 0.5)  # 배너 버림

    t.sendall(b"ls -d /mnt/us/system/ksdk/.annotations/amzn1.account.* | head -1\n")
    out = _telnet_recv(t, 0.5).decode(errors="replace")
    acct_dir = None
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("/mnt/us/system/ksdk/.annotations/amzn1.account."):
            acct_dir = line
            break
    if not acct_dir:
        t.close()
        raise RuntimeError(f"계정 폴더를 못 찾음. 응답: {out!r}")
    db = f"{acct_dir}/ksdk_annotation_v1.db"

    cmd = (f"sh /mnt/us/extensions/MRInstaller/bin/ksdk_extract.sh "
           f"{db} {since_ms} | busybox nc -lp {xfer_port} &\n")
    t.sendall(cmd.encode())
    _telnet_recv(t, 1.0)

    with socket.create_connection((ip, xfer_port), timeout=15) as x:
        with open(out_path, "wb") as f:
            while True:
                chunk = x.recv(65536)
                if not chunk:
                    break
                f.write(chunk)

    t.close()
    return Path(out_path).stat().st_size


if __name__ == "__main__":
    ip = sys.argv[1]
    since_ms = sys.argv[2] if len(sys.argv) > 2 else "0"
    out_path = sys.argv[3] if len(sys.argv) > 3 else "incremental_pull.tsv"
    n = pull_incremental(ip, since_ms, out_path)
    print(f"받음: {out_path} ({n:,} bytes)")
