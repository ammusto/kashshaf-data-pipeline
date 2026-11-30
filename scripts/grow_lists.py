#!/usr/bin/env python3
"""
Fill the name list and the supplement from the word survey.

Reads `data/lists/words.tsv` (scripts/survey_words.py) and decides, for every
word the morphology database has no entry for, whether it is

  a name      it stands where names stand: after بن ابن ابو, before بن, or
              after حدثنا عن with some of the former;
  a nisba     it ends in ي, occurs with the article, and is not a defective
              participle (المستوفي);
  a word with a known root, when a word-to-root list is given (--roots-dir):
              the list gives one root, the database has that root for other
              words, and the root's letters are in the word.

Everything else is left alone and stays a guess. Names go to
`morph_names.tsv`; words with a root go to `morph_supplement.tsv` as
`derived` rows with no part of speech, which the tagger then decides.

Each list file has a line beginning `# ---- generated`. Rows above it are
yours and are never changed; they also take precedence. Rows below it are
replaced on every run.

`--roots-dir` is a folder of `*.txt` files with lines `word#root1,root2`.
`--keep-supplement` regenerates the names and leaves the supplement alone; a
word the supplement has is then never taken for a name.

Usage:
    python scripts/grow_lists.py --report
    python scripts/grow_lists.py --roots-dir D:/roots/db_files
"""
import argparse
import collections
import json
import re
import sys
import unicodedata
from pathlib import Path

import morphology as m
from settings import DATA, MORPH_DB

ARABIC = re.compile(r"[ء-غف-ي]+")          # the letters of Arabic: no tatweel, no Persian letters
WEAK = "أويءا"
_HAMZA = str.maketrans({"ء": "أ", "إ": "أ", "ؤ": "أ", "ئ": "أ", "آ": "أ", "ا": "أ", "ى": "ي"})
FUSED = re.compile(r"(?:.{3,}بن|اب[وياى].{4,})")     # محمدبن, ابوالقاسم: two words written as one
PLURALS = (("ا", ("",)), ("ين", ("",)), ("ون", ("",)), ("ات", ("ة", "")))
# Persian words that are also the spelling of an Arabic form; Persian passages are not analysed.
# Forms the root file gives a root the database lacks, where that root is wrong:
# Persian, a spelling of another word, a place, a letter's name.
NOT_FILE_ROOT = frozenset("هاذا خوش نشود خواب تنهان بهشت خوب اللا تائين مسوي بهش نضوح نضوض طائيين تنها موقان مواش "
                          "زوزن نتلوا متها غافت اثباج لاعة اثاية".split())
NOT_ARABIC = frozenset(("دارد", "دارند", "باشد", "كرده", "شده", "بوده", "داشت", "كردن", "دانست", "رفته", "كردند",
                        "داده", "دادند", "دانند", "نمايد", "نمايند", "بودند", "شدند", "داشته", "ساخته", "برده"))


def read_words(path: Path) -> dict:
    """{word: (count, after_bn, after_kunya, after_isnad, before_bn, noun_prop, verb, entry)}."""
    words = {}
    with open(path, encoding="utf-8") as fh:
        next(fh)
        for line in fh:
            cells = line.rstrip("\n").split("\t")
            words[cells[0]] = (*map(int, cells[1:8]), cells[8])
    return words


def override_keys() -> set:
    keys = set()
    for name in ("morph_overrides.json", "morph_overrides_auto.json"):
        path = m.ROOT / name
        if path.exists():
            keys.update(m.surface_key(k) for k in json.loads(path.read_text(encoding="utf-8")) if not k.startswith("_"))
    return keys


def read_roots(folder: Path) -> dict:
    """{form: {roots}} from `word#root1,root2` lines, forms as the tokeniser writes them."""
    index = collections.defaultdict(set)
    for file in sorted(folder.glob("*.txt")):
        for line in file.read_text(encoding="utf-8", errors="replace").splitlines():
            if "#" not in line:
                continue
            word, roots = line.split("#", 1)
            for root in roots.split(","):
                root = root.strip().translate(_HAMZA)
                if 3 <= len(root) <= 5 and ARABIC.fullmatch(root):
                    index[m.surface_key(word)].add(".".join(root))
    return dict(index)


