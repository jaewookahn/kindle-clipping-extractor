#!/usr/bin/env python3
"""Clippings DB(클리핑 1개 = row 1개)를 Notion 에 만든다.

스키마 정본: ~/prj/reading_manager/DATA_MODEL.md §5.
`Book` 은 통합 Books DB(`--books-db`, tools/notion_create_books_db.py 로 만든 것)로,
`Attached To` 는 자기 자신으로 relation 을 건다. 부모 페이지는 Books DB 와 같은 곳.
자기 참조는 DB 가 생긴 뒤에야 id 를 알 수 있어 생성 후 PATCH 로 붙인다.

기존 DB·페이지는 읽기만 한다 — 수정·삭제하지 않는다.

    python tools/notion_create_clippings_db.py --books-db <ID> [--title "Clippings"]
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


def _opts(*names):
    return {"options": [{"name": n} for n in names]}


def schema(books_db_id: str) -> dict:
    return {
        "Title":           {"title": {}},
        "Clip Key":        {"rich_text": {}},
        "Book":            {"relation": {"database_id": books_db_id, "single_property": {}}},
        "Book Key":        {"rich_text": {}},
        "Medium":          {"select": _opts("paper", "kindle")},
        "Primary Source":  {"select": _opts("kindle-ksdk", "kindle-kfx", "kindle-myclippings", "paper-ocr")},
        "Sources":         {"multi_select": _opts("kindle-ksdk", "kindle-kfx", "kindle-myclippings", "paper-ocr")},
        "Content Origin":  {"select": _opts("kfx-original", "recovered", "myclippings-truncated",
                                            "ocr-corrected", "ocr-raw")},
        "Positions":       {"rich_text": {}},
        "Type":            {"select": _opts("highlight", "note", "bookmark")},
        "Device":          {"multi_select": {"options": []}},
        "Location Start":  {"number": {"format": "number"}},
        "Location End":    {"number": {"format": "number"}},
        "Page":            {"number": {"format": "number"}},
        "Chapter":         {"rich_text": {}},
        # COLOR_CENSUS.md 실측 6색. 새 색은 Notion 이 쓰기 시점에 자동으로 옵션을 만든다.
        "Color":           {"select": _opts("yellow", "dark_blue", "pink", "blue", "green", "orange")},
        "Tags":            {"multi_select": {"options": []}},
        "Added":           {"date": {}},
        "Note":            {"rich_text": {}},
        "Paraphrase":      {"rich_text": {}},
        "Extracted At":    {"date": {}},
        "Extract Source":  {"select": _opts("device", "cache")},
        "Recovered":       {"checkbox": {}},
        "Needs Review":    {"checkbox": {}},
        "Superseded By":   {"rich_text": {}},
    }


def main() -> int:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    ap = argparse.ArgumentParser()
    ap.add_argument("--books-db", required=True)
    ap.add_argument("--title", default="Clippings")
    args = ap.parse_args()

    token, books_db = os.environ["NOTION_TOKEN"], args.books_db
    h = {"Authorization": f"Bearer {token}", "Notion-Version": VERSION,
         "Content-Type": "application/json"}

    r = requests.get(f"{API}/databases/{books_db}", headers=h, timeout=30)
    r.raise_for_status()
    parent = r.json()["parent"]
    if parent.get("type") != "page_id":
        print(f"Books DB 부모가 페이지가 아님: {parent}", file=sys.stderr)
        return 1

    r = requests.post(f"{API}/databases", headers=h, timeout=60, json={
        "parent": {"type": "page_id", "page_id": parent["page_id"]},
        "title": [{"type": "text", "text": {"content": args.title}}],
        "properties": schema(books_db),
    })
    if r.status_code >= 400:
        print(f"생성 실패 {r.status_code}: {r.text}", file=sys.stderr)
        return 1
    db_id = r.json()["id"]

    r = requests.patch(f"{API}/databases/{db_id}", headers=h, timeout=60, json={
        "properties": {"Attached To": {"relation": {"database_id": db_id, "single_property": {}}}},
    })
    if r.status_code >= 400:
        print(f"DB 는 생겼으나 Attached To 추가 실패 {r.status_code}: {r.text}  (db={db_id})",
              file=sys.stderr)
        return 1

    props = {k: v["type"] for k, v in r.json()["properties"].items()}
    print(json.dumps({"id": db_id, "url": r.json().get("url"),
                      "parent_page_id": parent["page_id"], "properties": props},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
