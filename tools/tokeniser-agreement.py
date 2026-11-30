"""Does the app count the words of a page as the tagger does?

    tokeniser-agreement.py <tagged folder> [most books to read]

The app marks a hit by word number: it walks the page's body and counts words by
the rules of `packages/kashshaf-shared/src/utils/arabicTokenizer.ts` in
kashshaf-app (those for corpora from 5.0.0), which are ported here. If its count
differs from the tagger's tokens on a page, every highlight after the difference
is on the wrong word. Reads; writes data/tokeniser-agreement.txt.
`tokeniser-agreement-canonical.py` asks the same of a canonical folder, before tagging.
"""
import sys, json, re, glob, pathlib, collections
HERE = pathlib.Path(__file__).parent
PUNCT = set(list(".,،:;!?؟؛«»\"'()[]{}⦗⦘﴾﴿/\\–—-_…·•●○◦۔؍٫٬٭±×÷=≠<>≤≥∞∑∏√∫∂∇¡¿†‡§¶©®™°′″‴"))


def latin(c):
    o = ord(c)
    return 0x41 <= o <= 0x5A or 0x61 <= o <= 0x7A or 0xC0 <= o <= 0x24F or 0x1E00 <= o <= 0x1EFF


def digit(c):
    o = ord(c)
    return 0x30 <= o <= 0x39 or 0x660 <= o <= 0x669 or 0x6F0 <= o <= 0x6F9


def arabic(c):
    o = ord(c)
    return 0x600 <= o <= 0x6FF or 0x750 <= o <= 0x77F or 0x8A0 <= o <= 0x8FF


def strip_html(body):
    return re.sub(r"<[^>]*>", "", re.sub(r"<br\s*/?>", "\n", body, flags=re.I))


def mark(c):
    o = ord(c)
    return 0x64B <= o <= 0x65F or o == 0x670


def app_words(body):
    """The words the app counts in a corpus from 5.0.0, as the characters it gives each.

    A word is a run of Arabic letters; a vowel mark belongs to the run it stands in and
    neither begins nor ends one; anything else ends it, punctuation, digits and Latin
    letters included; a run with no letter but tatweel is no word.
    """
    words = []; current = []; letters = False
    for c in strip_html(body):
        if mark(c):
            if current:
                current.append(c)
        elif arabic(c) and not (c in PUNCT or digit(c)):
            current.append(c); letters = letters or c != "ـ"
        else:
            if letters:
                words.append("".join(current))
            current = []; letters = False
    if letters:
        words.append("".join(current))
    return words


def main():
    files = sorted(glob.glob(str(pathlib.Path(sys.argv[1]) / "*.jsonl")))[:int(sys.argv[2]) if len(sys.argv) > 2 else 10 ** 9]
    n = collections.Counter(); why = collections.Counter(); ex = []
    bare = lambda s: re.sub(r"[ً-ٰٟ]", "", s)
    for f in files:
        n["books"] += 1; book_bad = False
        for line in open(f, encoding="utf-8"):
            row = json.loads(line); n["pages"] += 1
            ours = [t["surface"] for t in row["tokens"]]; theirs = app_words(row["body"])
            n["tokens"] += len(ours)
            if len(ours) == len(theirs):
                continue
            n["pages where the counts differ"] += 1; book_bad = True
            i = next((k for k, (a, b) in enumerate(zip(ours, theirs)) if bare(a) != bare(b) and bare(b).replace("ـ", "") != bare(a).replace("ـ", "")), min(len(ours), len(theirs)))
            a = ours[i] if i < len(ours) else "(end)"; b = theirs[i] if i < len(theirs) else "(end)"
            kind = ("a run of tatweel the app counts" if b and set(b) <= {"ـ"} else
                    "a word of marks alone the app counts" if b and not re.search(r"[ء-يٱ-ۓ]", b) else "other")
            why[kind] += 1
            if len(ex) < 12 or (kind == "other" and sum(1 for e in ex if e[0] == "other") < 8):
                ex.append((kind, row["id"], row["page_id"], len(ours), len(theirs), " ".join(ours[max(0, i - 2):i + 2]), " ".join(theirs[max(0, i - 2):i + 2]), [hex(ord(c)) for c in b[:6]]))
        n["books with such a page"] += book_bad
    out = open(HERE.parent / "data" / "tokeniser-agreement.txt", "w", encoding="utf-8")
    def P(*a):
        print(*a); print(*a, file=out)
    for k, v in n.items(): P(f"{k:<34}{v:>12,}")
    P("why, at the first difference on the page:", dict(why))
    for e in ex: P("  ", e)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