def database_roots(database) -> set:
    """Every root the morphology database gives to some stem."""
    text = Path(database).read_text(encoding="utf-8", errors="replace")
    stems = text[text.index("###STEMS###"):]
    return {unicodedata.normalize("NFC", r) for r in re.findall(r"\broot:(\S+)", stems) if m.is_root(r)}


def letters_in_order(root: str, word: str) -> bool:
    """Are the root's strong radicals in the word, in order?"""
    at, before = 0, None
    for radical in root.split("."):
        if radical in WEAK or radical == before:     # a doubled radical is written once: مستدل
            continue
        at = word.find(radical, at) + 1
        if not at:
            return False
        before = radical
    return True


class Survey:
    def __init__(self, words, roots, known_roots, analyzer, skip=()):
        self.words = words
        self.roots = roots
        self.known = known_roots
        self.analyzer = analyzer
        self.skip = frozenset(skip)
        self.names = {}          # form -> why
        self.derived = {}        # form -> (lemma, root)

    def count(self, word: str) -> int:
        row = self.words.get(word)
        return row[0] if row else 0

    def unknown(self):
        """The words to decide, most frequent first."""
        for word, row in self.words.items():
            if row[7] == "none" and len(word) >= 3 and word not in self.skip and ARABIC.fullmatch(word):
                yield word, row

    # ---- names by position ------------------------------------------
    def find_names(self) -> None:
        found = {}
        for word, (n, after_bn, after_kunya, after_isnad, before_bn, *_rest) in self.unknown():
            if FUSED.fullmatch(word):
                continue
            strong = after_bn + after_kunya + before_bn
            if n >= 5 and strong >= 0.3 * n:
                found[word] = "position"
            elif n >= 1000 and strong + after_isnad >= 0.5 * n and strong >= 0.03 * n:
                found[word] = "isnad"
        for word, why in found.items():
            # وقتيبة is و + قتيبة, and وكيعا is وكيع, when the shorter form is itself a name.
            if not any(stem in found for stem, types, suffix in m.splits(word, (m.ACCUSATIVE_ALEF,))
                       if stem != word and "Al_det" not in types):
                self.names[word] = why

    # ---- nisbas -------------------------------------------------------
    def find_nisbas(self) -> None:
        for word, _row in self.unknown():
            for stem, types, _ in m.splits(word, ()):
                if stem in self.names or "ال" + stem in self.names or stem in self.derived:
                    break
                if len(stem) < 3 or not stem.endswith("ي") or stem.startswith("ال"):
                    continue
                if "Al_det" not in types and self.count("ال" + stem) < max(2, 0.2 * self.count(word)):
                    continue                        # a nisba is met with the article
                if any(r[-1] in "وي" for r in self.roots.get(stem, ())):
                    continue                        # a defective participle: المستوفي
                self.names[stem] = "nisba"
                break

    # ---- words with a known root --------------------------------------
    def find_derived(self) -> None:
        for word, (n, after_bn, after_kunya, _isnad, before_bn, *_rest) in self.unknown():
            if self._resolved(word) or FUSED.fullmatch(word) or after_bn + after_kunya + before_bn >= 0.08 * n:
                continue
            for stem, types, suffix in m.splits(word, m.SUFFIXES):
                if suffix and suffix != m.ACCUSATIVE_ALEF and "Al_det" in types:
                    continue
                if stem in self.names or "ال" + stem in self.names or stem in NOT_ARABIC or stem.startswith("ائ"):
                    continue
                root = self._root(stem)
                if root is None:
                    continue
                if stem != word and not (self.count(stem) or self.count("ال" + stem)):
                    continue                        # بيبرس is not ب + يبرس: يبرس is not a word here
                self.derived[stem] = (self._lemma(stem, root), root)
                break

    def _root(self, form: str):
        if len(form) < 3:
            return None
        known = [r for r in self.roots.get(form, ()) if r in self.known and letters_in_order(r, form)]
        if len(known) != 1 or (len(form) == 3 and known[0] != ".".join(form)):
            return None                             # a three-letter word must be its own root: شقص
        return known[0]

    def _lemma(self, form: str, root: str) -> str:
        """The perfect of an imperfect verb, or the singular of a sound plural or an
        accusative, when the list has it under the same root."""
        rest = form[1:]
        if form[0] == "ي" and len(rest) >= 3 and not rest.endswith(("ون", "ين", "وا", "ان", "ن")) \
                and root in self.roots.get(rest, ()):
            return rest
        for ending, replacements in PLURALS:
            if form.endswith(ending):
                for replacement in replacements:
                    base = form[:len(form) - len(ending)] + replacement
                    if len(base) >= 3 and root in self.roots.get(base, ()):
                        return base
        return form

    def _resolved(self, word: str) -> bool:
        return self._source(word) != "guess"

    def _source(self, word: str) -> str:
        return m.resolve_unknown(word, {"pos": "noun", "features": []}, {}, self._tables)["src"]

    @property
    def _tables(self):
        # Rebuilt cheaply: the two dicts are shared, not copied.
        tables = m.Tables()
        tables.supplement = _SupplementView(self.derived)
        tables.names = self.names
        return tables


