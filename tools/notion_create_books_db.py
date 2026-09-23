#!/usr/bin/env python3
"""통합 Books DB(책 1권 = row 1개, 종이책·킨들 공통)를 Notion 에 만든다.

속성 근거: reading_manager `ARCHITECTURE.md` §3.1, `DATA_MODEL.md` §8.2,
`docs/CLIPPING_INTEGRATION_PLAN_v3.md` §5.4. 줄줄이 앱이 이미 쓰는 속성 이름
(Title·Author·Publisher·ISBN·Pages·PubDate·Category·Description)은 그대로 둔다 —
앱 코드를 안 고쳐도 같은 이름으로 써진다. 표지는 속성이 아니라 page cover 다
(줄줄이 관례).

Clippings DB 와 같은 부모 페이지에 만들고, `--relink` 를 주면 Clippings DB 의
`Book` relation 을 이 새 DB 로 다시 건다. 기존 책 DB 들은 읽지도 고치지도 않는다.

    python tools/notion_create_books_db.py --clippings-db <ID> [--relink]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

API = "https://api.notion.com/v1"
VERSION = "2022-06-28"
SOURCES = ("kindle-ksdk", "kindle-kfx", "kindle-myclippings", "paper-ocr")


def _opts(*names):
    return {"options": [{"name": n} for n in names]}


SCHEMA = {
    "Title":             {"title": {}},                 # 표시용 — 알라딘 정본 (§8.2)
    "Author":            {"rich_text": {}},
    "Book Key":          {"rich_text": {}},
    "Primary Medium":    {"select": _opts("paper", "kindle")},
    "ISBN":              {"rich_text": {}},
    "ASIN":              {"rich_text": {}},
    "Publisher":         {"rich_text": {}},
    "PubDate":           {"rich_text": {}},
    "Category":          {"rich_text": {}},
    "Description":       {"rich_text": {}},
    "Pages":             {"number": {"format": "number"}},   # 인쇄 쪽수(알라딘)
    "Kindle Page Count": {"number": {"format": "number"}},   # 킨들 추정 — Pages 와 분리
    "Kindle Title":      {"rich_text": {}},                  # 원문 보존, 표시 안 함
    "Kindle Author":     {"rich_text": {}},
    "Needs Book Review": {"checkbox": {}},
    "Sources":           {"multi_select": _opts(*SOURCES)},
    "Devices":           {"multi_select": {"options": []}},
    "Highlights":        {"number": {"format": "number"}},
    "Notes":             {"number": {"format": "number"}},
    "Bookmarks":         {"number": {"format": "number"}},
    "Last Highlighted":  {"date": {}},
    "Last Synced":       {"date": {}},
}


def main() -> int:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    ap = argparse.ArgumentParser()
    ap.add_argument("--clippings-db", required=True)
    ap.add_argument("--title", default="Books")
    ap.add_argument("--relink", action="store_true",
                    help="Clippings DB 의 Book relation 을 새 DB 로 다시 건다")
    args = ap.parse_args()

    h = {"Authorization": f"Bearer {os.environ['NOTION_TOKEN']}",
         "Notion-Version": VERSION, "Content-Type": "application/json"}

    r = requests.get(f"{API}/databases/{args.clippings_db}", headers=h, timeout=30)
    r.raise_for_status()
    parent = r.json()["parent"]

    r = requests.post(f"{API}/databases", headers=h, timeout=60, json={
        "parent": {"type": "page_id", "page_id": parent["page_id"]},
        "title": [{"type": "text", "text": {"content": args.title}}],
        "properties": SCHEMA,
    })
    if r.status_code >= 400:
        print(f"생성 실패 {r.status_code}: {r.text}", file=sys.stderr)
        return 1
    books = r.json()
    out = {"id": books["id"], "url": books.get("url"), "parent_page_id": parent["page_id"],
           "properties": {k: v["type"] for k, v in books["properties"].items()}}

    if args.relink:
        # 대상 DB 가 다른 relation 으로의 변경은 제자리 수정이 안 될 수 있어,
        # 지웠다가 다시 건다. Clippings DB 가 비어 있을 때만 안전하다 — 확인한다.
        q = requests.post(f"{API}/databases/{args.clippings_db}/query", headers=h,
                          timeout=30, json={"page_size": 1}).json()
        if q.get("results"):
            print("Clippings DB 에 row 가 있어 relation 을 지우지 않습니다 — 수동 확인 필요",
                  file=sys.stderr)
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 1
        for props in ({"Book": None},
                      {"Book": {"relation": {"database_id": books["id"], "single_property": {}}}}):
            r = requests.patch(f"{API}/databases/{args.clippings_db}", headers=h,
                               timeout=60, json={"properties": props})
            if r.status_code >= 400:
                print(f"relation 재연결 실패 {r.status_code}: {r.text}", file=sys.stderr)
                print(json.dumps(out, ensure_ascii=False, indent=2))
                return 1
        out["clippings_book_relation"] = r.json()["properties"]["Book"]["relation"]["database_id"]

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
