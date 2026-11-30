"""Check the canonical folder before anything is tagged from it. Reads; changes nothing.

    python scripts/check_canonical.py [--canonical DIR] [--processes N]

It answers four questions and exits 1 if any check marked MUST fails.

  Is every book there, once, and is it the book the master says?
    MUST  one file for each in-corpus row of books.tsv and no other file
    MUST  each file is JSON whose id, corpus and original_id are the row's
    MUST  each file carries the present cleaner's stamp
  Is each file well formed?
    MUST  a book has pages, a page has a page_id and a body that is text
    MUST  within a part the page_ids are whole numbers that rise and do not repeat
    MUST  no heading id is used twice in a book
          headings not opened and closed on one page, and headings whose parent is
          not an earlier heading, are counted: the sources have them (OpenITI puts a
          page marker inside a heading; Shamela's contents list is not in page order)
    MUST  no page is over the page guard's limit
          pages with no words are counted (the tagger leaves them out)
  Is the text clean?
    MUST  the cleaner run again changes no page (so nothing is half cleaned)
    MUST  nothing the cleaner is there to remove is left: tags, entities, OpenITI
          marks, page markers, milestones, URLs, rules, invisible characters,
          vowel marks on nothing, the Unicode replacement character
          Latin letters, percent signs and other things that may be real are
          counted and shown, not failed
          every character in the corpus is counted by kind, and the rare ones listed
          the longest words are listed: a word of 25 letters is two words joined
  Is the conversion steady?
          (run separately: convert a book twice and compare the two files.)

Writes data/canonical_check.txt (the summary) and data/canonical_check.tsv (one line a finding).
"""
import argparse
import collections
import json
import multiprocessing
import os
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from settings import DATA, METADATA  # noqa: E402

WORD = re.compile(r"[ء-يٱ-ۓ]+")
MARKS = re.compile(r"[ً-ٰٟـ]")
TITLE_OPEN = re.compile(r"<title\s+id=(\d+)\s+parent=(\d+)\s*>")
ANY_TITLE = re.compile(r"</?title\b[^>]*>")
# What must not be left. Each is (name, pattern); headings are taken out before the search.
LEFT = [
    ("html tag", re.compile(r"</?[A-Za-z!][^<>]{0,200}>")),
    ("html entity", re.compile(r"&(?:[A-Za-z]+|#\d+|#x[0-9A-Fa-f]+);")),
    ("OpenITI @ mark", re.compile(r"@{1,2}(?:HAD|QUR|NUM|AUTO|CHECK|MS)?\d*")),
    ("OpenITI page marker", re.compile(r"\bPage[VW]\w*P\w*|\bV\d+P\d+\b")),
    ("OpenITI milestone", re.compile(r"\bms\d+\b")),
    ("OpenITI verse markup", re.compile(r"%~%")),
    ("hash mark", re.compile(r"#")),
    ("angle bracket that is not a heading's (the reader deletes what is between two)", re.compile(r"[<>]")),
    ("url", re.compile(r"(?:https?|ftp)://\S|www\.\S")),
    ("not sign", re.compile(r"¬")),
    ("rule of = or _", re.compile(r"={3,}|_")),
    ("two or more pipes", re.compile(r"\|{2,}")),
    ("invisible character", re.compile(r"[​-‏‪-‮⁦-⁩﻿   ]")),
    ("replacement character", re.compile("�")),
    ("control character or tab", re.compile(r"[\x00-\x09\x0B-\x1F\x7F]")),
    ("format control or private-use character", re.compile("[\u2060-\u2064\u206A-\u206F\u061C\uE000-\uF8FF]")),
    ("space at the edge of the page", re.compile(r"^\s|\s$")),
    ("two spaces", re.compile(r"[^\S\n]{2,}")),
    ("three line breaks", re.compile(r"\n{3,}")),
]
# What may be real: counted and shown.
SEEN = [
    ("Latin word", re.compile(r"[A-Za-z]{2,}")),
    ("percent sign", re.compile(r"%")),
    ("angle brackets with Arabic inside", re.compile(r"<[^<>\n]{1,40}>")),
    ("word of 25 letters or more", re.compile(r"[ء-ي]{25,}")),
    ("tatweel run of 4 or more", re.compile(r"ـ{4,}")),
    ("spaced-out web address", re.compile(r"www\. |https?: ?/ ?/")),
]
# As the sources have them, and so in the canonical files before 27 November 2026 too: counted.
SOURCE = ("heading not opened and closed on the page", "heading whose parent is not an earlier heading")