class _SupplementView:
    """The derived rows seen as the supplement table `resolve_unknown` reads."""

    def __init__(self, derived):
        self._derived = derived

    def get(self, form):
        row = self._derived.get(form)
        return None if row is None else (row[0], row[1], "", "derived")


def file_only_root(form: str, file_roots, known) -> str | None:
    """The root file's root for `form` when the database has none of its roots.

    Taken only when the file gives the form one root and its radicals are in
    the form in order. Not when the root's ل is the article's (الفئ is not
    ل.ف.أ), nor for a form ending in ئ, which is يء misspelt (المسئ), nor for
    a three-letter form that is not its own root.
    """
    if len(form) < 3 or len(file_roots) != 1 or form in NOT_FILE_ROOT:
        return None
    (root,) = file_roots
    if root in known or not letters_in_order(root, form):
        return None
    if (form.startswith("ال") and root.startswith("ل")) or form.endswith("ئ"):
        return None
    if len(form) == 3 and root != ".".join(form):
        return None
    return root


_WITH_ARTICLE = tuple(prefix for prefix, types in m._PROCLITICS.items() if "Al_det" in types)


def prefixed_names(names, hand, supplement, count) -> dict:
    """The generated names that are another row with something in front: {form: the row it reduces to}.

    `المنكدر` beside `منكدر` goes, and the bare name's lemma is the one stored.
    A form behind a preposition or a conjunction goes when what is left is a
    name or a supplement word that is at least as frequent, and the form is
    not met with the article itself (once may be a slip): `للعيص` and `كمراسيل` go, while
    `بلقيني` stays because `البلقيني` is written, `برسباي` because `رسباي` is
    rarer than it, and `كيخسر` because `يخسر` is a form of another word.
    Rows written by hand are never dropped. `count` gives a word's tokens.
    """
    dropped = {}
    for form in names:
        if form in hand:
            continue
        for stem, types, _suffix in m.splits(form, ()):
            if stem == form:
                continue
            is_name = stem in names or ("Al_det" in types and "ال" + stem in hand)
            if types == ("Al_det",):
                if is_name:
                    dropped[form] = stem
                    break
                continue
            row = supplement.get(stem)
            if not (is_name or (row is not None and m.surface_key(row[0]) == stem)):
                continue
            if sum(count(prefix + form) for prefix in _WITH_ARTICLE) >= 2:
                continue                            # the form takes the article itself: البلقيني
            if count(stem) + count("ال" + stem) >= count(form):
                dropped[form] = stem
                break
    return dropped


MARKER = "# ---- generated by scripts/grow_lists.py: rows below this line are replaced on every run ----"


def kept_lines(path: Path) -> list:
    """The file down to the marker: its header and the rows written by hand."""
    lines = path.read_text(encoding="utf-8").splitlines()
    cut = next((i for i, line in enumerate(lines) if line.startswith("# ---- generated")), len(lines))
    return lines[:cut]


def kept_forms(path: Path) -> set:
    return {m.surface_key(line.split("\t")[0].strip()) for line in kept_lines(path)
            if line.strip() and not line.startswith("#")}


