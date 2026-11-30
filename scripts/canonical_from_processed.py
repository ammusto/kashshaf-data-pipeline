#!/usr/bin/env python3
"""Rebuild a book's canonical JSON from its tagged JSONL.

Stage 4 copies every page body into `data/processed/<id>.jsonl` unchanged. If
a book's canonical file is gone, and its source with it, the bodies in the
JSONL are the text. This writes them back as
`data/canonical/<corpus>.<original_id>.json` so the book can be tagged again
like any other.

    python scripts/canonical_from_processed.py --book 7035 7403

Pages that had no words were never written to the JSONL and do not come back.
The file is not overwritten unless you pass --force.
"""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from settings import DATA, METADATA
from metadata_tables import read_table


def rebuild(jsonl: Path, row: dict) -> dict:
    """The canonical book for one JSONL, parts and pages in their stored order."""
    parts: dict[int, dict] = {}
    for line in jsonl.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        page = json.loads(line)
        part = parts.setdefault(int(page["part_index"]), {"part": page.get("part_label") or "", "pages": []})
        part["pages"].append({
            "page_id": str(page["page_id"]),
            "page_number": page.get("page_number") or "",
            "body": page["body"],
            "footnote": "",
        })
    if not parts:
        raise ValueError(f"{jsonl.name} has no pages")
    # A part index is a position in the list, so a part with no pages keeps its place.
    ordered = [parts.get(i, {"part": "", "pages": []}) for i in range(max(parts) + 1)]
    return {"id": int(row["id"]), "corpus": row["corpus"], "original_id": str(row["original_id"]),
            "title": row.get("title") or "", "parts": ordered}


def check(book: dict, jsonl: Path) -> int:
    """Every stored body is in the rebuilt book at its part and page. Returns the page count."""
    n = 0
    for line in jsonl.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        page = json.loads(line)
        pages = book["parts"][int(page["part_index"])]["pages"]
        match = [p for p in pages if p["page_id"] == str(page["page_id"])]
        if len(match) != 1 or match[0]["body"] != page["body"]:
            raise ValueError(f"part {page['part_index']} page {page['page_id']} did not survive the rebuild")
        n += 1
    return n


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--book", nargs="+", required=True, help="book ids")
    ap.add_argument("--processed", type=Path, default=DATA / "processed")
    ap.add_argument("--out", type=Path, default=DATA / "canonical")
    ap.add_argument("--metadata", type=Path, default=METADATA)
    ap.add_argument("--force", action="store_true", help="overwrite an existing canonical file")
    args = ap.parse_args()

    table = read_table(args.metadata)
    rows = {str(int(r["id"])): r for r in table.to_dict("records") if pd.notna(r.get("id"))}
    args.out.mkdir(parents=True, exist_ok=True)
    failed = False
    for book_id in args.book:
        jsonl = args.processed / f"{book_id}.jsonl"
        row = rows.get(book_id)
        if row is None or not jsonl.exists():
            print(f"{book_id}: {'no row in ' + args.metadata.name if row is None else 'no ' + str(jsonl)}")
            failed = True
            continue
        row = {k: (None if pd.isna(v) else v) for k, v in row.items() if not isinstance(v, (list, dict))}
        target = args.out / f"{row['corpus']}.{row['original_id']}.json"
        if target.exists() and not args.force:
            print(f"{book_id}: {target.name} exists; not overwritten")
            continue
        book = rebuild(jsonl, row)
        pages = check(book, jsonl)
        target.write_text(json.dumps(book, ensure_ascii=False), encoding="utf-8")
        print(f"{book_id}: {target.name}, {len(book['parts'])} parts, {pages:,} pages")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
