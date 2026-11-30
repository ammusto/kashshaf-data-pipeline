"""The metadata tables: three tab-separated files in `metadata/`.

    books.tsv         one row a book (the master)
    persons.tsv       one row a person
    book_persons.tsv  who wrote a book, and whose work it is built on

UTF-8, one header row, a tab between cells, nothing quoted or escaped: a cell
is the text between two tabs. So no cell may hold a tab or a line break, and an
empty cell is a missing value. Git can show what changed in them, and nothing
retypes a cell on the way (a workbook turns `000005` into 5 and `1412/1992`
into a date).

    python scripts/metadata_tables.py check
    python scripts/metadata_tables.py from-xlsx <workbook.xlsx>   write the three files from a workbook
    python scripts/metadata_tables.py to-xlsx <workbook.xlsx>     a workbook to edit, with the three as sheets

`from-xlsx` checks before it writes and writes nothing if the check fails.
"""
import csv
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from settings import METADATA_DIR  # noqa: E402

BOOKS, PERSONS, BOOK_PERSONS = "books.tsv", "persons.tsv", "book_persons.tsv"
# The sheet each file is in a workbook. The first sheet is the books whatever it is called.
SHEETS = {BOOKS: "books", PERSONS: "persons", BOOK_PERSONS: "book_persons"}
ROLES = ("author", "original_author")


def read_table(path, dtype=None, keep_default_na=True) -> pd.DataFrame:
    """A metadata table as a DataFrame, from a .tsv or, as before, the first sheet of an .xlsx.

    Only an empty cell is missing: `NA` or `None` in a title is text. With
    `dtype=str, keep_default_na=False` every cell is a string and a missing one is "".
    """
    path = Path(path)
    if path.suffix.lower() != ".tsv":
        return pd.read_excel(path, dtype=dtype, keep_default_na=keep_default_na)
    return pd.read_csv(path, sep="\t", quoting=csv.QUOTE_NONE, encoding="utf-8", dtype=dtype,
                       keep_default_na=False, na_values=[""] if keep_default_na else None,
                       na_filter=keep_default_na, low_memory=False)


def write_table(df: pd.DataFrame, path) -> None:
    """Write a table where `read_table` reads it: a .tsv, or an .xlsx for a path that ends so."""
    path = Path(path)
    if path.suffix.lower() != ".tsv":
        df.to_excel(path, index=False)
        return
    text = df.apply(lambda column: column.map(_cell))
    problems = _bad_cells(text, path.name)
    if problems:
        raise ValueError("; ".join(problems[:5]))
    text.to_csv(path, sep="\t", index=False, quoting=csv.QUOTE_NONE, encoding="utf-8", lineterminator="\n")


def _cell(value) -> str:
    """A cell as the text the file holds: whole numbers without `.0`, true and false as 1 and 0."""
    if value is None or (isinstance(value, float) and value != value):
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float) and value == int(value):
        return str(int(value))
    return str(value)


def _bad_cells(text: pd.DataFrame, name: str) -> list:
    out = []
    for column in text.columns:
        hit = text[column][text[column].astype(str).str.contains("[\t\n\r]", regex=True)]
        if len(hit):
            out.append(f"{name}: {len(hit)} cells of `{column}` hold a tab or a line break (first at row {hit.index[0] + 2})")
    return out


def _whole(text: str) -> bool:
    return text.lstrip("-").isdigit()


