#!/usr/bin/env python3
"""Body cleaning, version 2: run on every page before morphology."""
import html
import re

__all__ = ["clean_body_v2", "CLEANER_VERSION"]

CLEANER_VERSION = 2

TITLE_OPEN = re.compile(r"<title\s+id=\d+\s+parent=\d+\s*>")
TITLE_CLOSE = re.compile(r"</title\s*>")
_PH_OPEN, _PH_CLOSE = "", ""

SPACE_PATTERNS = [
    ("openiti_at_marker", re.compile(r"@{1,2}(?:HAD|QUR|NUM|AUTO|CHECK|MS)?\d*", re.I)),
    ("openiti_bare_control", re.compile(r"(?<![A-Za-z])(?:HAD\d*|QUR\d*|QB|QE|AUTO|CHECK|NUM\d*|MS\d+)(?![A-Za-z])")),
    ("hash_marker", re.compile(r"#\d+\s*#")),
    ("hash_word", re.compile(r"#\$?[A-Za-z]\w*", re.ASCII)),
    ("book_chapter_marker", re.compile(r"\[(?:book|chapter|part|vol|volume)\s+[^\]]{0,60}\]", re.I)),
    ("md_image", re.compile(r"!\[[^\]\n؀-ۿ]*\]\([^)\n؀-ۿ]*\)")),
    ("md_image_orphan", re.compile(r"!\[\]\((?=\s|$)")),
    ("file_ref", re.compile(r"[A-Za-z0-9_\-./\\]*\.(?:png|jpe?g|gif|pdf|html?|tiff?|jp2|djvu|xml|txt)\b", re.I)),
    ("url", re.compile(r"(?:https?|inr|ftp)://\S+|www\.\S+", re.I)),
    ("page_marker", re.compile(r"\bPage[VW]\w*P\w*|\bMS_PAGE\w*", re.I)),
    ("kraken_local", re.compile(r"\b(?:kraken|local)\b", re.I)),
    ("editorial_words", re.compile(r"\b(?:hadeeth|Note|hunayn)\b")),
    ("equals_rule", re.compile(r"={3,}")),
    ("footnote_rule", re.compile(r"¬?_{3,}")),
    ("underscore", re.compile(r"_+")),
    ("pipe_runs", re.compile(r"\|{2,}")),
    ("bracketed_latin", re.compile(r"\[[A-Za-z][A-Za-z0-9 ,.:;'\-]*\]")),
    # Last of the hash patterns: any `#` still there. OpenITI's `#####ENDNOTES#` loses its word
    # above and would leave `#### #`; Shamela has rules and separators of `#`.
    ("hash_any", re.compile(r"#+")),
]

FOOTNOTE_ANCHOR = re.compile(r"\(¬\s*([\d٠-٩]+)\)")
STRAY_NOT_SIGN = re.compile(r"¬")

# A space, not nothing: the source used these where a word ended.
INVISIBLES = re.compile(r"[​-‏‪-‮⁦-⁩﻿   ]")

# More that cannot be seen or was never text: the other format controls (U+2060 to U+2064,
# U+206A to U+206F, the Arabic letter mark), a tab, control characters, private-use
# characters, and the replacement character a broken source leaves.
OTHER_UNSEEN = re.compile("[\u2060-\u2064\u206A-\u206F\u061C\t\x00-\x08\x0B-\x1F\x7F\uE000-\uF8FF\uFFFD]")

# Not `<` and `>`: the display layer strips anything in angle brackets.
ENTITY = re.compile(r"&(?:[A-Za-z]+|#\d+|#x[0-9A-Fa-f]+);")
_ENTITY_MAP = {"&lt;": "‹", "&gt;": "›"}
DOUBLE_ENT = re.compile(r"&lt;&lt;|&gt;&gt;")


def _decode_entity(m: re.Match) -> str:
    e = m.group(0)
    return _ENTITY_MAP.get(e, html.unescape(e))


def _double_quote(m: re.Match) -> str:
    return "«" if m.group(0) == "&lt;&lt;" else "»"


# Only Latin-named tags are markup; an Arabic-named one (<رمز>) holds a word.
BR_TAG = re.compile(r"<br\s*/?>", re.I)
HTML_TAG = re.compile(r"</?[A-Za-z!][^<>]{0,200}>")
# Tags that end one piece of text and begin another: a table cell, a paragraph, a list item,
# a rule. Deleting them outright ran the last word of a cell into the first of the next.
BLOCK_TAG = re.compile(
    r"</?(?:td|th|tr|table|tbody|thead|tfoot|caption|p|div|li|ul|ol|dl|dt|dd|h[1-6]|hr|blockquote|pre|section|article)"
    r"(?![A-Za-z0-9])[^<>]{0,200}>", re.I)
# A page reference OpenITI writes into the text: <ج3/3>, <ص: 2>. Not a word.
PAGE_REF = re.compile(r"<\s*[جص]\s*[:.]?\s*[\d٠-٩]+(?:\s*/\s*[\d٠-٩]+)?\s*>")

LATIN_RUN = re.compile(r"[A-Za-z][A-Za-z0-9'’.\-]*")
LATIN_DENSITY_GUARD = 0.25

