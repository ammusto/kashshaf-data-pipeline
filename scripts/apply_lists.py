#!/usr/bin/env python3
"""Apply the override files, the supplement and the name list to tagged books.

Stage 4 stores, on every token the morphology database had no entry for,
where its analysis came from (`src`) and what BERT predicted (`pred`). That
is enough to decide such a token again without the model. Run this after
editing any of

    morph_overrides.json, morph_overrides_auto.json
    morph_supplement.tsv
    morph_names.tsv

or the respelling and clitic rules of `morphology.backoff`, and every token that did not come from the database is resolved afresh:
a guess the lists now cover gets its lemma and root, and a token whose row
was corrected or removed follows the correction. Tokens from the database
are never touched, and neither are word boundaries, so page and token counts
stay as they are. Rebuild the databases and indices afterwards.

    python scripts/apply_lists.py --report                      # count, write nothing
    python scripts/apply_lists.py --output-dir data/processed-next
    python scripts/apply_lists.py --output-dir data/processed-next --book 159 888
    python scripts/apply_lists.py --in-place
"""
import argparse
import json
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

import process_batch as pb
from morphology import Tables, open_lexicon, resolve_unknown
from settings import DATA, ROOT

FIELDS = ("lemma", "root", "pos", "features", "clitics", "src")
_state = {}


def _init(overrides_path: str) -> None:
    _state["overrides"] = pb.load_overrides(Path(overrides_path))
    _state["tables"] = Tables.load()
    _state["tables"].lexicon = open_lexicon(_state["tables"].readings)


def resolve_page(page: dict, overrides: dict, tables: Tables, before: Counter, after: Counter) -> bool:
    """Resolve the page's non-database tokens again. True when anything changed."""
    changed = False
    for token in page["tokens"]:
        src = token.get("src")
        if src is None:
            continue
        before[src] += 1
        pred = token.get("pred")
        if pred is None and src == "guess":
            pred = {"pos": token["pos"], "features": token["features"]}   # a guess stores the prediction itself
        if pred is None:
            after[src] += 1
            continue
        new = resolve_unknown(token["surface"], pred, overrides, tables)
        after[new["src"]] += 1
        if any(token.get(f) != new[f] for f in FIELDS) or "pred" not in token:
            token.update({f: new[f] for f in FIELDS}, pred=pred)
            changed = True
    if changed:
        page["lemma_text"] = " ".join(t["lemma"] for t in page["tokens"])
        page["root_text"] = " ".join(t["root"] for t in page["tokens"] if t["root"] is not None)
    return changed


def resolve_book(job: tuple) -> tuple:
    """(book file, lines changed, counts before, counts after); writes `out` unless it is None."""
    source, out = job
    before, after, lines, changed_lines = Counter(), Counter(), [], 0
    with open(source, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            page = json.loads(line)
            if resolve_page(page, _state["overrides"], _state["tables"], before, after):
                changed_lines += 1
                line = pb.dump_jsonl_line(page) + "\n"
            if out is not None:
                lines.append(line if line.endswith("\n") else line + "\n")
    if out is not None and (changed_lines or Path(out) != Path(source)):
        tmp = Path(out).with_suffix(".jsonl.tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.writelines(lines)
        tmp.replace(out)
    return Path(source).name, changed_lines, before, after


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input-dir", type=Path, default=DATA / "processed")
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument("--output-dir", type=Path, help="write every book here; must not be the input folder")
    where.add_argument("--in-place", action="store_true", help="rewrite the books that change, in the input folder")
    where.add_argument("--report", action="store_true", help="count what would change and write nothing")
    ap.add_argument("--book", nargs="+", help="only these book ids")
    ap.add_argument("--overrides", type=Path, default=ROOT / "morph_overrides.json")
    ap.add_argument("--processes", type=int, default=4)
    args = ap.parse_args()

    books = sorted(args.input_dir.glob("*.jsonl"))
    if args.book:
        wanted = set(args.book)
        books = [b for b in books if b.stem in wanted]
    if not books:
        sys.exit(f"no books in {args.input_dir}")
    if args.output_dir:
        if args.output_dir.resolve() == args.input_dir.resolve():
            sys.exit("--output-dir is the input folder; use --in-place if that is what you mean")
        args.output_dir.mkdir(parents=True, exist_ok=True)

    def target(book: Path):
        return None if args.report else (book if args.in_place else args.output_dir / book.name)

    _init(str(args.overrides))
    tables = _state["tables"]
    print(f"overrides {len(_state['overrides']):,}  supplement forms {len(tables.supplement):,}  "
          f"names {len(tables.names):,}  books {len(books):,}")

    jobs = [(str(b), None if target(b) is None else str(target(b))) for b in books]
    before, after, books_changed, lines_changed = Counter(), Counter(), 0, 0
    if args.processes > 1 and len(jobs) > 1:
        with Pool(args.processes, initializer=_init, initargs=(str(args.overrides),)) as pool:
            results = pool.imap_unordered(resolve_book, jobs, chunksize=4)
            done = list(results)
    else:
        done = [resolve_book(j) for j in jobs]
    for _, changed, b, a in done:
        before += b
        after += a
        books_changed += bool(changed)
        lines_changed += changed

    print(f"\n{'source':<12}{'before':>14}{'after':>14}")
    for src in ("override", "derived", "unattested", "supplement", "name", "respelt", "clitic", "guess", "rule"):
        print(f"{src:<12}{before[src]:>14,}{after[src]:>14,}")
    verb = "would change" if args.report else "changed"
    print(f"\n{lines_changed:,} pages in {books_changed:,} books {verb}")
    if not args.report and lines_changed:
        print("Rebuild corpus.db and the indices from this folder.")


if __name__ == "__main__":
    main()