def check(books: pd.DataFrame, persons: pd.DataFrame = None, links: pd.DataFrame = None) -> list:
    """What is wrong with the tables, as sentences. All cells are strings ("" when missing)."""
    problems = []
    for name, table in ((BOOKS, books), (PERSONS, persons), (BOOK_PERSONS, links)):
        if table is not None:
            problems += _bad_cells(table, name)

    def unique(table, column, name):
        twice = table[column][table[column].duplicated()]
        if len(twice):
            problems.append(f"{name}: `{column}` {twice.iloc[0]!r} is there more than once ({len(twice)} repeats)")

    def whole(table, column, name, may_be_empty=True):
        bad = table[column][~table[column].map(lambda v: _whole(v) or (may_be_empty and v == ""))]
        if len(bad):
            problems.append(f"{name}: `{column}` is not a whole number in {len(bad)} rows (first: {bad.iloc[0]!r}, row {bad.index[0] + 2})")

    for column in ("id", "corpus", "title", "original_id", "in_corpus"):
        if column not in books.columns:
            problems.append(f"{BOOKS}: no `{column}` column")
    if problems:
        return problems
    whole(books, "id", BOOKS, may_be_empty=False); unique(books, "id", BOOKS)
    for column in ("author_id", "death_ah", "century_ah", "genre_id", "page_count", "token_count"):
        if column in books.columns:
            whole(books, column, BOOKS)
    bad = books["in_corpus"][~books["in_corpus"].isin(["0", "1"])]
    if len(bad):
        problems.append(f"{BOOKS}: `in_corpus` is neither 0 nor 1 in {len(bad)} rows (first: {bad.iloc[0]!r})")
    twice = books[books.duplicated(["corpus", "original_id"], keep=False) & (books["in_corpus"] == "1")]
    if len(twice):
        problems.append(f"{BOOKS}: {len(twice)} books in the corpus share a corpus and original_id (first: id {twice['id'].iloc[0]})")
    if persons is None or links is None:
        return problems
    whole(persons, "person_id", PERSONS, may_be_empty=False); unique(persons, "person_id", PERSONS)
    unique(persons, "canonical_key", PERSONS); whole(persons, "death_ah", PERSONS)
    for column in ("book_id", "person_id", "position"):
        whole(links, column, BOOK_PERSONS, may_be_empty=False)
    stray = links[~links["book_id"].isin(set(books["id"]))]
    if len(stray):
        problems.append(f"{BOOK_PERSONS}: {len(stray)} rows name a book that is not in {BOOKS} (first: {stray['book_id'].iloc[0]})")
    stray = links[~links["person_id"].isin(set(persons["person_id"]))]
    if len(stray):
        problems.append(f"{BOOK_PERSONS}: {len(stray)} rows name a person who is not in {PERSONS} (first: {stray['person_id'].iloc[0]})")
    bad = links[~links["role"].isin(ROLES)]
    if len(bad):
        problems.append(f"{BOOK_PERSONS}: role {bad['role'].iloc[0]!r} is not one of {ROLES}")
    twice = links[links.duplicated(["book_id", "role", "position"])]
    if len(twice):
        problems.append(f"{BOOK_PERSONS}: {len(twice)} rows repeat a book, role and position (first: book {twice['book_id'].iloc[0]})")
    first = set(links[(links["role"] == "author") & (links["position"] == "1")]["book_id"])
    without = books[(books["in_corpus"] == "1") & ~books["id"].isin(first)]
    if len(without):
        problems.append(f"{BOOK_PERSONS}: {len(without)} books in the corpus have no first author (first: id {without['id'].iloc[0]})")
    return problems


def load(folder: Path = METADATA_DIR) -> tuple:
    """(books, persons, book_persons) as strings; the last two are None when their files are absent."""
    folder = Path(folder)
    read = lambda name: read_table(folder / name, dtype=str, keep_default_na=False) if (folder / name).exists() else None
    return read(BOOKS), read(PERSONS), read(BOOK_PERSONS)


def from_xlsx(workbook: Path, folder: Path = METADATA_DIR) -> list:
    """Write the three files from a workbook's sheets. Returns the problems; writes nothing if there are any."""
    import openpyxl
    wb = openpyxl.load_workbook(workbook, read_only=True, data_only=True)

    def sheet(ws):
        rows = ws.iter_rows(values_only=True)
        head = [h for h in next(rows) if h is not None]
        body = [[_cell(v) for v in (tuple(row) + (None,) * len(head))[:len(head)]]
                for row in rows if any(v is not None for v in row)]
        return pd.DataFrame(body, columns=head)

    books = sheet(wb.worksheets[0])
    persons = sheet(wb["persons"]) if "persons" in wb.sheetnames else None
    links = sheet(wb["book_persons"]) if "book_persons" in wb.sheetnames else None
    problems = check(books, persons, links)
    if problems:
        return problems
    for name, table in ((BOOKS, books), (PERSONS, persons), (BOOK_PERSONS, links)):
        if table is not None:
            write_table(table, Path(folder) / name)
    return []


def to_xlsx(workbook: Path, folder: Path = METADATA_DIR) -> None:
    """A workbook to edit: the three files as sheets, every cell as text so nothing is retyped."""
    with pd.ExcelWriter(workbook, engine="openpyxl") as out:
        for name, table in zip((BOOKS, PERSONS, BOOK_PERSONS), load(folder)):
            if table is not None:
                table.to_excel(out, sheet_name=SHEETS[name], index=False)


def main(argv) -> int:
    if len(argv) == 2 and argv[1] == "check":
        problems = check(*load())
    elif len(argv) == 3 and argv[1] == "from-xlsx":
        problems = from_xlsx(Path(argv[2]))
    elif len(argv) == 3 and argv[1] == "to-xlsx":
        to_xlsx(Path(argv[2])); problems = []
    else:
        print(__doc__); return 2
    for line in problems:
        print(line)
    if not problems:
        books, persons, links = load()
        print(f"ok: {len(books):,} books" + (f", {len(persons):,} persons, {len(links):,} book_persons" if persons is not None and links is not None else ""))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
