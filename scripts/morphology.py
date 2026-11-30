#!/usr/bin/env python3
"""What the pipeline keeps from a morphological analysis, and where it gets one.

BERT predicts a tag for each word and the morphology database supplies the
candidate analyses that tag is matched against. Lemma and root always come
from the database. The rules here are:

  * A word the database has an entry for always gets one of its entries.
  * A word it has no entry for is first retried under a modern spelling
    (`spelling_variants`), then looked up in the override files, the
    supplement and the name list, and only then stored as a guess: the
    surface as lemma, no root, BERT's own tags.
  * A token records where its analysis came from, and a token that did not
    come from the database keeps BERT's prediction, so the lists can be
    applied again later without the model (`apply_lists.py`).
  * Roots are radicals only. Function words, proper nouns the database
    leaves rootless, and guesses have no root.

Nothing in this file touches the GPU until `load_disambiguator` is called.
"""
import json
import re
import unicodedata
from pathlib import Path
from typing import Optional

from settings import ROOT, MORPH_DB

ROOT_PATCHES = ROOT / "morph_root_patches.json"
ROOT_LEXICA = ROOT / "morph_root_lexica.tsv"
LEMMA_FREQ = ROOT / "morph_lemma_freq.tsv"
# What orders analyses that score alike: "database" (its own figures, from modern text)
# or "kashshaf" (LEMMA_FREQ). The share stored with a tied root is Kashshaf's either way.
TIE_BREAK = "database"
SUPPLEMENT = ROOT / "morph_supplement.tsv"
NAMES = ROOT / "morph_names.tsv"
READINGS = ROOT / "morph_readings.json"

CAMEL_MORPH_URL = ("https://github.com/CAMeL-Lab/camel_morph/raw/main/official_releases/"
                   "lrec-coling2024_release/databases/camel-morph-msa/camel_morph_msa_v1.0.db")

# ---------------------------------------------------------------------
# Lemma
# ---------------------------------------------------------------------
_TASHKIL = str.maketrans("", "", "".join(chr(c) for c in range(0x064B, 0x0660)) + "ٰ")


def lemma_of(lex: str) -> str:
    """A database lemma as stored: diacritics removed, alef wasla written as alef.

    Camel Morph writes every hamzat wasl as U+0671 (ٱِسْم, ٱِسْتِئْجَار). Deleting it,
    as earlier versions did, stored اسم as سم, the same string as سمّ.
    """
    return lex.replace("ٱ", "ا").translate(_TASHKIL)


# ---------------------------------------------------------------------
# Roots
# ---------------------------------------------------------------------
# Parts of speech that are not derived from a root.
ROOTLESS_POS = frozenset({
    "prep", "conj", "conj_sub", "interj", "abbrev", "punc", "digit", "latin", "foreign",
    "pron", "pron_dem", "pron_rel", "pron_interrog", "pron_exclam",
    "part", "part_neg", "part_voc", "part_fut", "part_det", "part_focus", "part_interrog",
    "part_restrict", "part_verb", "part_connect", "verb_pseudo",
    "adv_interrog", "adv_rel",
})
_RADICALS = re.compile(r"[ء-ي](?:\.[ء-ي])+")


def is_root(value) -> bool:
    """Arabic radicals joined by dots. `NTWS`, `O`, `ق.#.ل` and `خفّ` are not roots."""
    return isinstance(value, str) and _RADICALS.fullmatch(value) is not None


def load_root_patches(path: Path = ROOT_PATCHES, lexica: Path = ROOT_LEXICA) -> dict:
    """{(lex as the database writes it, pos): {root it has: root to store or None}}.

    Two files. `morph_root_lexica.tsv` is the roots the classical lexica correct
    (lex, pos, was, root, then the evidence). `morph_root_patches.json` is the hand
    patches, and wins where both name the same lemma, part of speech and root.
    """
    patches = {}

    def add(name, lex, pos, was, root):
        if root is not None and not is_root(root):
            raise ValueError(f"{name}: {lex!r} patches to {root!r}, which is not a root")
        patches.setdefault((_nfc(lex), pos), {})[was] = root

    if lexica.exists():
        for line in lexica.read_text(encoding="utf-8").splitlines()[1:]:
            cols = line.split("	")
            if len(cols) >= 4:
                add(lexica.name, cols[0], cols[1], cols[2], cols[3])
    if path.exists():
        for row in json.loads(path.read_text(encoding="utf-8"))["patches"]:
            add(path.name, row["lex"], row["pos"], row["was"], row["root"])
    return patches


def load_lemma_freq(path: Path = LEMMA_FREQ) -> dict:
    """{(lex, pos): log10 of the lemma's share of Kashshaf's tokens}, or {} without the file.

    The tagger breaks a tie between analyses with these in place of the
    database's own figures. tools/kashshaf-lemma-freq.py writes the file.
    """
    if not path.exists():
        return {}
    import math
    counts = {}
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        cols = line.split("	")
        if len(cols) >= 3 and float(cols[2]) > 0:
            counts[(cols[0], cols[1])] = float(cols[2])
    total = sum(counts.values())
    return {key: math.log10(n / total) for key, n in counts.items()}


_FREQ = None


