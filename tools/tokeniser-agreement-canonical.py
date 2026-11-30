"""Before tagging: will the app count the words of every page as the tagger will?

    tokeniser-agreement-canonical.py <canonical folder> [processes]

For each page, the tagger's own tokeniser against the app's rules for corpora
from 5.0.0 (tags deleted as its `stripHtml` does; punctuation, digits and Latin
letters end a word; a run of tatweel alone is no word). Any page where the two
counts differ would have its highlights on the wrong words. Reads; prints the
pages that differ and exits 1 if there are any.
"""
import sys, json, re, pathlib, multiprocessing
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "scripts"))


def check(path):
    import process_batch as pb
    PUNCT = pb.UNICODE_PUNCT_SYMBOLS

    def latin(c):
        o = ord(c); return 0x41 <= o <= 0x5A or 0x61 <= o <= 0x7A or 0xC0 <= o <= 0x24F or 0x1E00 <= o <= 0x1EFF

    def arabic(c):
        o = ord(c); return 0x600 <= o <= 0x6FF or 0x750 <= o <= 0x77F or 0x8A0 <= o <= 0x8FF

    def mark(c):
        o = ord(c); return 0x64B <= o <= 0x65F or o == 0x670

    def app(body):
        text = re.sub(r"<[^>]*>", "", re.sub(r"<br\s*/?>", "\n", body, flags=re.I))
        n = 0; letters = False
        for c in text:
            if mark(c):
                continue
            if arabic(c) and not (c in PUNCT or c.isdigit() or latin(c)):
                letters = letters or c != "ـ"
            else:
                n += letters; letters = False
        return n + letters

    j = json.load(open(path, encoding="utf-8"))
    pages = words = 0; bad = []
    for part in j.get("parts", []):
        for p in part.get("pages", []):
            body = p.get("body") or ""
            ours = sum(len(pb.tokenize_arabic(para)) for para in pb.preprocess_for_camel(body).split("\n"))
            pages += 1; words += ours
            theirs = app(body)
            if ours != theirs:
                bad.append((pathlib.Path(path).name, p.get("page_id"), ours, theirs))
    return pages, words, bad


def main():
    folder = pathlib.Path(sys.argv[1]); procs = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    with multiprocessing.Pool(procs) as pool:
        done = pool.map(check, [str(p) for p in sorted(folder.glob("*.json"))], chunksize=8)
    bad = [b for _, _, bs in done for b in bs]
    print(f"{len(done):,} books, {sum(d[0] for d in done):,} pages, {sum(d[1] for d in done):,} words; pages where the app and the tagger differ: {len(bad):,}")
    for b in bad[:20]:
        print("  ", b)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
