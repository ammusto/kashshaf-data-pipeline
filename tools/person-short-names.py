"""Writes `name_ar_short` in metadata/persons.tsv: a person's short name in Arabic.

    person-short-names.py [--write]

A person has a full Arabic name and a short romanized one (`name_lat_short`:
"Ibn al-Iflīlī", "Abū Bakr al-Shāfiʿī"), which was settled by hand. The short
Arabic name is that same name in Arabic letters, spelt as the sources spell it:
each romanized word is matched to a word of the person's full name or of the
names their books carry (`author_name` in books.tsv), by its consonants. A
short name that cannot be matched whole is spelt out from the romanization
by rule, and those are listed for reading. A cell already filled is left as it is, so a
correction made by hand stays. Without --write it only reports.
"""
import re, sys, collections, pathlib, unicodedata
HERE = pathlib.Path(__file__).parent
META = HERE.parent / "metadata"
COLUMN = "name_ar_short"

MARKS = re.compile("[ً-ٰٟـ‌-‏ ]")
LATIN = [("kh", "خ"), ("th", "ث"), ("dh", "ذ"), ("sh", "ش"), ("gh", "غ"), ("ʿ", "ع"), ("ḥ", "ح"), ("ṣ", "ص"),
         ("ḍ", "ض"), ("ṭ", "ط"), ("ẓ", "ظ"), ("b", "ب"), ("t", "ت"), ("j", "ج"), ("d", "د"), ("r", "ر"), ("z", "ز"),
         ("s", "س"), ("f", "ف"), ("q", "ق"), ("k", "ك"), ("l", "ل"), ("m", "م"), ("n", "ن"), ("h", "ه")]
WEAK = "اوىيءأإآؤئةٱ"
TITLES = ("الشيخ", "السيد", "الإمام", "العلامة", "الملا", "ميرزا", "الميرزا", "القاضي", "القاضى", "الحافظ", "المولى", "الشريف")


def clean(word):
    return MARKS.sub("", word).strip("،,.;:()[]«»\"' ")


def squeeze(s):
    """Consonants only, a doubled one once, without a closing ه."""
    out = []
    for c in s:
        if not out or out[-1] != c:
            out.append(c)
    s = "".join(out)
    return s[:-1] if s.endswith("ه") and len(s) > 1 else s


def of_arabic(word):
    return squeeze("".join(c for c in clean(word) if c not in WEAK and "ء" <= c <= "ي"))


def of_latin(word):
    w = unicodedata.normalize("NFC", word).lower().strip("()[],.;")
    w = w.replace("-", "")
    out = []; i = 0
    while i < len(w):
        for a, b in LATIN:
            if w.startswith(a, i):
                out.append(b); i += len(a); break
        else:
            if w[i] not in "aiuāīūwyʾ'ēō":
                return None          # a letter with no Arabic counterpart: a foreign name
            i += 1
    return squeeze("".join(out))


def spell(word):
    """A romanized word in Arabic letters, by rule: for a word no source spells."""
    w = unicodedata.normalize("NFC", word).strip("()[],;")
    low = w.lower()
    if low != "b.":
        low = low.strip(".")
    fixed = {"mullā": "ملا", "mīrzā": "ميرزا", "mūsā": "موسى", "ʿīsā": "عيسى", "yaḥyā": "يحيى", "muṣṭafā": "مصطفى", "b.": "بن", "ibn": "ابن", "abū": "أبو", "abī": "أبي", "bint": "بنت", "allāh": "الله", "al-dīn": "الدين",
             "umm": "أم", "bi-allāh": "بالله"}
    if low in fixed:
        return fixed[low]
    head = ""
    for article in ("al-", "bi-al-", "lil-", "li-", "bi-"):
        if low.startswith(article):
            head = {"al-": "ال", "bi-al-": "بال", "lil-": "لل", "li-": "ل", "bi-": "ب"}[article]; low = low[len(article):]; break
    out = []; i = 0
    while i < len(low):
        c = low[i]
        for a, b in LATIN:
            if low.startswith(a, i):
                if not (out and out[-1] == b and low[i - len(a):i] == a):   # a doubled consonant is written once
                    out.append(b)
                i += len(a); break
        else:
            if c in "aiu":
                if i == 0:
                    out.append("إ" if c == "i" else "أ")
                elif c == "a" and low[i + 1:] == "h":
                    out.append("ة"); i += 1
            elif c == "ā":
                out.append("آ" if i == 0 else "ا")
            elif c == "ī":
                out.append("ي")
            elif c == "ū":
                out.append("و")
            elif c in "wy":
                if not (i and low[i - 1] == c):          # a doubled one is written once
                    out.append("و" if c == "w" else "ي")
            elif c in "ʾ'":
                out.append("ء")
            elif c != "-":
                return None
            i += 1
    return head + "".join(out)


def tokens(short):
    return [t for t in re.sub(r"[()]", " ", short).split() if t]


def variants(key):
    """A romanized word's consonants, and the other ways a source may write them."""
    if not key:
        return []
    found = [key]
    if key.endswith("ت") and len(key) > 1:
        found.append(key[:-1])                 # Hibat, of هبة
    found.append("ل" + key)                    # Mullā, of الملا
    if "ش" in key:
        found.append(squeeze(key.replace("ش", "سه")))   # s and h, not sh
    return found