def check(job):
    path, row = job
    name = os.path.basename(path)
    out = []                                   # (kind, MUST or seen, detail)
    add = lambda kind, must, detail="": out.append((kind, must, detail))
    counts = collections.Counter(); chars = collections.Counter(); long_words = []
    try:
        j = json.load(open(path, encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return name, [("not JSON", True, str(e)[:80])], counts, chars, long_words
    from body_clean import clean_body_v2, STRAY_MARKS
    import page_guard
    for key in ("id", "corpus", "original_id"):
        if row is not None and str(j.get(key)) != row[key]:
            add("header differs from books.tsv", True, f"{key}: {j.get(key)!r} for {row[key]!r}")
    if j.get("cleaner_version") != 2:
        add("no stamp of the present cleaner", True, repr(j.get("cleaner_version")))
    parts = j.get("parts") or []
    if not any(part.get("pages") for part in parts):
        add("no pages", True)
    seen_titles = set(); last_title = 0
    for part in parts:
        last = None
        for page in part.get("pages") or []:
            counts["pages"] += 1
            pid, body = page.get("page_id"), page.get("body")
            where = f"part {part.get('part')!r} page_id {pid}"
            if not isinstance(body, str):
                add("body is not text", True, where); continue
            try:
                n = int(str(pid))
                if last is not None and n <= last:
                    add("page_id does not rise", True, f"{where} after {last}")
                last = n
            except (TypeError, ValueError):
                add("page_id is not a whole number", True, where)
            words = WORD.findall(MARKS.sub("", ANY_TITLE.sub(" ", body)))
            counts["words"] += len(words)
            if not words:
                counts["pages with no words"] += 1
            if len(words) > page_guard.LIMIT:
                add("page over the limit", True, f"{where}: {len(words):,} words")
            for w in words:
                if len(w) >= 25 and len(long_words) < 5:
                    long_words.append(w)
            # entries of the source's contents list that the text does not mark
            for entry in page.get("toc_only") or ():
                counts["contents-only entries"] += 1
                if not (isinstance(entry, dict) and isinstance(entry.get("id"), int) and isinstance(entry.get("parent"), int)
                        and isinstance(entry.get("title"), str) and entry["title"].strip()):
                    add("contents-only entry is not {id, parent, title}", True, where); continue
                if entry["id"] in seen_titles:
                    add("heading id used twice", True, f"{where}: id {entry['id']} (contents-only)")
                seen_titles.add(entry["id"])
            # headings
            opens = list(TITLE_OPEN.finditer(body))
            if len(opens) != body.count("</title>") or len(ANY_TITLE.findall(body)) != 2 * len(opens):
                counts["heading not opened and closed on the page"] += 1
                if counts["heading not opened and closed on the page"] == 1:
                    add("heading not opened and closed on the page", False, where)
            for m in opens:
                tid, parent = int(m.group(1)), int(m.group(2))
                if tid in seen_titles:
                    add("heading id used twice", True, f"{where}: id {tid}")
                if parent and parent not in seen_titles:
                    counts["heading whose parent is not an earlier heading"] += 1
                    if counts["heading whose parent is not an earlier heading"] == 1:
                        add("heading whose parent is not an earlier heading", False, f"{where}: id {tid} parent {parent}")
                seen_titles.add(tid); last_title = tid
            # clean?
            if clean_body_v2(body) != body:
                add("the cleaner run again changes the page", True, where)
            text = ANY_TITLE.sub(" ", body)
            stripped = body
            for kind, rx in LEFT:
                target = stripped if kind.startswith(("space at", "two spaces", "three line")) else text
                m = rx.search(target)
                if m:
                    add("left in the text: " + kind, True, f"{where}: {target[max(0, m.start() - 15):m.end() + 15]!r}")
            m = STRAY_MARKS.search(body)
            if m:
                add("left in the text: vowel mark on nothing", True, f"{where}: {body[max(0, m.start() - 12):m.end() + 8]!r}")
            for kind, rx in SEEN:
                found = rx.findall(text)
                if kind == "angle brackets with Arabic inside":
                    found = [f for f in found if re.search(r"[ء-ي]", f)]
                if found:
                    counts[kind] += len(found)
                    if counts[kind] == len(found):
                        add(kind, False, f"{where}: {found[0][:40]!r}")
            chars.update(text)
    return name, out, counts, chars, long_words


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--canonical", type=Path, default=DATA / "canonical")
    ap.add_argument("--processes", type=int, default=8)
    args = ap.parse_args()
    from metadata_tables import read_table
    books = read_table(METADATA, dtype=str, keep_default_na=False)
    rows = {f"{r['corpus']}.{r['original_id']}.json": {"id": r["id"], "corpus": r["corpus"], "original_id": r["original_id"],
                                                        "paginated": r.get("paginated", "")}
            for _, r in books[books["in_corpus"] == "1"].iterrows()}
    have = {p.name for p in args.canonical.glob("*.json")}
    findings = []
    for name in sorted(set(rows) - have): findings.append((name, "no canonical file for a book in the corpus", True, ""))
    for name in sorted(have - set(rows)): findings.append((name, "a canonical file for no book in the corpus", True, ""))
    with multiprocessing.Pool(args.processes) as pool:
        results = pool.map(check, [(str(args.canonical / n), rows.get(n)) for n in sorted(have)], chunksize=8)
    totals = collections.Counter(); chars = collections.Counter(); long_words = collections.Counter()
    for name, out, counts, ch, lw in results:
        totals.update(counts); chars.update(ch); long_words.update(lw)
        findings.extend((name, kind, must, detail) for kind, must, detail in out)
    by_kind = collections.Counter(); books_with = collections.defaultdict(set); first = {}
    for name, kind, must, detail in findings:
        by_kind[(must, kind)] += 1; books_with[(must, kind)].add(name); first.setdefault((must, kind), (name, detail))
    lines = [f"{len(have):,} files for {len(rows):,} books in the corpus; {totals['pages']:,} pages, {totals['words']:,} words; "
             f"{totals['pages with no words']:,} pages have no words; {totals['contents-only entries']:,} contents-only entries"]
    failed = sorted(k for k in by_kind if k[0])
    lines.append("")
    lines.append("MUST: " + ("all pass" if not failed else f"{len(failed)} checks fail"))
    for k in failed:
        lines.append(f"   FAIL {k[1]}: {by_kind[k]:,} findings in {len(books_with[k]):,} books. First: {first[k][0][:45]} {first[k][1][:110]}")
    lines.append("")
    lines.append("Seen, to look at (not failures):")
    for kind in [k for k, _ in SEEN] + list(SOURCE):
        k = (False, kind)
        lines.append(f"   {kind}: {totals[kind]:,} in {len(books_with[k]):,} books" + (f". First: {first[k][0][:40]} {first[k][1][:90]}" if k in first else ""))
    lines.append("")
    lines.append("Characters by kind:")
    kinds = collections.Counter()
    def kind_of(c):
        o = ord(c)
        if 0x0621 <= o <= 0x064A or 0x0671 <= o <= 0x06D3: return "Arabic letter"
        if 0x064B <= o <= 0x065F or o == 0x0670: return "Arabic vowel mark"
        if 0x0660 <= o <= 0x0669 or c.isdigit(): return "digit"
        if c in " \n": return "space or line break"
        if 0x06D4 <= o <= 0x06FF: return "other Arabic block (Quranic signs, extended)"
        if 0xFB50 <= o <= 0xFDFF or 0xFE70 <= o <= 0xFEFF: return "Arabic presentation form"
        if c.isascii() and c.isalpha(): return "Latin letter"
        if unicodedata.category(c).startswith(("P", "S")): return "punctuation or symbol"
        return "other: " + unicodedata.category(c)
    for c, n in chars.items(): kinds[kind_of(c)] += n
    for k, n in kinds.most_common(): lines.append(f"   {n:>15,}  {k}")
    rare = sorted(((n, c) for c, n in chars.items() if kind_of(c).startswith("other") or (kind_of(c) == "punctuation or symbol" and n < 2000)), reverse=True)
    lines.append("")
    lines.append("Characters of other kinds and the rarer symbols (count, code, name):")
    for n, c in rare[:70]: lines.append(f"   {n:>10,}  U+{ord(c):04X}  {unicodedata.name(c, '?')}")
    lines.append("")
    lines.append("Longest words (first five of each book that has one): " + "  ".join(w for w, _ in long_words.most_common(25)))
    text = "\n".join(lines)
    (DATA / "canonical_check.txt").write_text(text + "\n", encoding="utf-8")
    with open(DATA / "canonical_check.tsv", "w", encoding="utf-8", newline="\n") as f:
        f.write("file\tfinding\tmust\tdetail\n")
        for name, kind, must, detail in findings:
            detail = detail.replace("\n", "⏎").replace("\t", " ")
            f.write(f"{name}\t{kind}\t{'MUST' if must else 'seen'}\t{detail}\n")
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