# Skip-class characters: `أيضا-ابن` would otherwise be the one token `أيضاابن`.
ARABIC = r"؀-ۿݐ-ݿࢠ-ࣿ"
JOINING_SEPARATOR = re.compile(f"(?<=[{ARABIC}])\\s*[-–—·]+\\s*(?=[{ARABIC}])")

MULTI_SPACE = re.compile(r"[ \t]{2,}")
SPACE_AROUND_NL = re.compile(r"[ \t]*\n[ \t]*")
MULTI_NL = re.compile(r"\n{3,}")


def latin_density(text: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    latin = sum(1 for c in letters if c.isascii())
    return latin / len(letters)


# A vowel mark that sits on nothing: a run of marks (tanwin, the short vowels, shadda,
# sukun, U+0653 to U+065F, the dagger alif) whose first mark does not follow an Arabic
# letter. What may come before a mark that stays: a letter (U+0621 to U+064A with the
# tatweel that texts use to carry a mark, U+066E to U+06D3, U+06D5, U+06EE to U+06FF, the
# presentation forms), another mark (so shadda with its vowel is never split, which the
# cleaner before this one did), a Quranic annotation sign, a zero-width joiner or
# non-joiner, and the dotted circle that grammars write a mark on.
STRAY_MARKS = re.compile(
    "(?<![\u0621-\u064A\u066E-\u06D3\u06D5\u06EE-\u06FF\uFB50-\uFDFF\uFE70-\uFEFF"
    "\u064B-\u065F\u0670\u06D6-\u06ED\u200C\u200D\u25CC])"
    "[\u064B-\u065F\u0670]+")


# Words an editor restored, which OpenITI writes in angle brackets: `<لا>`, `<في>`. Left so,
# the tagger and the reader both take them for tags and drop them, and `ينبغي` stands where
# the edition reads `لا ينبغي`. They are kept as words, in single guillemets.
EDITORS_WORDS = re.compile("<+([^<>\n]{0,200}[\u0621-\u064A][^<>\n]{0,200})>+")

# A word character: an Arabic letter or a mark on one.
_WORD_CHAR = "\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF"
# A heading tag that touches a word on its outer side. The tagger parts words at a tag and
# the reader deletes the tag, so `ب<title>الشوارد</title>ثم` is three words to one and two
# to the other. A space is put there: the page is read as it was tagged.
_OPEN_AFTER_WORD = re.compile(f"(?<=[{_WORD_CHAR}])(?={_PH_OPEN})")
_WORD_AFTER_CLOSE = re.compile(f"(?<={_PH_CLOSE})(?=[{_WORD_CHAR}])")
# One heading ending where the next begins, `<title …>ش</title><title …>ر`: two words too.
_CLOSE_THEN_OPEN = re.compile(f"(?<={_PH_CLOSE})(?={_PH_OPEN})")


def clean_body_v2(body: str) -> str:
    """Clean one page body before morphology. Corpus-agnostic."""
    if not body:
        return body

    # Before the headings are set aside: their placeholders are private-use characters.
    body = OTHER_UNSEEN.sub(" ", body)

    titles = TITLE_OPEN.findall(body)
    body = TITLE_OPEN.sub(_PH_OPEN, body)
    body = TITLE_CLOSE.sub(_PH_CLOSE, body)

    # Doubled first, so `&lt;&lt;` is a quotation mark and not two brackets.
    if "&" in body:
        body = DOUBLE_ENT.sub(_double_quote, body)
        body = ENTITY.sub(_decode_entity, body)

    body = BR_TAG.sub("\n", body)
    body = BLOCK_TAG.sub(" ", body)
    body = HTML_TAG.sub("", body)
    body = PAGE_REF.sub(" ", body)
    body = EDITORS_WORDS.sub(lambda m: " \u2039" + m.group(1).strip() + "\u203A ", body)
    # No `<` or `>` is left but a heading's: the tagger and the reader take whatever stands
    # between two of them for a tag and drop it. `<...>` for a gap becomes `\u2039...\u203A`.
    body = body.replace("<", "\u2039").replace(">", "\u203A")

    body = FOOTNOTE_ANCHOR.sub(r"(\1)", body)

    # Before the invisible characters become spaces: a mark after a zero-width joiner stays.
    body = STRAY_MARKS.sub("", body)

    for _name, rx in SPACE_PATTERNS:
        body = rx.sub(" ", body)
    body = STRAY_NOT_SIGN.sub(" ", body)

    if latin_density(body) <= LATIN_DENSITY_GUARD:
        body = LATIN_RUN.sub(" ", body)

    body = INVISIBLES.sub(" ", body)

    body = JOINING_SEPARATOR.sub(" ", body)

    body = SPACE_AROUND_NL.sub("\n", body)
    body = MULTI_SPACE.sub(" ", body)
    body = MULTI_NL.sub("\n\n", body)
    body = body.strip()
    body = _OPEN_AFTER_WORD.sub(" ", body)
    body = _WORD_AFTER_CLOSE.sub(" ", body)
    body = _CLOSE_THEN_OPEN.sub(" ", body)

    if titles:
        it = iter(titles)
        body = re.sub(_PH_OPEN, lambda m: next(it), body)
    body = body.replace(_PH_CLOSE, "</title>").replace(_PH_OPEN, "")
    return body