def tied_readings(scored: list, token: dict, patches: dict) -> list:
    """The other readings that scored as high as the one the token was taken from,
    as [lemma, root, share] lists: what the token stores as `alt`.

    `scored` is the tagger's list for the word, best first. A reading is a lemma
    and its root; one with the token's own lemma and root is not another reading.
    A token that did not come from the first analysis (an override, a list, a
    guess, a reading chosen by the next word) has none. The share is how often
    Kashshaf has the tied lemma for each time it has the chosen one (1.0 as
    often, 0.01 a hundredth), the largest where several analyses give the same
    reading; None without a figure for the chosen lemma. Nothing is left out
    here: search decides how small a share is worth showing.
    """
    global _FREQ
    if _FREQ is None:
        _FREQ = load_lemma_freq()
    key = lambda a: (_nfc(a.get("lex", "")), a.get("pos"))
    if not scored or "src" in token or is_guess(scored[0].analysis):
        return []
    first = scored[0]
    if lemma_of(first.analysis.get("lex", "")) != token.get("lemma"):
        return []
    own = _FREQ.get(key(first.analysis))
    readings = {}
    for other in scored[1:]:
        if abs(other.score - first.score) > 1e-9:
            break
        reading = (lemma_of(other.analysis.get("lex", "")), root_of(other.analysis, patches))
        if reading == (token.get("lemma"), token.get("root")):
            continue
        theirs = _FREQ.get(key(other.analysis))
        share = None if own is None else 0.0 if theirs is None else float(f"{10 ** (theirs - own):.3g}")
        if reading not in readings or (share or 0.0) > (readings[reading] or 0.0):
            readings[reading] = share
    return [[lemma, root, share] for (lemma, root), share in readings.items()]


def root_of(analysis: dict, patches: dict) -> Optional[str]:
    """The root to store for an analysis, or None."""
    pos = analysis.get("pos")
    if pos in ROOTLESS_POS:
        return None
    root = analysis.get("root")
    patch = patches.get((_nfc(analysis.get("lex") or ""), pos))   # the database does not write its marks in one order
    if patch is not None and root in patch:
        return patch[root]
    return root if is_root(root) else None


# ---------------------------------------------------------------------
# Features and clitics
# ---------------------------------------------------------------------
_STATE = {"d": "DEF", "i": "INDEF", "c": "CNST"}
_NUMBER = {"s": "SG", "d": "DU", "p": "PL"}
_GENDER = {"m": "MASC", "f": "FEM"}
_CASE = {"n": "NOM", "g": "GEN", "a": "ACC"}


def extract_features(analysis: dict) -> list:
    """State, number, gender and case, as the database gives them.

    A database analysis carries the word's own number and gender (`num`,
    `gen`: رجال is plural). BERT's prediction, used for a guess, has only the
    form's (`form_num`, `form_gen`).
    """
    num = analysis.get("num") or analysis.get("form_num")
    gen = analysis.get("gen") or analysis.get("form_gen")
    codes = (_STATE.get(analysis.get("stt")), _NUMBER.get(num), _GENDER.get(gen), _CASE.get(analysis.get("cas")))
    return [c for c in codes if c]


# Proclitics, innermost slot first. The names are the databases' own.
PROCLITIC_SLOTS = ("prc0", "prc1", "prc1.5", "prc2", "prc3")
ENCLITIC_SLOTS = ("enc0", "enc1", "enc2")
PROCLITIC_DISPLAY = {
    # prc0
    "Al_det": "الـ", "hAl_det": "هالـ", "AlmA_detneg": "الما", "Aa_prondem": "ا",
    "lA_neg": "لا", "mA_neg": "ما", "ma_neg": "مـ", "mA_part": "ما", "mA_rel": "ما",
    # prc1
    "bi_prep": "بـ", "bi_part": "بـ", "bi_prog": "بـ", "li_prep": "لـ", "la_prep": "لـ",
    "ka_prep": "كـ", "ta_prep": "تـ", "wa_prep": "و", "fiy_prep": "في", "min_prep": "من",
    "m_prep": "مـ", "Ea_prep": "عـ", "EalaY_prep": "على", "libi_prep": "لبـ",
    "li_jus": "لـ", "li_sub": "لـ", "li_conj": "لـ", "la_emph": "لـ", "la_rc": "لـ",
    "sa_fut": "سـ", "Ha_fut": "حـ", "ha_fut": "هـ", "laHa_emphfut": "لحـ", "laHa_rcfut": "لحـ",
    "hA_dem": "ها", "ha_voc": "ها", "yA_voc": "يا", "wA_voc": "وا",
    "$_interrog": "ش", "<i$_interrog": "إش",
    # prc2
    "wa_conj": "و", "wa_part": "و", "wa_sub": "و",
    "fa_conj": "فـ", "fa_part": "فـ", "fa_conn": "فـ", "fa_rc": "فـ", "fa_sub": "فـ",
    # prc3
    ">a_ques": "أ",
}
_PRONOUN = {
    "1s": "ـي", "1p": "ـنا", "2ms": "ـكَ", "2fs": "ـكِ", "2d": "ـكما", "2mp": "ـكم", "2fp": "ـكنّ",
    "2p": "ـكم", "3ms": "ـه", "3fs": "ـها", "3d": "ـهما", "3mp": "ـهم", "3fp": "ـهنّ", "3p": "ـهم",
}
ENCLITIC_DISPLAY = {
    "1s_dobj": "ـني", "1s_pron": "ـيّ", "Ah_voc": "ـاه", "lA_neg": "لا", "part_neg": "ـش",
    "mA_interrog": "ما", "mA_rel": "ما", "mA_sub": "ما",
    "ma_interrog": "مَ", "ma_rel": "مَ", "ma_sub": "مَ", "man_interrog": "من", "man_rel": "من",
}


