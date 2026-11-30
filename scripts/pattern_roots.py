#!/usr/bin/env python3
"""
A root and a lemma for a word from its pattern alone.

Arabic derives words by fitting a root into a template: استفعال takes ح.ب.ب
and gives استحباب, مفعول takes ح.ذ.ف and gives محذوف. This module runs that
backwards. It lays each template over a word, reads the radicals off the
open positions, and keeps a root only when the morphology database already
has that root for other words. A word is answered when every template that
fits agrees on one root; when they disagree the candidates are returned and
nothing is decided.

No word list is consulted. The only outside knowledge is the set of roots the
database has.

    from pattern_roots import PatternAnalyzer
    analyzer = PatternAnalyzer(known_roots)
    analyzer.analyse("استحباب")     # [Reading(root="ح.ب.ب", lemma="استحباب", kind="noun")]

Words are given as the tokeniser writes them: no diacritics, أ إ آ written ا,
ى written ي. Clitics are not removed here; the caller does that.

What it cannot do: tell a hollow root in و from one in ي when the database
has both (ح.و.ض and ح.ي.ض), give the singular of a broken plural, or read a
bare three-letter word, which fits too many templates.
"""
import itertools
from collections import namedtuple

# `fixed` is how many letters of the word the template accounted for by itself:
# استفعال fixes four, افتعال three. `weak` is true when a radical was supplied
# or replaced, not read as written.
Reading = namedtuple("Reading", "root lemma kind fixed weak")

HAMZA = "ءؤئ"
EMPHATIC = "صضطظ"
# A radical written with a weak letter may be another radical underneath.
#   position -> letter -> what the radical may be
_WEAK = {
    1: {"ا": "أ", "ي": "يو"},
    2: {"ا": "ويأ", "ي": "يو", "ئ": "أوي"},
    3: {"ا": "ويأ", "ي": "يو", "ء": "أوي"},
    4: {"ا": "ويأ", "ي": "يو"},
}
# Letters that are never a radical where they stand in a template's open position.
_NOT_RADICAL = "ةى"

# ---------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------
# A digit is a radical; any other character is itself. After `=` comes the
# root when it is not simply 1.2.3: `W` is a weak radical that is not written
# (و or ي), and a repeated digit is a doubled radical written once.
NOUNS = """
1ا23 12ي3 12و3 12ا3 م12و3 م123 م12ا3 م12ي3 ا123 123ان 123اء ا12ا3 ا123اء
ت12ي3 ت123 ت12ا3 م1ا23 ت1ا23 ان12ا3 من123 ا1ت2ا3 م1ت23 است12ا3 مست123
1وا23 12ائ3 م1ا2ي3 ا1ا23 ا1ا2ي3 ت1ا2ي3 1وا2ي3 1ا2و3 مت123 مت1ا23
1234 م1234 ت1234 123ا4 12ا34 12ا3ي4 مت1234
1ا2=1.2.2 م12=1.2.2 ا12=1.2.2 ت1ا2=1.2.2 ان12ا2=1.2.2 من12=1.2.2 م1ت2=1.2.2
مست12=1.2.2 مت1ا2=1.2.2
م1و3=1.W.3 م1ي3=1.W.3 م1ا3=1.W.3 است1ا3=1.W.3 مست1ي3=1.W.3 مست1ا3=1.W.3
ا1ا3=1.W.3 من1ا3=1.W.3 م1تا3=1.W.3 ان1يا3=1.W.3 ا1تيا3=1.W.3
1ا2=1.2.W م12=1.2.W مست12=1.2.W م1ت2=1.2.W من12=1.2.W مت12=1.2.W مت1ا2=1.2.W
ات2ا3=و.2.3 مت23=و.2.3 ا2ا3=و.2.3 مست23=و.2.3
"""
# The eighth form after an emphatic or a dental: اضطراب, ازدحام, ادعاء.
ASSIMILATED = (("ا1ط2ا3", EMPHATIC), ("م1ط23", EMPHATIC), ("ا1ط23", EMPHATIC),
               ("ا1د2ا3", "زدذ"), ("م1د23", "زدذ"), ("ا1د23", "زدذ"))