def from_names(short, sources):
    """The short name's words as the sources spell them, or None."""
    singles = collections.defaultdict(list); pairs = collections.defaultdict(list)
    for names in sources:
        for name in names:
            words = [clean(w) for w in name.split() if clean(w)]
            for w in words:
                singles[of_arabic(w)].append(w)
            for a, b in zip(words, words[1:]):
                pairs[squeeze(of_arabic(a) + of_arabic(b))].append(a + " " + b)
    commonest = lambda found: collections.Counter(found).most_common(1)[0][0]
    toks = tokens(short); out = []; i = 0
    while i < len(toks):
        low = toks[i].lower()
        if low in ("b.", "ibn"):
            out.append("بن" if low == "b." else "ابن"); i += 1; continue
        key = of_latin(toks[i])
        hit = next((singles[k] for k in variants(key) if k in singles), None)
        # two romanized words the source writes as one (Karīm Khān, of كريمخان):
        # when one of the two is not a word of the source by itself
        after = of_latin(toks[i + 1]) if i + 1 < len(toks) and toks[i + 1].lower() not in ("b.", "ibn") else None
        if key and after and not (hit and any(k in singles for k in variants(after))):
            joined = next((singles[k] for k in variants(squeeze(key + after)) if k in singles), None)
            if joined:
                out.append(commonest(joined)); i += 2; continue
        if hit:
            out.append(commonest(hit)); i += 1; continue
        # one romanized word the source writes as two (Shaykhīzādah, of شيخي زاده)
        hit = next((pairs[k] for k in variants(key) if k in pairs), None)
        if hit:
            out.append(commonest(hit)); i += 1; continue
        return None
    return " ".join(out)


def read(name):
    lines = (META / name).read_text(encoding="utf-8").split("\n")
    return lines, lines[0].split("\t")


def main():
    write = "--write" in sys.argv[1:]
    lines, head = read("persons.tsv")
    book_lines, book_head = read("books.tsv")
    b_id, b_name = book_head.index("author_id"), book_head.index("author_name")
    carried = collections.defaultdict(collections.Counter)
    for line in book_lines[1:]:
        if line:
            cells = line.split("\t"); carried[cells[b_id]][cells[b_name].strip()] += 1
    if COLUMN not in head:
        at = head.index("name_ar") + 1
        head.insert(at, COLUMN)
        lines[1:] = [("\t".join(c[:at] + [""] + c[at:]) if line else line) for line in lines[1:] for c in [line.split("\t")]]
        lines[0] = "\t".join(head)
    col = {c: i for i, c in enumerate(head)}
    how = collections.Counter(); spelt = []; none = []
    for n, line in enumerate(lines[1:], 1):
        if not line:
            continue
        cells = line.split("\t")
        if cells[col[COLUMN]].strip():
            how["already filled"] += 1; continue
        short = cells[col["name_lat_short"]].strip(); full = cells[col["name_ar"]].strip()
        ids = [i.strip() for i in re.split(r"[;,|]", cells[col["author_ids"]]) if i.strip()]
        names = [name for i in ids for name in carried[i] if name]
        value = None
        if short:
            # a name its books carry that is the short name word for word, less a title before it
            for name in sorted(names, key=len):
                words = [clean(w) for w in name.split() if clean(w)]
                while words and words[0] in TITLES and not short.lower().startswith(("al-shaykh", "al-sayyid", "al-imām", "al-qāḍī", "mullā", "mīrzā", "al-sharīf", "al-ḥāfiẓ", "al-ʿallāmah")):
                    words = words[1:]
                if [of_arabic(w) for w in words] == [of_latin(t) if t.lower() not in ("b.",) else "بن" for t in tokens(short)]:
                    value = " ".join(words); how["a name its books carry"] += 1; break
            if value is None:
                value = from_names(short, ([full], names))
                if value: how["words of its names"] += 1
            if value is None:
                parts = [spell(t) for t in tokens(short)]
                if all(parts):
                    value = " ".join(parts); how["spelt by rule"] += 1; spelt.append((cells[col["person_id"]], short, value, full))
        if value is None:
            # a foreign or descriptive name: the shortest Arabic name there is
            value = min([clean_name(x) for x in names + [full] if x], key=len, default="")
            how["shortest name it has"] += 1; none.append((cells[col["person_id"]], short, value))
        cells[col[COLUMN]] = value
        lines[n] = "\t".join(cells)
    for k, v in how.most_common():
        print(f"{k:<28}{v:>6,}")
    report = HERE.parent / "data" / "person-short-names.txt"
    with open(report, "w", encoding="utf-8") as out:
        print("spelt by rule (person, romanized, written, full name):", file=out)
        for row in spelt: print("\t".join(row), file=out)
        print("\nthe shortest name it has (person, romanized, written):", file=out)
        for row in none: print("\t".join(row), file=out)
    print("to read:", report)
    if write:
        (META / "persons.tsv").write_text("\n".join(lines), encoding="utf-8", newline="\n")
        print("written to", META / "persons.tsv")
    else:
        print("nothing written (pass --write)")


def clean_name(name):
    return " ".join(MARKS.sub("", name).replace("،", " ").split())


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