def _enclitic_display(value: str) -> str:
    if value in ENCLITIC_DISPLAY:
        return ENCLITIC_DISPLAY[value]
    person, _, role = value.partition("_")
    if person in _PRONOUN and role in ("pron", "poss", "dobj"):
        return _PRONOUN[person]
    if person in _PRONOUN and role == "iobj":
        return "ـل" + _PRONOUN[person][1:]
    return value


def extract_clitics(analysis: dict) -> list:
    """One {type, display} per clitic. A value with no Arabic form on record
    is kept under its own name: nothing is dropped."""
    clitics = []
    for slot in PROCLITIC_SLOTS:
        value = analysis.get(slot)
        if value and value not in ("0", "na"):
            clitics.append({"type": value, "display": PROCLITIC_DISPLAY.get(value, value)})
    for slot in ENCLITIC_SLOTS:
        value = analysis.get(slot)
        if value and value not in ("0", "na"):
            clitics.append({"type": value, "display": _enclitic_display(value)})
    return clitics


# ---------------------------------------------------------------------
# Spelling retry
# ---------------------------------------------------------------------
# Tried only for a word the database has no entry for, and accepted only when
# the respelt word has one. Each rule is a spelling the classical texts use
# and the database, built for modern text, does not accept.
_FIXED = (("هاهنا", "ههنا"), ("هولاء", "هؤلاء"), ("ثلثمائة", "ثلاثمائة"), ("سوال", "سؤال"),
          ("هاذا", "هذا"), ("هاذه", "هذه"), ("هاؤلاء", "هؤلاء"))
_RULES = (
    (re.compile(r"اي(?=[ء-ي])"), "ائ"),      # جايز، حقايق، شرايط   -> جائز
    (re.compile(r"(?<!ي)ئ$"), "يء"),                   # شئ، الشئ             -> شيء
    (re.compile(r"يئ$"), "يء"),                        # مجيئ                 -> مجيء
    (re.compile(r"يء$"), "ئ"),                         # يبديء، قريء          -> يبدئ
    (re.compile(r"ءو"), "ؤو"),                         # جاءوا، تشاءون        -> جاؤوا
    (re.compile(r"او(?=ا$|ن$)"), "ؤو"),                # يقراون، اخطاوا       -> يقرؤون
    (re.compile(r"ؤن$"), "ئون"),                       # مستهزؤن              -> مستهزئون
    (re.compile(r"ؤس"), "ؤوس"),                        # رؤسهم                -> رؤوسهم
)


def spelling_variants(word: str) -> list:
    """Other spellings of `word` worth one lookup each, most specific first."""
    out = []
    for old, new in _FIXED:
        if old in word:
            out.append(word.replace(old, new))
    for pattern, replacement in _RULES:
        respelt = pattern.sub(replacement, word)
        if respelt != word:
            out.append(respelt)
    return list(dict.fromkeys(out))


class LexiconAnalyzer:
    """An analyzer that answers from the lexicon or not at all.

    The disambiguator calls `analyze(word)` and scores what comes back against
    BERT's prediction. When the list is empty it returns the prediction
    itself, which is how a guess reaches `token_from`.
    """

    def __init__(self, analyzer, keep_unanalysed=(), readings=None, freq=None, prefer=None):
        self._analyzer = analyzer
        self._prefer = prefer or {}               # word -> the (lex, pos) pairs that win a tie
        self._freq = freq or {}                   # (lex, pos) -> Kashshaf's figure, for ties
        self._keep = frozenset(keep_unanalysed)   # override keys: never respelt
        self._readings = readings or {}           # word -> the (lex, pos) pairs it may have

    def _entries(self, word: str) -> list:
        found = [a for a in self._analyzer.analyze(word) if a.get("source") != "backoff"]
        if self._freq:
            for a in found:
                # A lemma Kashshaf never shows goes last, as one without a figure did before.
                a["pos_lex_logprob"] = a["lex_logprob"] = self._freq.get((_nfc(a.get("lex", "")), a.get("pos")), -99.0)
        wins = self._prefer.get(word)
        if wins:
            for a in found:
                if (_nfc(a.get("lex", "")), a.get("pos")) in wins:
                    a["pos_lex_logprob"] = a["lex_logprob"] = 0.0   # above any figure: a log of a share
        allowed = self._readings.get(word)
        if allowed:
            # A word whose readings are listed keeps only those, if it has any of them.
            found = [a for a in found if (_nfc(a.get("lex", "")), a.get("pos")) in allowed] or found
        return found

    entries = _entries   # the lexicon's own answer for one spelling: what `Tables.lexicon` is set to

    def analyze(self, word: str) -> list:
        found = self._entries(word)
        if found or word in self._keep:
            return found
        for respelt in spelling_variants(word):
            found = self._entries(respelt)
            if found:
                return found
        return []


# ---------------------------------------------------------------------
# Words the database does not list: the supplement and the name list
# ---------------------------------------------------------------------
_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي"})
# derived: a root the database also has; unattested: a root only the root file has; supplement: written by hand
SUPPLEMENT_SOURCES = ("derived", "unattested", "supplement")


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def surface_key(text: str) -> str:
    """A word as the tokeniser writes it: no diacritics, alef and ya folded."""
    return unicodedata.normalize("NFC", text).translate(_TASHKIL).translate(_FOLD)


