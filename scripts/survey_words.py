#!/usr/bin/env python3
"""
Every distinct word of a tagged corpus, with what is needed to grow the lists.

Reads the processed JSONL and writes `words.tsv`, one row per distinct word,
most frequent first:

    word  count  after_bn  after_kunya  after_isnad  before_bn  noun_prop  verb  entry

`after_bn` counts the occurrences that follow بن ابن بنت, `after_kunya` those
that follow ابو ابي ابا ام, `after_isnad` those that follow عن حدثنا اخبرنا and
the like, and `before_bn` those followed by بن or ابن. `noun_prop` and `verb`
count the occurrences the corpus stored with that part of speech. `entry`
says what the morphology database has for the word on its own, without the
tagger: `lexicon`, `respelt` (found after a modern respelling) or `none`.

The rows with `none` are the words the supplement and the name list are for.
No model is loaded; the second half runs the analyzer alone.

Usage:
    python scripts/survey_words.py
    python scripts/survey_words.py --processed-dir D:/corpus/processed --out-dir data/lists
"""
import argparse
import sys
import time
from multiprocessing import Pool
from pathlib import Path

try:
    import orjson
    loads = orjson.loads
except ImportError:
    import json
    loads = json.loads

from morphology import LexiconAnalyzer, open_database, spelling_variants
from settings import DATA, MORPH_DB

AFTER_BN = frozenset(("بن", "ابن", "بنت"))
AFTER_KUNYA = frozenset(("ابو", "ابي", "ابا", "ام"))
AFTER_ISNAD = frozenset(("عن", "حدثنا", "اخبرنا", "حدثني", "اخبرني", "انبانا", "انبا", "ثنا", "نا", "انا",
                         "وعن", "وحدثنا", "واخبرنا", "سمعت"))
BEFORE_BN = frozenset(("بن", "ابن"))
COLUMNS = ("count", "after_bn", "after_kunya", "after_isnad", "before_bn", "noun_prop", "verb")


def count_file(path: str) -> dict:
    """{word: [the seven counts]} for one book."""
    words = {}
    with open(path, "rb") as fh:
        for line in fh:
            if not line.strip():
                continue
            tokens = loads(line).get("tokens") or []
            surfaces = [t["surface"] for t in tokens]
            last = len(surfaces) - 1
            for i, token in enumerate(tokens):
                row = words.get(surfaces[i])
                if row is None:
                    row = words[surfaces[i]] = [0] * len(COLUMNS)
                row[0] += 1
                if i:
                    before = surfaces[i - 1]
                    if before in AFTER_BN:
                        row[1] += 1
                    elif before in AFTER_KUNYA:
                        row[2] += 1
                    elif before in AFTER_ISNAD:
                        row[3] += 1
                if i < last and surfaces[i + 1] in BEFORE_BN:
                    row[4] += 1
                pos = token.get("pos")
                if pos == "noun_prop":
                    row[5] += 1
                elif pos == "verb":
                    row[6] += 1
    return words


_ANALYZER = None


def _open_analyzer(database: str) -> None:
    global _ANALYZER
    from camel_tools.morphology.analyzer import Analyzer
    _ANALYZER = LexiconAnalyzer(Analyzer(open_database(database), backoff="NONE", cache_size=0))


def entries_of(words: list) -> list:
    """`lexicon`, `respelt` or `none` for each word."""
    out = []
    for word in words:
        try:
            if _ANALYZER._entries(word):
                out.append("lexicon")
            elif any(_ANALYZER._entries(v) for v in spelling_variants(word)):
                out.append("respelt")
            else:
                out.append("none")
        except Exception:      # the analyzer raises on a few malformed strings
            out.append("none")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--processed-dir", type=Path, default=DATA / "processed")
    ap.add_argument("--out-dir", type=Path, default=DATA / "lists")
    ap.add_argument("--database", default=str(MORPH_DB))
    ap.add_argument("--processes", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0, help="read only the first N books (for a trial)")
    args = ap.parse_args()

    files = sorted(str(p) for p in args.processed_dir.glob("*.jsonl"))
    if args.limit:
        files = files[:args.limit]
    if not files:
        print(f"No .jsonl files in {args.processed_dir}")
        return 1
    args.out_dir.mkdir(parents=True, exist_ok=True)

    started = time.time()
    words = {}
    with Pool(args.processes) as pool:
        for done, book in enumerate(pool.imap_unordered(count_file, files), 1):
            for word, row in book.items():
                have = words.get(word)
                if have is None:
                    words[word] = row
                else:
                    for k, n in enumerate(row):
                        have[k] += n
            if done % 250 == 0 or done == len(files):
                print(f"  counted {done:,}/{len(files):,} books, {len(words):,} words, "
                      f"{time.time() - started:.0f}s", flush=True)
    order = sorted(words, key=lambda w: (-words[w][0], w))
    total = sum(words[w][0] for w in order)

    chunks = [order[i:i + 4000] for i in range(0, len(order), 4000)]
    entry = []
    with Pool(args.processes, initializer=_open_analyzer, initargs=(args.database,)) as pool:
        for done, part in enumerate(pool.imap(entries_of, chunks), 1):
            entry.extend(part)
            if done % 50 == 0 or done == len(chunks):
                print(f"  analysed {len(entry):,}/{len(order):,} words, {time.time() - started:.0f}s", flush=True)

    out = args.out_dir / "words.tsv"
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("word\t" + "\t".join(COLUMNS) + "\tentry\n")
        for word, kind in zip(order, entry):
            fh.write(word + "\t" + "\t".join(map(str, words[word])) + "\t" + kind + "\n")

    print(f"\n{len(files):,} books, {total:,} tokens, {len(order):,} distinct words -> {out}")
    for kind in ("lexicon", "respelt", "none"):
        n = sum(1 for k in entry if k == kind)
        mass = sum(words[w][0] for w, k in zip(order, entry) if k == kind)
        print(f"  {kind:<8} {n:>10,} words {100 * n / len(order):6.2f}%   {mass:>14,} tokens {100 * mass / total:6.2f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
