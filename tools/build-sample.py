"""Builds a small corpus from tagged books, for tests that need a real one.

    build-sample.py <folder> [version]

Takes about ninety books of data/processed/: every book from before the Hijra,
the books with no death year, the one-page books, some with page numbers that
are not a printed edition's, some of several parts, a few long ones, and others spread over the
centuries and the four sources. Writes <folder>/metadata/ (the three tables,
cut to these books), <folder>/data/processed/ and, with the build chain,
<folder>/data/build/<version>/ with triples.bin beside the databases. The app's
engine tests read that last folder (KASHSHAF_SAMPLE_DIR).
"""
import os, sys, shutil, sqlite3, subprocess, pathlib
HERE = pathlib.Path(__file__).parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "scripts"))
from settings import DATA, METADATA_DIR, MORPH_DB  # noqa: E402


def choose(rows, head):
    col = {c: i for i, c in enumerate(head)}
    live = [r for r in rows if r[col["in_corpus"]].strip() == "1"]
    num = lambda r, c: int(float(r[col[c]] or 0))
    year = lambda r: num(r, "death_ah")
    picked = {}
    def take(found, most):
        for r in sorted(found, key=lambda r: (num(r, "token_count"), int(r[col["id"]])))[:most]:
            picked[r[col["id"]]] = r
    take([r for r in live if year(r) < 0], 99)
    take([r for r in live if not r[col["death_ah"]].strip() or year(r) == 0], 99)
    take([r for r in live if num(r, "page_count") == 1], 3)
    middling = [r for r in live if 150 <= num(r, "page_count") <= 500]
    take([r for r in middling if r[col["paginated"]].strip() == "0"], 4)
    take([r for r in middling if num(r, "parts") > 1], 4)
    for source in sorted({r[col["corpus"]] for r in live}):
        for century in range(1, 15, 2):
            take([r for r in middling if r[col["corpus"]] == source and (year(r) - 1) // 100 + 1 == century], 2)
    # A few long books, so that common phrases fill several pages of results.
    for source in sorted({r[col["corpus"]] for r in live}):
        take([r for r in live if r[col["corpus"]] == source and 1200 <= num(r, "page_count") <= 2500 and 300 <= year(r) <= 900], 2)
    return picked


def main():
    out = pathlib.Path(sys.argv[1]).resolve(); version = sys.argv[2] if len(sys.argv) > 2 else "5.0.0"
    if out.exists() and any(out.iterdir()):
        sys.exit(f"{out} is not empty")
    (out / "metadata").mkdir(parents=True); (out / "data" / "processed").mkdir(parents=True)
    lines = (METADATA_DIR / "books.tsv").read_text(encoding="utf-8").split("\n")
    head = lines[0].split("\t")
    picked = choose([l.split("\t") for l in lines[1:] if l], head)
    (out / "metadata" / "books.tsv").write_text(
        "\n".join([lines[0]] + ["\t".join(r) for r in picked.values()]) + "\n", encoding="utf-8", newline="\n")
    links = (METADATA_DIR / "book_persons.tsv").read_text(encoding="utf-8").split("\n")
    at = links[0].split("\t").index("book_id")
    (out / "metadata" / "book_persons.tsv").write_text(
        "\n".join([links[0]] + [l for l in links[1:] if l and l.split("\t")[at] in picked]) + "\n", encoding="utf-8", newline="\n")
    shutil.copy(METADATA_DIR / "persons.tsv", out / "metadata" / "persons.tsv")
    for book in picked:
        shutil.copy(DATA / "processed" / f"{book}.jsonl", out / "data" / "processed" / f"{book}.jsonl")
    config = out / "config.toml"
    database = MORPH_DB if isinstance(MORPH_DB, str) else MORPH_DB.as_posix()
    config.write_text(f'[paths]\ndata = "{(out / "data").as_posix()}"\nmetadata = "{(out / "metadata").as_posix()}"\n'
                      f'[morphology]\ndatabase = "{database}"\n', encoding="utf-8")
    env = os.environ | {"KASHSHAF_CONFIG": str(config), "PYTHONIOENCODING": "utf-8"}
    build = out / "data" / "build" / version
    steps = [[sys.executable, ROOT / "scripts" / "build_corpus.py", version, "--from", "sqlite"]]
    # triples.bin is written by a publishing script kept beside the pipeline.
    sidecar = ROOT / "scripts" / "build_triples_sidecar.py"
    if sidecar.exists():
        steps.append([sys.executable, sidecar, "--data-dir", build])
    else:
        print("note: scripts/build_triples_sidecar.py is not here, so the sample has no triples.bin")
    for cmd in steps:
        if subprocess.run([str(c) for c in cmd], cwd=ROOT, env=env).returncode != 0:
            sys.exit("failed: " + " ".join(str(c) for c in cmd))
    db = sqlite3.connect(build / "corpus.db")
    print("sample:", dict(zip(("books", "pages", "tokens"), db.execute("SELECT book_count, page_count, token_count FROM db_info").fetchone())))
    print("in", build)


if __name__ == "__main__":
    main()
