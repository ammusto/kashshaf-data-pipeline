"""Writes a build's page, token and part counts into metadata/books.tsv.

    counts-to-books.py <build folder> [--write]

The build counts each book's pages, tokens and parts and stores them in its
metadata.db; the master table keeps what it was given. This copies the three
columns from the build into the master for every book in the corpus, and leaves
every other cell and every other row as it is. Without --write it only reports.
"""
import sys, sqlite3, pathlib, collections
HERE = pathlib.Path(__file__).parent
MASTER = HERE.parent / "metadata" / "books.tsv"
COLUMNS = ("page_count", "token_count", "parts")


def main():
    build = pathlib.Path(sys.argv[1]); write = "--write" in sys.argv[2:]
    db = sqlite3.connect(f"file:{(build / 'metadata.db').as_posix()}?mode=ro", uri=True)
    built = {str(r[0]): [str(v) for v in r[1:]] for r in db.execute(
        f"SELECT id, {', '.join(COLUMNS)} FROM books WHERE in_corpus = 1")}
    lines = MASTER.read_text(encoding="utf-8").split("\n")
    head = lines[0].split("\t")
    at = [head.index(c) for c in COLUMNS]; id_at = head.index("id"); live_at = head.index("in_corpus")
    changed = collections.Counter(); seen = set()
    for n, line in enumerate(lines[1:], 1):
        if not line:
            continue
        cells = line.split("\t")
        if len(cells) != len(head):
            sys.exit(f"line {n + 1} has {len(cells)} cells, the header has {len(head)}")
        if cells[live_at].strip() != "1":
            continue
        if cells[id_at] not in built:
            sys.exit(f"book {cells[id_at]} is in the corpus in books.tsv and not in {build / 'metadata.db'}")
        seen.add(cells[id_at])
        for column, i, value in zip(COLUMNS, at, built[cells[id_at]]):
            if cells[i] != value:
                changed[column] += 1; cells[i] = value
        lines[n] = "\t".join(cells)
    if seen != set(built):
        sys.exit(f"{len(set(built) - seen)} books of the build are not in the corpus in books.tsv")
    print(f"{len(seen):,} books in the corpus;", ", ".join(f"{c}: {changed[c]:,} changed" for c in COLUMNS))
    if write and changed:
        MASTER.write_text("\n".join(lines), encoding="utf-8", newline="\n")
        print(f"written to {MASTER}")
    elif not write:
        print("nothing written (pass --write)")


if __name__ == "__main__":
    main()