def _rows(path: Path, columns: int):
    """Tab-separated rows of a list file; `#` starts a comment, short rows are padded."""
    if not path.exists():
        return
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        cells = [c.strip() for c in line.split("\t")]
        if len(cells) > columns:
            raise ValueError(f"{path.name} line {n}: expected at most {columns} columns, found {len(cells)}")
        yield n, cells + [""] * (columns - len(cells))


def load_supplement(path: Path = SUPPLEMENT) -> dict:
    """{form: (lemma, root or None, pos, src)} from `form lemma root pos src` rows.

    A form is a word without its clitics: `محذوف`, not `والمحذوف`. `src` says
    how the row was made: `derived` by rule, `supplement` by review. An empty
    `pos` leaves the part of speech to the tagger.
    """
    table = {}
    for n, (form, lemma, root, pos, src) in _rows(path, 5):
        if not form or not lemma:
            raise ValueError(f"{path.name} line {n}: form and lemma are required")
        if root and not is_root(root):
            raise ValueError(f"{path.name} line {n}: {root!r} is not a root")
        if src not in SUPPLEMENT_SOURCES:
            raise ValueError(f"{path.name} line {n}: src is {src!r}, expected one of {SUPPLEMENT_SOURCES}")
        entry = (lemma, None if pos in ROOTLESS_POS else (root or None), pos, src)
        if table.setdefault(surface_key(form), entry) != entry:
            raise ValueError(f"{path.name} line {n}: {form!r} is listed twice with different analyses")
    return table


def load_names(path: Path = NAMES) -> dict:
    """{form: lemma} from `form lemma` rows; the lemma defaults to the form."""
    return {surface_key(form): (lemma or form) for _, (form, lemma) in _rows(path, 2)}


class Tables:
    """The lists consulted for a word the database has no entry for."""

    def __init__(self, supplement=None, names=None, patches=None, readings=None, context=None):
        self.supplement = supplement or {}
        self.names = names or {}
        self.patches = patches or {}
        self.readings = readings or {}   # word -> the (lex, pos) pairs the analyzer may offer
        self.context = context or {}     # word -> the token it becomes before certain words
        self.lexicon = None              # word -> the database's analyses; without it `backoff` finds nothing
        self._backoff = {}               # word -> what `backoff_candidates` found for it

    @classmethod
    def load(cls):
        return cls(load_supplement(), load_names(), load_root_patches(), *load_readings())


# Proclitic strings, with their clitics innermost first as `extract_clitics` lists them.
_PROCLITICS = {}
for _c, _ct in (("", ()), ("و", ("wa_conj",)), ("ف", ("fa_conj",))):
    for _p, _pt in (("", ()), ("ب", ("bi_prep",)), ("ل", ("li_prep",)), ("ك", ("ka_prep",))):
        _PROCLITICS[_c + _p] = _pt + _ct
        _PROCLITICS[_c + ("لل" if _p == "ل" else _p + "ال")] = ("Al_det",) + _pt + _ct
_PRONOUN_SUFFIXES = {"ه": "3ms", "ها": "3fs", "هما": "3d", "هم": "3mp", "هن": "3fp",
                     "ك": "2ms", "كما": "2d", "كم": "2mp", "كن": "2fp", "ي": "1s", "نا": "1p"}
ACCUSATIVE_ALEF = "ا"
SUFFIXES = (*_PRONOUN_SUFFIXES, ACCUSATIVE_ALEF)
MIN_STEM = 3
# What the tagger may decide for a row that names no part of speech. A row
# written by hand is a noun or an adjective unless it says otherwise: its verbs
# are always written out. A row derived by rule may be any open class.
OPEN_POS = frozenset({"noun", "adj", "verb", "adj_comp", "adj_num", "noun_num", "noun_quant", "adv"})
HAND_ROW_POS = frozenset({"noun", "adj"})


def splits(word: str, suffixes) -> list:
    """Ways of reading `word` as proclitics + stem + one suffix.

    Returns (stem, proclitic types, suffix), the whole word first and then the
    readings that remove least, so وكيع is tried as itself before و + كيع.
    """
    found = []
    for pre, types in _PROCLITICS.items():
        if not word.startswith(pre):
            continue
        rest = word[len(pre):]
        for suffix in ("", *suffixes):
            if suffix and not rest.endswith(suffix):
                continue
            stem = rest[:len(rest) - len(suffix)] if suffix else rest
            if len(stem) >= MIN_STEM or not (pre or suffix):
                found.append((stem, types, suffix))
    found.sort(key=lambda s: (-len(s[0]), bool(s[2]), len(s[1])))
    return found


def _clitic_list(types, enclitic=None) -> list:
    clitics = [{"type": t, "display": PROCLITIC_DISPLAY[t]} for t in types]
    if enclitic:
        clitics.append({"type": enclitic, "display": _enclitic_display(enclitic)})
    return clitics


# ---------------------------------------------------------------------
# Words whose reading is fixed by rule
# ---------------------------------------------------------------------
def _clitic_forms(word: str) -> dict:
    """{form: proclitic types} for `word` alone and behind و ف ب ل ك."""
    return {pre + word: types for pre, types in _PROCLITICS.items() if "Al_det" not in types}


