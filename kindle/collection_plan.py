"""Pure logic for editing Kindle collections: working copy → change plan → catalog commands.

Rules learned on the device (KINDLE_COLLECTIONS_NOTES.md):
- `update … members` REPLACES the whole member list. So we always send the full desired list,
  built as "current list − removed + added" — cloud-only members (books not on the device,
  which the UI never shows) are carried over untouched.
- creating a collection = `insert` (empty) then `update members` (both verified).
- delete = `update members []` then `{"delete": {"type": "Collection", "uuid": …}}` (verified).
  An untyped `{"delete": {"uuid": …}}` answers ok but does nothing, and a typed delete of a collection
  that still has members is also a silent no-op — so we always empty it first. Member books stay.
- rename = `update … titles` (verified 2026-12-14).

Nothing here talks to the device; kindle.ccat.Catalog executes the commands.
"""
from __future__ import annotations

import copy
import json
import time
import uuid as uuidlib
from dataclasses import dataclass, field
from pathlib import Path


def working_copy(snapshot: dict) -> dict:
    """{uuid: {"title": str, "members": [member uuid…]}} — what the UI edits."""
    return {c["uuid"]: {"title": c["title"], "members": [m["uuid"] for m in c["members"]]}
            for c in snapshot.get("collections", [])}


def add_member(wc: dict, cuuid: str, book_uuid: str) -> None:
    m = wc[cuuid]["members"]
    if book_uuid not in m:
        m.append(book_uuid)


def remove_member(wc: dict, cuuid: str, book_uuid: str) -> None:
    m = wc[cuuid]["members"]
    if book_uuid in m:
        m.remove(book_uuid)


def new_collection(wc: dict, title: str) -> str:
    """New collections get a 'new:' key until applied (the real uuid is minted in plan())."""
    key = f"new:{uuidlib.uuid4()}"
    wc[key] = {"title": title, "members": []}
    return key


@dataclass
class Plan:
    creates: list = field(default_factory=list)   # (uuid, title, members)
    renames: list = field(default_factory=list)   # (uuid, old, new)
    updates: list = field(default_factory=list)   # (uuid, full members, added, removed)
    deletes: list = field(default_factory=list)   # (uuid, title)

    @property
    def empty(self) -> bool:
        return not (self.creates or self.renames or self.updates or self.deletes)

    def desired_after(self, current: dict) -> dict:
        """Expected working copy after a successful apply (for verification)."""
        out = copy.deepcopy(current)
        for u, title, members in self.creates:
            out[u] = {"title": title, "members": list(members)}
        for u, _old, new in self.renames:
            out[u]["title"] = new
        for u, members, _a, _r in self.updates:
            out[u]["members"] = list(members)
        for u, _t in self.deletes:
            out.pop(u, None)
        return out


def plan(current: dict, desired: dict, mint=lambda: str(uuidlib.uuid4())) -> Plan:
    """Diff two working copies (current = from the device, desired = edited)."""
    p = Plan()
    for key, d in desired.items():
        if key.startswith("new:") or key not in current:
            title = d["title"].strip()
            if title:
                p.creates.append((mint(), title, list(dict.fromkeys(d["members"]))))
            continue
        cur = current[key]
        if d["title"].strip() and d["title"].strip() != cur["title"]:
            p.renames.append((key, cur["title"], d["title"].strip()))
        removed = [m for m in cur["members"] if m not in d["members"]]
        added = [m for m in d["members"] if m not in cur["members"]]
        if added or removed:
            full = [m for m in cur["members"] if m not in removed] + added
            p.updates.append((key, full, added, removed))
    for key, cur in current.items():
        if key not in desired:
            p.deletes.append((key, cur["title"]))
    return p


def to_commands(p: Plan, now: int | None = None) -> list[list[dict]]:
    """Command batches, in a safe order: creates → members → renames → deletes.

    Each inner list is sent as one ChangeRequest."""
    now = int(now if now is not None else time.time())
    batches: list[list[dict]] = []
    for u, title, members in p.creates:
        batches.append([{"insert": {"type": "Collection", "uuid": u, "lastAccess": now,
                                    "titles": [{"display": title}], "isVisibleInHome": True,
                                    "isArchived": False, "collections": None}}])
        if members:
            batches.append([{"update": {"type": "Collection", "uuid": u, "members": members}}])
    for u, members, _a, _r in p.updates:
        batches.append([{"update": {"type": "Collection", "uuid": u, "members": members}}])
    for u, _old, new in p.renames:
        batches.append([{"update": {"type": "Collection", "uuid": u, "titles": [{"display": new}]}}])
    for u, _t in p.deletes:
        batches.append([{"update": {"type": "Collection", "uuid": u, "members": []}}])
        batches.append([{"delete": {"type": "Collection", "uuid": u}}])
    return batches


def summarize(p: Plan, titles_by_uuid: dict, current: dict) -> list[str]:
    """Human-readable change list (Korean UI)."""
    t = lambda u: titles_by_uuid.get(u, "(기기에 없는 책)")
    lines = []
    for _u, title, members in p.creates:
        lines.append(f"새 컬렉션 「{title}」 — 책 {len(members)}권")
    for u, old, new in p.renames:
        lines.append(f"이름 변경 「{old}」 → 「{new}」")
    for u, _full, added, removed in p.updates:
        name = current[u]["title"]
        part = []
        if added:
            part.append("추가 " + ", ".join(t(x) for x in added[:5]) + (" …" if len(added) > 5 else ""))
        if removed:
            part.append("제거 " + ", ".join(t(x) for x in removed[:5]) + (" …" if len(removed) > 5 else ""))
        lines.append(f"「{name}」 +{len(added)} −{len(removed)}: " + " / ".join(part))
    for _u, title in p.deletes:
        lines.append(f"컬렉션 삭제 「{title}」 (책은 지워지지 않음)")
    return lines


def verify(after: dict, expected: dict) -> list[str]:
    """Compare the device state read back after apply with what we expected."""
    issues = []
    for u, e in expected.items():
        a = after.get(u)
        if a is None:
            issues.append(f"「{e['title']}」 컬렉션이 기기에 없음")
            continue
        if a["title"] != e["title"]:
            issues.append(f"「{e['title']}」 이름이 「{a['title']}」로 남아 있음")
        if set(a["members"]) != set(e["members"]):
            issues.append(f"「{e['title']}」 책 목록 불일치 (기기 {len(a['members'])}권 / 기대 {len(e['members'])}권)")
    for u, a in after.items():
        if u not in expected:
            issues.append(f"「{a['title']}」 컬렉션이 남아 있음(삭제 안 됨)")
    return issues


def save_backup(snapshot: dict, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / time.strftime("collections-%Y%m%d-%H%M%S.json")
    path.write_text(json.dumps({"collections": snapshot.get("collections", [])}, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    return path