def write_list(path: Path, rows: list) -> None:
    lines = kept_lines(path)            # read before the file is opened for writing
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines + [MARKER] + ["\t".join(r).rstrip("\t") for r in rows]) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--words", type=Path, default=DATA / "lists" / "words.tsv")
    ap.add_argument("--roots-dir", type=Path, help="a folder of word#root files; without it no root is assigned")
    ap.add_argument("--database", default=str(MORPH_DB))
    ap.add_argument("--report", action="store_true", help="count and write examples, change no list")
    ap.add_argument("--keep-supplement", action="store_true",
                    help="leave morph_supplement.tsv as it is and regenerate the names only")
    args = ap.parse_args()

    from camel_tools.morphology.analyzer import Analyzer
    words = read_words(args.words)
    roots = read_roots(args.roots_dir) if args.roots_dir else {}
    analyzer = m.LexiconAnalyzer(Analyzer(m.open_database(args.database), backoff="NONE", cache_size=0))
    skip = override_keys()
    survey = Survey(words, roots, database_roots(args.database), analyzer, skip=skip)
    hand_names, hand_rows = kept_forms(m.NAMES), kept_forms(m.SUPPLEMENT)
    for form in hand_names:
        survey.names[form] = "kept"
    kept_supplement = {f: row for f, row in m.load_supplement().items()
                       if args.keep_supplement or f in hand_rows}
    survey.derived.update({f: (row[0], row[1]) for f, row in kept_supplement.items()})

    survey.find_names()
    survey.find_nisbas()
    if not args.keep_supplement:
        survey.find_derived()

    # What the lists would now do to every word without an entry.
    tokens, forms, examples = collections.Counter(), collections.Counter(), collections.defaultdict(list)
    for word, row in words.items():
        if row[7] != "none":
            continue
        token = m.resolve_unknown(word, {"pos": "noun", "features": []}, {}, survey._tables)
        kind = "override" if word in skip else token["src"]
        if kind == "name":
            readings = [s for s, _, _ in m.splits(word, ("ا",))]
            form = next((f for f in (*readings, *("ال" + s for s in readings)) if f in survey.names), None)
            kind = "name: " + survey.names.get(form, "position")
        tokens[kind] += row[0]
        forms[kind] += 1
        if len(examples[kind]) < 400 or (len(examples[kind]) < 700 and sum(map(ord, word)) % 400 == 0):
            examples[kind].append(f"{word}\t{row[0]}\t{token['lemma']}\t{token['root'] or ''}")
    total = sum(tokens.values())
    print(f"{sum(forms.values()):,} words without an entry, {total:,} tokens")
    for kind, n in tokens.most_common():
        print(f"  {kind:<16} {forms[kind]:>10,} words   {n:>12,} tokens  {100 * n / total:5.1f}%")
    print(f"  name list rows: {len(survey.names):,}   supplement rows: {len(survey.derived):,}")

    out = args.words.parent
    for kind, lines in examples.items():
        (out / f"grow-{kind.replace(': ', '-')}.tsv").write_text(
            "word\tcount\tlemma\troot\n" + "\n".join(lines) + "\n", encoding="utf-8")
    print(f"  the 400 most frequent words of each kind are in {out}")

    if args.report:
        return 0
    dropped = prefixed_names(survey.names, hand_names, {**m.load_supplement(), **{f: (l, r, "", "derived")
                             for f, (l, r) in survey.derived.items()}}, survey.count)
    print(f"  {len(dropped):,} generated names are another row with a clitic or the article in front, and are left out")
    names = sorted(form for form in survey.names if form not in hand_names and form not in dropped)
    write_list(m.NAMES, [(form,) for form in names])
    if args.keep_supplement:
        print(f"wrote {len(names):,} names, kept {len(hand_names):,} written by hand; the supplement is unchanged")
        return 0
    rows = sorted((form, lemma, root, "", "derived") for form, (lemma, root) in survey.derived.items()
                  if form not in hand_rows)
    # Rows with a root only the root file has are added once, measured and read, and are carried over.
    rows += sorted((form, row[0], row[1] or "", "", "unattested") for form, row in m.load_supplement().items()
                   if row[3] == "unattested" and form not in hand_rows and form not in survey.derived)
    write_list(m.SUPPLEMENT, rows)
    print(f"wrote {len(names):,} names and {len(rows):,} supplement rows; "
          f"kept {len(hand_names):,} and {len(hand_rows):,} written by hand")
    return 0


if __name__ == "__main__":
    sys.exit(main())