def load_readings(path: Path = READINGS) -> tuple:
    """(readings, context) from `morph_readings.json`; both empty without the file.

    readings: {form: the (lex, pos) pairs kept among the database's analyses}.
    context:  {form: (next words, the token's fields)}; the token replaces the
    tagger's when the following word is one of the next words.
    """
    if not path.exists():
        return {}, {}
    data = json.loads(path.read_text(encoding="utf-8"))
    readings, context = {}, {}
    for entry in data.get("readings", []):
        pairs = frozenset((_nfc(k["lex"]), k["pos"]) for k in entry["keep"])
        for form in _clitic_forms(surface_key(entry["word"])):
            readings[form] = pairs
    for entry in data.get("context", []):
        root = entry.get("root")
        if root is not None and not is_root(root):
            raise ValueError(f"{path.name}: {root!r} is not a root")
        following = frozenset(surface_key(w) for w in entry["next"])
        for form, types in _clitic_forms(surface_key(entry["word"])).items():
            context[form] = (following, {
                "lemma": entry["lemma"], "root": root, "pos": entry["pos"],
                "features": list(entry.get("features", [])), "clitics": _clitic_list(types)})
    return readings, context


def load_preferences(path: Path = READINGS) -> dict:
    """{form: the (lex, pos) pairs that win a tie for it} from the `prefer` list of `morph_readings.json`.

    Unlike `readings`, nothing is removed: the other analyses stay, lose the
    tie, and are stored with the token as `alt`.
    """
    if not path.exists():
        return {}
    prefer = {}
    for entry in json.loads(path.read_text(encoding="utf-8")).get("prefer", []):
        pairs = frozenset((_nfc(k["lex"]), k["pos"]) for k in entry["prefer"])
        for form in _clitic_forms(surface_key(entry["word"])):
            prefer[form] = pairs
    return prefer


def apply_context(token: dict, next_word: Optional[str], tables: Tables) -> dict:
    """`token`, or the token a context rule gives it before `next_word`.

    The rule's token keeps the case the tagger chose and is marked `rule`.
    """
    rule = tables.context.get(token["surface"])
    if rule is None or next_word is None or surface_key(next_word) not in rule[0]:
        return token
    fields = rule[1]
    case = [f for f in token.get("features", []) if f in _CASE.values()]
    return {"surface": token["surface"], "lemma": fields["lemma"], "root": fields["root"], "pos": fields["pos"],
            "features": fields["features"] + case, "clitics": [dict(c) for c in fields["clitics"]], "src": "rule"}


def resolve_unknown(word: str, pred: dict, overrides: dict, tables: Tables) -> dict:
    """The token for a word the database has no entry for.

    `pred` is BERT's prediction for this occurrence, {"pos", "features"}. It is
    stored on the token, so this function can be run again on the JSONL when
    a list changes, without the model. In order: a hand-written override, then
    the supplement and the name list, then `backoff`, and otherwise a guess.

    The two lists are tried together on each reading of the word, the whole
    word first and then the readings that remove least, so a name listed
    whole is found before a supplement word reached by removing a clitic.
    """
    override = overrides.get(word)
    if override is not None:
        token = _token_of_analysis(word, override, tables.patches)
        token.update(src="override", pred=pred)
        return token

    found = (_from_lists(word, pred, tables, last=False) or backoff(word, pred, tables)
             or _from_lists(word, pred, tables, last=True))
    if found is not None:
        return found
    return {"surface": word, "lemma": word, "root": None, "pos": pred["pos"], "features": pred["features"],
            "clitics": [], "src": "guess", "pred": pred}


def _from_lists(word: str, pred: dict, tables: Tables, last: bool) -> Optional[dict]:
    """The supplement and the name list on each reading of `word`.

    A row whose root the database does not have (`unattested`) answers only
    when nothing else does: it is skipped on the first pass and is the only
    kind of row read on the pass made after `backoff` (`last`), so it never
    takes a word from another row, a name, or an entry of the database.
    """
    for stem, types, suffix in splits(word, SUFFIXES):
        pronoun = _PRONOUN_SUFFIXES.get(suffix) if suffix != ACCUSATIVE_ALEF else None
        if pronoun and "Al_det" in types:
            continue                    # a word with the article takes no pronoun
        entry = tables.supplement.get(stem)
        if entry is not None and (entry[3] == "unattested") != last:
            entry = None
        if entry is not None and pronoun and stem.startswith("ال") and not surface_key(entry[0]).startswith("ال"):
            entry = None                # nor does a row listed with its article: القالي is not القال + ي
        if entry is not None:
            lemma, root, pos, src = entry
            if not pos:
                pos = pred["pos"] if pred["pos"] in (HAND_ROW_POS if src == "supplement" else OPEN_POS) else "noun"
            if not (pos == "verb" and "Al_det" in types):
                enclitic = f"{pronoun}_{'dobj' if pos == 'verb' else 'poss'}" if pronoun else None
                return {"surface": word, "lemma": lemma, "root": root, "pos": pos, "features": pred["features"],
                        "clitics": _clitic_list(types, enclitic), "src": src, "pred": pred}
        if last or pronoun or pred["pos"] == "verb":
            continue                    # a name takes no pronoun, and is not a verb
        if "Al_det" in types and "ال" + stem in tables.names:
            # The article belongs to a name listed with it: للطحاوي is ل + الطحاوي.
            stem, types = "ال" + stem, tuple(t for t in types if t != "Al_det")
        if stem in tables.names:
            return {"surface": word, "lemma": tables.names[stem], "root": None, "pos": "noun_prop",
                    "features": pred["features"], "clitics": _clitic_list(types), "src": "name", "pred": pred}
    return None