# Perfect verbs: template -> the lemma is the form itself.
PERFECTS = """
1ا23 ا123 ت123 ت1ا23 ان123 ا1ت23 است123 1234 ت1234
است12=1.2.2 ا1ت2=1.2.2 ان12=1.2.2 ت1ا2=1.2.2
است1ا3=1.W.3 ا1تا3=1.W.3 ان1ا3=1.W.3 ات23=و.2.3
"""
# Imperfect verbs without their prefix letter: template -> the perfect.
IMPERFECTS = (
    ("123", "123"), ("1ا23", "1ا23"), ("ت123", "ت123"), ("ت1ا23", "ت1ا23"), ("ن123", "ان123"),
    ("1ت23", "ا1ت23"), ("ست123", "است123"), ("1234", "1234"), ("ت1234", "ت1234"),
    ("ست12=1.2.2", "است12"), ("1ت2=1.2.2", "ا1ت2"), ("ن12=1.2.2", "ان12"),
    ("ست1ي3=1.W.3", "است1ا3"), ("1تا3=1.W.3", "ا1تا3"), ("ن1ا3=1.W.3", "ان1ا3"),
    ("1و3=1.و.3", "1ا3"), ("1ي3=1.ي.3", "1ا3"), ("ت23=و.2.3", "ات23"),
)
NOUN_ENDINGS = ("", "ة", "ات", "ون", "ين", "ان", "تان", "تين")
PERFECT_ENDINGS = ("", "ت", "وا", "نا", "تم", "تما", "تن", "ن", "تا")
IMPERFECT_PREFIXES = "يتنا"
IMPERFECT_ENDINGS = ("", "ون", "ين", "ان", "وا", "ن")


def _parse(spec: str):
    template, _, root = spec.partition("=")
    slots = sorted({c for c in template if c.isdigit()})
    return template, (root or ".".join(slots))


def _fixed(template: str, spec: str = "") -> int:
    """The template's own letters. A weak letter standing where a radical is
    missing is not one of them: the ا of استقامة is the root's, not the template's."""
    return sum(1 for c in template if not c.isdigit()) - ("W" in spec or spec.startswith("و."))


def _by_length(templates: list) -> dict:
    index = {}
    for entry in templates:
        index.setdefault(len(entry[0]), []).append(entry)
    return index


