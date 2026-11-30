"""Write a copy of the morphology database with its roots corrected.

    python scripts/correct_database.py <the database as published> <the corrected copy>
    python scripts/correct_database.py <the database as published> --supplement

The corrections are `morph_root_lexica.tsv` (what the classical lexica correct)
and `morph_root_patches.json` (by hand): for a lemma and part of speech, the root
the database has and the root to give. Each stem line of that lemma, part of
speech and root gets the new root; nothing else in the file changes. A
correction to no root writes the database's own mark for none, NTWS. Point
`[morphology] database` in config.toml at the copy. The tagger still loads the
two files; against the copy they find nothing left to correct.

`--supplement` brings `morph_supplement.tsv` into line, since its roots were
taken from the database as published. A row follows its lemma when the database
has that lemma under one corrected root (عنوانات with عنوان), and follows its
root when the corrections move every lemma the database has under it to a root
that differs in one weak letter (ج.ه.ي to ج.ه.و).
"""
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import morphology as m  # noqa: E402

FIELD = re.compile(r"(?<![^\s])(lex|pos|root):(\S+)")


def stems(path: Path):
    """(line number, line, lex, pos, root) for each line of the database that has all three."""
    with open(path, encoding="utf-8") as f:
        for number, line in enumerate(f):
            found = dict(FIELD.findall(line))
            if len(found) == 3:
                yield number, line, found["lex"], found["pos"], found["root"]


def corrected_root(lex: str, pos: str, root: str, patches: dict):
    """The root to write, or None when the line stands."""
    patch = patches.get((unicodedata.normalize("NFC", lex), pos))
    if patch is None or root not in patch:
        return None
    return patch[root] or "NTWS"


def write_copy(source: Path, target: Path, patches: dict) -> Counter:
    changed = {}
    for number, line, lex, pos, root in stems(source):
        new = corrected_root(lex, pos, root, patches)
        if new is not None and new != root:
            changed[number] = (f"root:{root}", f"root:{new}")
    count = Counter()
    with open(source, encoding="utf-8", newline="") as f, open(target, "w", encoding="utf-8", newline="") as out:
        for number, line in enumerate(f):
            if number in changed:
                old, new = changed[number]
                if len(re.findall(rf"(?<![^\s]){re.escape(old)}(?![^\s])", line)) != 1:
                    raise SystemExit(f"line {number + 1}: `{old}` is not there exactly once")
                line = re.sub(rf"(?<![^\s]){re.escape(old)}(?![^\s])", new, line)
                count[(old[5:], new[5:])] += 1
            out.write(line)
    return count


def supplement(source: Path, patches: dict, path: Path = m.SUPPLEMENT) -> Counter:
    bare = lambda s: "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c))
    by_lemma = defaultdict(set)      # (lemma as stored, root the database has) -> roots it should have
    moved, stays = defaultdict(set), set()
    for _, _, lex, pos, root in stems(source):
        new = corrected_root(lex, pos, root, patches)
        lemma = bare(m.lemma_of(lex))
        if new is None or new == root:
            stays.add(root)
            by_lemma[(lemma, root)].add(root)
        else:
            moved[root].add(new)
            by_lemma[(lemma, root)].add(new)
    def weak_twin(old: str, new: str) -> bool:
        a, b = old.split("."), new.split(".")
        return len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1 and all(x in "ويأ" and y in "ويأ" for x, y in zip(a, b) if x != y)

    # Only where the two roots differ in one weak letter: a word under م.ك.ل is not moved
    # to ك.ي.ل because the database's one lemma there was.
    whole = {root: next(iter(to)) for root, to in moved.items()
             if root not in stays and len(to) == 1 and weak_twin(root, next(iter(to)))}
    count = Counter(); out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cols = line.split("\t")
        if not line.startswith("#") and len(cols) >= 3 and m.is_root(cols[2]):
            to = by_lemma.get((bare(cols[1]), cols[2]))
            new = next(iter(to)) if to and len(to) == 1 else whole.get(cols[2])
            if new and new != cols[2] and new != "NTWS":
                count[("with its lemma" if to and len(to) == 1 else "with its root", cols[2], new)] += 1
                cols[2] = new; line = "\t".join(cols)
        out.append(line)
    path.write_text("\n".join(out) + "\n", encoding="utf-8", newline="\n")
    return count


def main(argv) -> int:
    if len(argv) != 3:
        print(__doc__); return 2
    source = Path(argv[1]); patches = m.load_root_patches()
    if argv[2] == "--supplement":
        count = supplement(source, patches)
        print(f"{sum(count.values()):,} supplement rows changed")
        for (why, old, new), n in count.most_common(25): print(f"   {n:>5}  {old} > {new}  ({why})")
        return 0
    target = Path(argv[2])
    if target.resolve() == source.resolve():
        raise SystemExit("the copy must not be the database itself")
    count = write_copy(source, target, patches)
    left = sum(1 for _, _, lex, pos, root in stems(target) if corrected_root(lex, pos, root, patches) not in (None, root))
    print(f"{sum(count.values()):,} stem lines corrected, {len(count)} kinds of change; {left} left to correct in the copy")
    for (old, new), n in count.most_common(12): print(f"   {n:>5}  {old} > {new}")
    return 1 if left else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