# ---------------------------------------------------------------------
# Last before a guess: a respelling, or a clitic the database will not attach
# ---------------------------------------------------------------------
# Each rule was measured over every guessed word of the corpus and its matches
# read. A rule that turns real words
# into other words is not here: final اء -> ا, final ا -> ى, ات -> اة, ؤ -> أ, ئ -> ؤ.
#
# (name, pattern, replacement). Words arrive with every alef written ا, and the
# database reads ا as any alef, so a rule that writes أ or آ accepts only the
# entries that have that letter there: تقرء is تقرأ of قرأ, not تقرّا of قرّ.
RESPELLINGS = (
    ("ؤا$ > ؤوا", re.compile(r"ؤا$"), "ؤوا"),                             # جاؤا، اقرؤا
    ("ئو > ؤو", re.compile(r"ئو"), "ؤو"),                                 # مئونته، يتوضئون
    ("ؤ > ؤو", re.compile(r"(?<!ه)ؤ(?=[لندسف])"), "ؤو"),                  # مسؤل، شؤنهم; not هؤلا
    ("ءا > آ", re.compile(r"ءا"), "آ"),                                   # القرءان، ءامنوا، رءاه
    ("ء > ئ", re.compile(r"(?<=.)(?<!^ا)ء(?=.)"), "ئ"),                   # يستهزءون، اسراءيل
    ("ء > ؤ", re.compile(r"(?<=.)ء(?=.)"), "ؤ"),                          # رءياي، المءمنين
    ("ؤ > ئ", re.compile(r"(?<=[^يتنا])ؤ"), "ئ"),                         # يسوؤه، رؤيت; not سيؤتيه، هاؤم
    ("ئ > أ", re.compile(r"(?<=[^اويءؤئ])ئ(?=.)"), "أ"),                  # مسئلة، فسئلوهم; not طئ
    ("ائ > اء", re.compile(r"ائ(?=[ةهتاو])"), "اء"),                      # قرائته، جائهم
    ("ي$ > يء", re.compile(r"ي$"), "يء"),                                 # يجي، البذي
    ("ء$ > أ", re.compile(r"(?<=[^اويه])ء$"), "أ"),                       # يقرء، مبتدء; not نسخهء
    ("ا$ > اء", re.compile(r"^([وف]?(?:[بك]?ال|لل).{2,})ا$"), r"\1اء"),   # الهندبا، الانبيا
)
_HAMZA_ALEF = {"أ": "أإ", "آ": "آ"}

NOMINAL_POS = frozenset({"noun", "adj", "noun_prop", "adj_comp", "adj_num", "noun_num", "noun_quant"})
# A particle written onto the next word: its clitic type, what the word must be,
# its least length, and the shorter words the particle is joined to often
# enough to list. Any other short remainder is as likely no word at all:
# مانند is Persian, ياتل is يأتل.
JOINED = {
    "يا": ("yA_voc", "nominal", 4, frozenset("قوم رب بن ابن بني ابت ابا ابي اهل اخي ادم ذا عم ام".split())),
    "لا": ("lA_neg", "imperfect", 3, frozenset()),
    "ما": ("mA_part", "verb", 4, frozenset("دام زال شاء جاء زاد كان قال زلت دمت كنت شئت".split())),
}
SECOND_PRONOUNS = {"ه": "3ms", "ها": "3fs", "هما": "3d", "هم": "3mp", "هن": "3fp"}
_BACKOFF_CACHE = 500_000


def _has(analysis: dict, slots) -> bool:
    return any(analysis.get(s) not in (None, "0", "na") for s in slots)


def _fits(analysis: dict, need: str) -> bool:
    pos = analysis.get("pos")
    if need == "nominal":
        return pos in NOMINAL_POS
    if need == "imperfect":
        return pos == "verb" and analysis.get("asp") == "i"
    return pos == "verb"


def _writes(analysis: dict, respelt: str) -> bool:
    """True when the entry has the أ or آ that `respelt` writes, where it writes it."""
    written = analysis.get("diac", "").replace("ٱ", "ا").translate(_TASHKIL)
    return len(written) == len(respelt) and all(
        w in _HAMZA_ALEF[r] for r, w in zip(respelt, written) if r in _HAMZA_ALEF)


def _own_name(analysis: dict, stem: str) -> bool:
    """False for an abbreviation, and for a name that is not the whole of `stem`.

    The database lists so many names that most strings are one of them behind
    a clitic: الصلا would be the name صلاءة, ياجبال the name جبالة.
    """
    pos = analysis.get("pos")
    if pos == "noun_prop":
        return surface_key(lemma_of(analysis.get("lex", ""))) == surface_key(stem)
    return pos != "abbrev"


