"""Pages too long to be pages.

A page is the text between two page breaks of the source. Where the source left
breaks out, one "page" can hold a volume: 344,713 words in one case. The
conversion calls `guard` on every book after cleaning and before the canonical
file is written, so every later stage sees the same pages.

What it does:
  * a page of more than LIMIT words is cut into pieces of about PIECE words, at
    line breaks where it can and between words where a line is itself too long.
    A heading is never cut. Each piece keeps the printed number of the page it
    came from, and the pages after it in the same part are renumbered;
  * `paginated` becomes false for any book it cuts: the page numbers of such a
    book cannot be trusted to match a printed edition. The report says what
    the long pages were (the whole book; a block of notes gathered at the end
    of an OpenITI file, which opens with `####`; or a share of the text).

    python scripts/page_guard.py apply-metadata     set paginated and pagination_basis in
                                                    books.tsv from the last conversion's report

The report, data/page_guard_report.tsv, has one line for each book it changed.
"""
import re
import sys
from pathlib import Path

LIMIT = 3000        # words; 99.9% of the corpus's pages are under 1,200
PIECE = 300         # the size the pipeline already cuts unpaginated texts to
NOTES_KEY = "_notes"
SPARSE_KEY = "_sparse_markers"

_WORD = re.compile(r"[ء-يٱ-ۓ]+")
_MARKS = re.compile(r"[ً-ٰٟـ]")
_TITLE = re.compile(r"<title\b[^>]*>.*?</title>", re.S)
REPORT_COLUMNS = ("id", "corpus", "file", "pages before", "pages now", "long pages", "words in them", "share of the book",
                  "words in a notes block", "paginated before", "paginated now", "why")


def count_words(body: str) -> int:
    return len(_WORD.findall(_MARKS.sub("", body or "")))


def _units(body: str) -> list:
    """The body as pieces that may be parted: lines, and a line of more than PIECE words
    as runs of words. A heading stays whole. Each unit is (text, joiner before it)."""
    units = []
    for n, line in enumerate(body.split("\n")):
        joiner = "\n" if n else ""
        if count_words(line) <= PIECE or _TITLE.fullmatch(line.strip() or "x"):
            units.append((line, joiner)); continue
        # Keep headings inside the line whole: split around them, then by words.
        at = 0; first = True
        for chunk in re.split(f"({_TITLE.pattern})", line, flags=re.S):
            if not chunk: continue
            if _TITLE.fullmatch(chunk):
                units.append((chunk, joiner if first else " ")); first = False; continue
            words = chunk.split(" "); run = []; have = 0
            for w in words:
                run.append(w); have += 1 if _WORD.search(w) else 0
                if have >= PIECE:
                    units.append((" ".join(run), joiner if first else " ")); first = False; run = []; have = 0
            if run:
                units.append((" ".join(run), joiner if first else " ")); first = False
    return units


def split_body(body: str) -> list:
    """The body as bodies of about PIECE words. Joined with the breaks they were cut at, they are the body."""
    pieces = []; current = ""; have = 0
    for text, joiner in _units(body):
        n = count_words(text)
        if current and have + n > PIECE and have >= PIECE // 6:
            pieces.append(current); current = text; have = n
        else:
            current = current + joiner + text if current else text; have += n
    if current.strip():
        pieces.append(current)
    return [p.strip() for p in pieces if p.strip()]


def _number(page_id):
    try:
        return int(str(page_id))
    except ValueError:
        return None


def guard(data: dict) -> dict:
    """Cut the long pages of one book in place. Returns the report line, or None when nothing changed."""
    parts = data.get("parts", [])
    pages = [p for part in parts for p in part.get("pages", [])]
    sparse = data.pop(SPARSE_KEY, None)
    if sparse is not None:
        words = sum(count_words(p.get("body") or "") for p in pages)
        return dict(zip(REPORT_COLUMNS, (data.get("id"), data.get("corpus"), f"{data.get('corpus')}.{data.get('original_id')}.json",
                                         sparse, len(pages), sparse, words, "1.000", 0, 1, 0,
                                         f"{sparse} page markers for {words:,} words: not pagination")))
    lengths = {id(p): count_words(p.get("body") or "") for p in pages}
    total = sum(lengths.values()) or 1
    long_pages = [p for p in pages if lengths[id(p)] > LIMIT]
    notes = [p for p in long_pages if p.get(NOTES_KEY)]
    for p in pages:
        p.pop(NOTES_KEY, None)
    if not long_pages:
        return None
    in_long = sum(lengths[id(p)] for p in long_pages)
    in_notes = sum(lengths[id(p)] for p in notes)
    # The rule: a book any of whose pages had to be cut is not paginated.
    before = bool(data.get("paginated")); now = False
    if len(pages) == 1:
        why = "the book was one page"
    elif notes and in_notes == in_long:
        why = "a block of notes at the end of the file"
    else:
        why = f"long pages held {in_long / total:.0%} of the book"
    for part in parts:
        old = part.get("pages", [])
        if not any(lengths[id(p)] > LIMIT for p in old):
            continue
        numbered = all(_number(p.get("page_id")) is not None for p in old)
        new = []; last = None
        for p in old:
            bodies = split_body(p.get("body") or "") if lengths[id(p)] > LIMIT else [p.get("body")]
            for n, body in enumerate(bodies):
                q = dict(p); q["body"] = body
                if n:
                    for key in ("toc_only", "footnote"):
                        q.pop(key, None)
                if numbered:
                    own = _number(p.get("page_id"))
                    last = own if last is None or own > last else last + 1
                    q["page_id"] = str(last)
                new.append(q)
        if not numbered:
            for n, q in enumerate(new, 1):
                q["page_id"] = str(n)
        part["pages"] = new
    data["paginated"] = now
    after = sum(len(part.get("pages", [])) for part in parts)
    return dict(zip(REPORT_COLUMNS, (data.get("id"), data.get("corpus"), f"{data.get('corpus')}.{data.get('original_id')}.json",
                                     len(pages), after, len(long_pages), in_long, f"{in_long / total:.3f}", in_notes,
                                     int(before), int(now), why)))


def write_report(rows: list, path: Path) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\t".join(REPORT_COLUMNS) + "\n")
        for row in sorted(rows, key=lambda r: -int(r["words in them"])):
            f.write("\t".join(str(row[c]) for c in REPORT_COLUMNS) + "\n")


def apply_metadata(report: Path) -> int:
    """Set paginated 0 and pagination_basis machine_cut in books.tsv for the books the report says lost their pagination."""
    sys.path.insert(0, str(Path(__file__).parent))
    from metadata_tables import read_table, write_table
    from settings import METADATA
    lines = report.read_text(encoding="utf-8").splitlines()
    head = lines[0].split("\t")
    lost = {r["id"] for r in (dict(zip(head, l.split("\t"))) for l in lines[1:]) if r["paginated now"] == "0"}
    books = read_table(METADATA, dtype=str, keep_default_na=False)
    hit = books["id"].isin(lost) & (books["paginated"] != "0")
    books.loc[books["id"].isin(lost), "pagination_basis"] = "machine_cut"
    books.loc[books["id"].isin(lost), "paginated"] = "0"
    write_table(books, METADATA)
    print(f"{len(lost)} books in the report are not paginated; {int(hit.sum())} of them were marked paginated in {METADATA.name} and are now 0")
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "apply-metadata":
        from settings import DATA
        sys.exit(apply_metadata(DATA / "page_guard_report.tsv"))
    print(__doc__); sys.exit(2)
