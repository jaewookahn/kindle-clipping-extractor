"""Kindle content catalog: read the library/collections and apply collection changes.

Verified on Colorsoft FW 5.19.6 (KINDLE_COLLECTIONS_NOTES.md):
- the catalog service listens on the device loopback 127.0.0.1:9101 and requires an
  `AuthToken:` header whose value is the per-boot token in /tmp/session_token
- `POST /query` reads, `POST /change` with {"commands":[…],"type":"ChangeRequest"} writes
  (insert Collection / update members / delete all verified)
So every call runs *on the device* (curl inside the telnet shell). The token is read there by
`$(cat /tmp/session_token)` and never travels to the Mac or into logs.

Reads use sqlite3 on /var/local/cc.db (read-only) because it is complete and fast.
"""
from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

from kindle.device_shell import DeviceShell

CCDB = "/var/local/cc.db"
SEP = "|~|"


class Catalog:
    def __init__(self, shell: DeviceShell):
        self.sh = shell
        self._n = 0

    # -- low level ------------------------------------------------------------
    def sql(self, q: str, retries: int = 6) -> list[list[str]]:
        """Read cc.db. The Kindle writes to it while indexing, so wait on locks and never treat an
        sqlite error line as a result row (that once turned "database is locked" into a fake uuid)."""
        if '"' in q:
            raise ValueError("use single quotes inside SQL")
        last = ""
        for attempt in range(retries):
            body = self.sh.output(f"sqlite3 -cmd '.timeout 8000' -separator '{SEP}' {CCDB} \"{q}\"", timeout=60)
            lines = [line for line in body.splitlines() if line.strip()]
            bad = [line for line in lines if "Error" in line and ("locked" in line or line.lstrip().startswith(("Error", "sqlite3:")))]
            if not bad:
                return [line.split(SEP) for line in lines]
            last = bad[0]
            time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"cc.db query failed: {last} — {q[:80]}")

    def _post(self, path: str, payload: dict) -> dict:
        self._n += 1
        remote = f"/tmp/_ccat_req_{self._n}.json"
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
            local = Path(fh.name)
        try:
            self.sh.upload(local, remote, "644")
        finally:
            local.unlink(missing_ok=True)
        body = self.sh.output(
            f"curl -s -m 20 -H \"AuthToken: $(cat /tmp/session_token)\" -H 'Content-Type: application/json' "
            f"--data @{remote} http://127.0.0.1:9101{path}; rm -f {remote}", timeout=60)
        start, end = body.find("{"), body.rfind("}")
        if start < 0 or end < start:
            raise RuntimeError(f"catalog gave no JSON for {path}: {body[-200:]!r}")
        return json.loads(body[start:end + 1])

    def query(self, payload: dict) -> dict:
        return self._post("/query", payload)

    def change(self, commands: list[dict]) -> dict:
        self._n += 1
        res = self._post("/change", {"commands": commands, "type": "ChangeRequest", "id": self._n})
        if not res.get("ok", False):
            raise RuntimeError(f"catalog refused change: {json.dumps(res, ensure_ascii=False)[:300]}")
        return res

    # -- snapshot -------------------------------------------------------------
    def snapshot(self) -> dict:
        """Library (on-device items) + collections with full member lists (incl. cloud-only members)."""
        books = []
        for r in self.sql("SELECT p_uuid, p_cdeKey, p_cdeType, p_location, p_titles_0_nominal, j_credits, "
                          "p_lastAccess, p_diskUsage, p_type FROM Entries "
                          "WHERE p_type LIKE 'Entry:Item%' AND p_location IS NOT NULL"):
            if len(r) < 9:
                continue
            uuid, key, ctype, loc, title, credits, last, size, ptype = r[:9]
            books.append({
                "uuid": uuid, "cde_key": key, "cde_type": ctype, "location": loc, "title": title,
                "authors": _authors(credits), "last_access": _int(last), "size": _int(size),
                "is_dictionary": ptype.endswith("Dictionary"),
            })
        cols = {}
        for r in self.sql("SELECT p_uuid, p_titles_0_nominal, p_lastAccess FROM Entries WHERE p_type='Collection'"):
            if len(r) >= 3:
                cols[r[0]] = {"uuid": r[0], "title": r[1], "last_access": _int(r[2]), "members": []}
        for r in self.sql("SELECT i_collection_uuid, i_member_uuid, i_order, i_member_cde_type, i_member_cde_key, "
                          "i_member_is_present FROM Collections ORDER BY i_collection_uuid, CAST(i_order AS INTEGER)"):
            if len(r) >= 6 and r[0] in cols:
                cols[r[0]]["members"].append({"uuid": r[1], "cde_type": r[3], "cde_key": r[4],
                                              "present": r[5] == "1"})
        return {"books": books, "collections": list(cols.values())}


def _int(v) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def _authors(credits: str) -> list[str]:
    out = []
    try:
        for c in json.loads(credits or "[]"):
            if c.get("kind", "Author") == "Author":
                name = (c.get("name") or {}).get("display")
                if name:
                    out.append(name)
    except (ValueError, AttributeError):
        pass
    return out