def backoff_candidates(word: str, lexicon, patches: dict) -> Optional[tuple]:
    """(src, rule, stem, entries) for a word no list has, or None: what the lexicon
    offers once the word is respelt, or once a clitic it would not attach is taken off.

    `stem` is the string looked up. Each entry is (token, frequency): the token
    lacks `surface`, `src` and `pred`, and the frequency is the database's own
    log-probability, -99 for an entry its corpus never met. A respelling is
    tried before a clitic, and the first rule the lexicon answers is the only one used.
    """
    def entries(analyses, stem, before=(), after=None):
        out = []
        for a in analyses:
            if not _own_name(a, stem):
                continue
            t = _token_of_analysis(word, a, patches)
            del t["surface"]
            pro = [c for c in t["clitics"] if c["type"] in PROCLITIC_DISPLAY]
            enc = [c for c in t["clitics"] if c["type"] not in PROCLITIC_DISPLAY]
            t["clitics"] = pro + _clitic_list(before) + enc + (_clitic_list((), after) if after else [])
            frequency = float(a.get("pos_lex_logprob") or -99)
            same = next((i for i, (seen, _) in enumerate(out) if seen == t), None)
            if same is None:
                out.append((t, frequency))
            elif frequency > out[same][1]:
                out[same] = (t, frequency)
        return out

    for name, pattern, replacement in RESPELLINGS:
        respelt = pattern.sub(replacement, word)
        if respelt != word:
            found = lexicon(respelt)
            if set(replacement) & set(_HAMZA_ALEF):
                found = [a for a in found if _writes(a, respelt)]
            found = entries(found, respelt)
            if found:
                return "respelt", name, respelt, found

    for conj, conj_types in (("", ()), ("و", ("wa_conj",)), ("ف", ("fa_conj",))):
        for particle, (clitic, need, least, short) in JOINED.items():
            if not word.startswith(conj + particle):
                continue
            rest = word[len(conj) + len(particle):]
            if len(rest) < least and rest not in short:
                continue
            found = [a for a in lexicon(rest) if _fits(a, need) and not _has(a, PROCLITIC_SLOTS)]
            if particle == "يا":
                # One calls on one's own: ياعبادي، ياابانا. يامنهم is the verb يأمنهم.
                found = [a for a in found if not _has(a, ENCLITIC_SLOTS)
                         or re.match(r"1\w*_(poss|pron)$", str(a.get("enc0", "")))]
            found = entries(found, rest, (clitic,) + conj_types)
            if found:
                return "clitic", particle, rest, found

    for suffix, person in SECOND_PRONOUNS.items():
        rest = word[:len(word) - len(suffix)]
        if word.endswith(suffix) and len(rest) >= MIN_STEM + 1:
            # The first of two pronouns is the speaker or the one spoken to: أنشدنيه، زوجتكها.
            found = entries([a for a in lexicon(rest) if a.get("pos") == "verb"
                             and re.fullmatch(r"[12]\w*_dobj", str(a.get("enc0", "")))], rest, (), person + "_dobj")
            if found:
                return "clitic", "second pronoun", rest, found
    return None


def backoff(word: str, pred: dict, tables: Tables) -> Optional[dict]:
    """The token for a guessed word the lexicon has under another spelling or behind a clitic.

    The tagger's prediction decides, and where it cannot, nothing is decided
    and the word stays a guess:

    - A clitic reading needs a prediction that allows it. The tagger gives a
      joined word the part of speech of its particle (لايجوز is `part_neg`) or
      of an unknown word (`noun_prop`), so only a plain contradiction refuses:
      a noun where the rule needs a verb, a verb after يا.
    - A respelt word takes the entries with the predicted part of speech. With
      none of those, it takes the others only if they share one root.
    - Then the entry sharing most features with the prediction, then the most
      frequent, then the one whose lemma is the word itself. Entries still
      level decide nothing if they differ in lemma and in root; of one lemma
      under two roots (زال) the database's first is taken.
    """
    if tables.lexicon is None:
        return None
    if word not in tables._backoff:
        if len(tables._backoff) >= _BACKOFF_CACHE:
            tables._backoff.clear()
        tables._backoff[word] = backoff_candidates(word, tables.lexicon, tables.patches)
    found = tables._backoff[word]
    if found is None:
        return None
    src, rule, stem, pool = found
    if src == "clitic":
        if rule == "يا":
            if pred["pos"] == "verb" and stem not in JOINED[rule][3]:
                return None
        elif pred["pos"] in NOMINAL_POS and pred["pos"] != "noun_prop":
            return None
    else:
        same = [e for e in pool if e[0]["pos"] == pred["pos"]]
        if not same and len({t["root"] for t, _ in pool}) > 1:
            return None
        pool = same or pool
    wanted, stem = set(pred["features"]), surface_key(stem)
    rank = lambda e: (len(wanted.intersection(e[0]["features"])), e[1], surface_key(e[0]["lemma"]) == stem)
    top = max(map(rank, pool))
    level = [t for t, f in pool if rank((t, f)) == top]
    if len({t["root"] for t in level}) > 1 and len({surface_key(t["lemma"]) for t in level}) > 1:
        return None
    best = level[0]
    return {"surface": word, **best, "features": list(best["features"]),
            "clitics": [dict(c) for c in best["clitics"]], "src": src, "pred": pred}


# ---------------------------------------------------------------------
# From an analysis to a stored token
# ---------------------------------------------------------------------
def is_guess(analysis: Optional[dict]) -> bool:
    """BERT's bare prediction: the database had no entry. It has tags and no lexeme."""
    return analysis is None or ("root" not in analysis and "source" not in analysis)


def _token_of_analysis(word: str, analysis: dict, patches: dict) -> dict:
    listed = isinstance(analysis.get("features"), list) and isinstance(analysis.get("clitics"), list)
    return {
        "surface": word,
        "lemma": lemma_of(analysis.get("lex", word)),
        "root": root_of(analysis, patches),
        "pos": analysis.get("pos", "UNK"),
        "features": analysis["features"] if listed else extract_features(analysis),
        "clitics": analysis["clitics"] if listed else extract_clitics(analysis),
    }