class PatternAnalyzer:
    def __init__(self, known_roots, attested=None):
        """`known_roots` are the database's roots, radicals joined by dots.
        `attested(word)` says whether a form occurs in the corpus; it is used
        only to choose a singular for a sound plural."""
        self.known = frozenset(known_roots)
        self.attested = attested or (lambda word: False)
        # Each list is keyed by the template's length: only those can fit.
        self._nouns = _by_length([(*_parse(s), None) for s in NOUNS.split()]
                                 + [(*_parse(t), first) for t, first in ASSIMILATED])
        self._perfects = _by_length([_parse(s) for s in PERFECTS.split()])
        self._imperfects = _by_length([(*_parse(s), lemma) for s, lemma in IMPERFECTS])

    # ---- one template over one string --------------------------------
    def _roots(self, template: str, root_spec: str, text: str, first=None):
        """Every known root `text` has under `template`, with the radicals it was read with."""
        radicals = {}
        for mark, letter in zip(template, text):
            if mark.isdigit():
                if letter in _NOT_RADICAL or radicals.setdefault(mark, letter) != letter:
                    return
            elif mark != letter:
                return
        if first is not None and radicals["1"] not in first:
            return
        if len(set(radicals.values())) == 1 and len(radicals) > 2:
            return                                  # ككك
        choices = []
        for part in root_spec.split("."):
            if part == "W":
                choices.append("وي")
            elif part.isdigit():
                letter = radicals[part]
                choices.append(_WEAK[int(part)].get(letter) or ("أ" if letter in HAMZA else letter))
            else:
                choices.append(part)
        # A radical is read as written when that gives a root: متعين is ع.ي.ن,
        # and ع.و.ن is not offered. Only when it does not are the others tried.
        supplied = "W" in root_spec or root_spec.startswith("و.")
        if "W" not in root_spec and "ا" not in radicals.values():
            written = ".".join(c[0] for c in choices)
            if written in self.known:
                yield written, radicals, supplied
                return
        for combo in itertools.product(*choices):
            root = ".".join(combo)
            if root in self.known:
                yield root, radicals, True

    @staticmethod
    def _fill(template: str, radicals: dict) -> str:
        return "".join(radicals.get(c, c) for c in template)

    # ---- a word ------------------------------------------------------
    def readings(self, word: str) -> list:
        """Every (root, lemma, kind) some template gives `word`, nouns first."""
        found = []
        if len(word) == 3:
            # A three-letter word is read only as its own root: شقص is ش.ق.ص.
            for root, _, weak in self._roots("123", "1.2.3", word):
                if root == ".".join(word):
                    found.append(Reading(root, word, "noun", 0, weak))
            return found
        for ending in NOUN_ENDINGS:
            if ending and not word.endswith(ending):
                continue
            base = word[:len(word) - len(ending)] if ending else word
            if len(base) < (3 if ending else 4):
                continue
            if len(base) == 3 and ending in ("ة", "ات", "تان", "تين"):
                for root, _, weak in self._roots("123", "1.2.3", base):      # فعلة
                    if root == ".".join(base):
                        found.append(Reading(root, self._singular(base, ending), "noun", 0, weak))
            for template, spec, first in self._nouns.get(len(base), ()):
                for root, _, weak in self._roots(template, spec, base, first):
                    found.append(Reading(root, self._singular(base, ending), "noun", _fixed(template, spec), weak))
        for ending in PERFECT_ENDINGS:
            if ending and not word.endswith(ending):
                continue
            base = word[:len(word) - len(ending)] if ending else word
            if len(base) < 4:
                continue
            for template, spec in self._perfects.get(len(base), ()):
                for root, _, weak in self._roots(template, spec, base):
                    found.append(Reading(root, base, "verb", _fixed(template, spec), weak))
        if word[0] in IMPERFECT_PREFIXES:
            for ending in IMPERFECT_ENDINGS:
                if ending and not word.endswith(ending):
                    continue
                base = word[1:len(word) - len(ending)] if ending else word[1:]
                if len(base) < 3:
                    continue
                for template, spec, lemma in self._imperfects.get(len(base), ()):
                    for root, radicals, weak in self._roots(template, spec, base):
                        found.append(Reading(root, self._fill(lemma, radicals), "verb", _fixed(template, spec) + 1, weak))
        return found

    def _singular(self, base: str, ending: str) -> str:
        if ending in ("ة", "تان", "تين"):
            return base + "ة"
        if ending == "ات":
            return base + "ة" if self.attested(base + "ة") or not self.attested(base) else base
        return base

    def analyse(self, word: str, prefer_fixed: bool = False) -> list:
        """The readings of `word`, one per root. One root: the word is answered.
        Several: the templates disagree and the caller should decide nothing.

        With `prefer_fixed`, a template that accounts for more of the word's
        letters wins over one that accounts for fewer: مستدل is read as
        مستفعل of د.ل.ل and not as مفتعل of س.د.ل.
        """
        readings = self.readings(word)
        if prefer_fixed and readings:
            most = max(r.fixed for r in readings)
            readings = [r for r in readings if r.fixed == most]
        by_root = {}
        for reading in readings:
            by_root.setdefault(reading.root, reading)
        return list(by_root.values())

    def root(self, word: str, prefer_fixed: bool = False):
        """The reading of `word` when the templates agree on one root, else None."""
        found = self.analyse(word, prefer_fixed)
        return found[0] if len(found) == 1 else None