def token_from(word: str, analysis: Optional[dict], overrides: dict, tables: Tables) -> dict:
    """The token the pipeline stores for one word, without its `idx`.

    A token from the database has no `src`. Any other has `src` (`override`,
    `derived`, `supplement`, `name`, `respelt`, `clitic` or `guess`) and `pred`,
    BERT's prediction.
    """
    if not is_guess(analysis):
        return _token_of_analysis(word, analysis, tables.patches)
    pred = {"pos": (analysis or {}).get("pos") or "UNK", "features": extract_features(analysis or {})}
    return resolve_unknown(word, pred, overrides, tables)


# ---------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------
def open_database(name_or_path=MORPH_DB):
    """A morphology database from a file, or one of CAMeL Tools' own by name."""
    from camel_tools.morphology.database import MorphologyDB
    path = Path(str(name_or_path))
    if path.is_file():
        return MorphologyDB(str(path), "a")
    if path.suffix == ".db" or len(path.parts) > 1:
        raise FileNotFoundError(
            f"No morphology database at {path}.\nDownload Camel Morph MSA (CC BY 4.0) from\n  {CAMEL_MORPH_URL}\n"
            f"into that folder, or set [morphology] database in config.toml.")
    return MorphologyDB.builtin_db(str(name_or_path), "a")


def load_disambiguator(batch_size: int, keep_unanalysed=(), database=MORPH_DB, use_gpu: Optional[bool] = None,
                       readings=None):
    """CAMeL's MSA BERT tagger over `database`, answering from the lexicon only."""
    import torch
    from camel_tools.data import CATALOGUE
    from camel_tools.disambig.bert import BERTUnfactoredDisambiguator
    from camel_tools.disambig.bert.unfactored import FEATURE_SET_MAP
    from camel_tools.morphology.analyzer import Analyzer

    model = CATALOGUE.get_dataset("DisambigBertUnfactored", "msa")
    config = json.loads(Path(model.path, "default_config.json").read_text(encoding="utf-8"))
    if use_gpu is None:
        use_gpu = torch.cuda.is_available() and torch.cuda.device_count() > 0
    # About 90 KB a cached word with this database, and a miss costs 1.5 ms: 10,000 words
    # is 0.9 GB a process. At 100,000 six processes outgrew 64 GB and the run paged.
    # The library's own cache is not used: to drop one word it reads through all it holds,
    # which at 10,000 words was a sixth of the tagger's time.
    database_analyzer = Analyzer(open_database(database), backoff="NONE", cache_size=0)
    database_analyzer.analyze = _recent(database_analyzer.analyze, ANALYSIS_CACHE)
    analyzer = LexiconAnalyzer(database_analyzer,
                               keep_unanalysed, readings, load_lemma_freq() if TIE_BREAK == "kashshaf" else None,
                               load_preferences())
    disambiguator = BERTUnfactoredDisambiguator(
        str(model.path), analyzer,
        features=FEATURE_SET_MAP[config["feature"]],
        top=50,    # the whole top of the list, so `tied_readings` can see what tied
        scorer=config["scorer"],
        tie_breaker=config["tie_breaker"],
        use_gpu=use_gpu,
        batch_size=batch_size,
        ranking_cache=None,
        ranking_cache_size=0,
    )
    disambiguator.lexicon = analyzer.entries   # for `Tables.lexicon`: the same database, the same readings
    if RANK_CACHE:
        _remember_rankings(disambiguator, RANK_CACHE)
    return disambiguator


# How many (word, prediction) pairs a tagging process remembers the ranking of; 0 for none.
# Scoring the database's analyses of a word against the prediction is two thirds of the
# tagger's time (some forty analyses a word, in Python), and the same word with the same
# prediction always ranks the same. Only the analyses that share the top score are kept,
# which is all the pipeline reads (the one taken and what tied with it): a few KB an entry.
RANK_CACHE = 60_000

# How many words a tagging process keeps the database's analyses of.
ANALYSIS_CACHE = 10_000


def _recent(function, limit: int):
    """`function` of one argument, remembering its last `limit` different arguments.

    The one least lately asked for is dropped, at a cost that does not grow with `limit`.
    A cache that stops taking entries when full serves the books a run began with and not
    the ones it is on; one that keeps the most often asked for does the same more slowly.
    """
    from collections import OrderedDict
    seen = OrderedDict()

    def remembered(key):
        try:
            value = seen[key]
        except KeyError:
            value = seen[key] = function(key)
            if len(seen) > limit:
                seen.popitem(last=False)
            return value
        seen.move_to_end(key)
        return value

    return remembered


def _remember_rankings(disambiguator, limit: int) -> None:
    """The ranking of a (word, prediction) pair, kept for the `limit` pairs last asked for."""
    from collections import OrderedDict
    rank = disambiguator._scored_analyses
    features = disambiguator._features
    seen = OrderedDict()

    def ranked(word, prediction):
        key = (word, tuple(prediction[f] for f in features))
        hit = seen.get(key)
        if hit is not None:
            seen.move_to_end(key)
            return hit
        scored = rank(word, prediction)
        top = [s for s in scored if abs(s.score - scored[0].score) <= 1e-9] if scored else scored
        seen[key] = top
        if len(seen) > limit:
            seen.popitem(last=False)
        return top

    disambiguator._scored_analyses = ranked


def open_lexicon(readings=None, database=MORPH_DB):
    """The lookup `Tables.lexicon` needs, without the tagger: for `apply_lists.py`."""
    from camel_tools.morphology.analyzer import Analyzer
    return LexiconAnalyzer(Analyzer(open_database(database), backoff="NONE", cache_size=0), readings=readings).entries
