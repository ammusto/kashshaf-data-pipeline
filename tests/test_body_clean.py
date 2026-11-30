#!/usr/bin/env python3
"""clean_body_v2 against the cases the September audit actually found."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from body_clean import clean_body_v2  # noqa: E402

ARABIC = re.compile(r"[؀-ۿ]")


def has_no_latin(s: str) -> bool:
    return not re.search(r"[A-Za-z]", s)


def test_had_control_word():
    """`HAD01` is an OpenITI hadith marker, not a word."""
    out = clean_body_v2("حدثنا HAD01 أبو بكر")
    assert "HAD" not in out
    assert "حدثنا" in out and "أبو بكر" in out
    assert "حدثناأبو" not in out


def test_at_markers():
    """`@@`, `@QUR02`, `@HAD` are structural markers."""
    for src in ("قال @@ ثم", "قال @QUR02 ثم", "قال @HAD03 ثم", "قال @ ثم"):
        out = clean_body_v2(src)
        assert "@" not in out, src
        assert out.startswith("قال") and out.endswith("ثم"), (src, out)
        assert "قالثم" not in out


def test_inr_url():
    """`inr://` links were left by the Shamela exporter."""
    out = clean_body_v2('انظر inr://man-1234 في الكتاب')
    assert "inr://" not in out and has_no_latin(out)
    assert "انظر" in out and "في الكتاب" in out


def test_footnote_rule_and_anchor():
    """`¬______` is a rule; `(¬١)` is an anchor and keeps its number."""
    assert "¬" not in clean_body_v2("النص ¬______ الحاشية")
    out = clean_body_v2("النص (¬١) الحاشية")
    assert "(١)" in out and "¬" not in out


def test_equals_rule():
    out = clean_body_v2("النص ==== الحاشية")
    assert "=" not in out
    assert "النص" in out and "الحاشية" in out


def test_editorial_angle_brackets_survive():
    """`&lt; له &gt;` is an editorial supplement, not a tag."""
    out = clean_body_v2("قال &lt; له &gt; الرجل")
    assert "<" not in out and ">" not in out
    assert "له" in out
    assert "‹" in out and "›" in out


def test_doubled_entities_become_guillemets():
    out = clean_body_v2("قال &lt;&lt;النص&gt;&gt; هنا")
    assert "«" in out and "»" in out
    assert "&lt;" not in out and "&gt;" not in out


def test_unclosed_markdown_image():
    """A page break cut an image reference in half, leaving `![](`."""
    out = clean_body_v2("النص ![](")
    assert "![](" not in out
    assert out.strip() == "النص"
    assert "img" not in clean_body_v2("النص ![alt](img/p1.png) بعده")


def test_file_reference():
    out = clean_body_v2("انظر page001.htm وما بعده")
    assert ".htm" not in out and has_no_latin(out)
    assert "انظر" in out and "وما بعده" in out


def test_title_tags_are_untouched():
    """The heading tree depends on these ids; they pass through exactly."""
    src = '<title id=7 parent=3>باب الزهد</title> ثم قال'
    out = clean_body_v2(src)
    assert "<title id=7 parent=3>" in out
    assert "</title>" in out
    assert "باب الزهد" in out


def test_other_tags_are_removed_but_arabic_named_ones_are_not():
    assert "span" not in clean_body_v2('قال <span class="x">النص</span> هنا')
    assert "رمز" in clean_body_v2("قال <رمز> النص")


def test_br_becomes_a_line_break():
    out = clean_body_v2("سطر<br/>سطر آخر")
    assert "\n" in out and "br" not in out


JOINED = "«وقال -أيضًا-ابن جرير:»"


def test_v2_separates_words_a_dash_ran_together():
    out = clean_body_v2(JOINED)
    assert "أيضًا" in out
    assert "ابن" in out
    assert "أيضًاابن" not in out
    assert re.search(r"أيضًا\s+ابن", out), out


def test_markup_and_joining_dashes_together():
    out = clean_body_v2("حدثنا HAD01 أبو -بكر-الصديق ==== هنا")
    assert "HAD" not in out and "=" not in out
    assert re.search(r"بكر\s+الصديق", out)


def main() -> int:
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"  ok    {name}")
        except AssertionError as e:
            failed += 1
            print(f"  FAIL  {name}: {e}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"  ERROR {name}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed} passed, {failed} failed")
    return 1 if failed else 0


def test_stacked_marks_are_kept():
    """Shadda with its vowel is two marks on one letter. The cleaner before this one dropped the second."""
    for word in ("موفَّراً", "كُلٍّ", "شَرًّا", "الصَّالِحين", "قَدَّمْتُهُ", "هٰذا", "اللّٰه"):
        assert clean_body_v2("قال " + word + " ثم") == "قال " + word + " ثم", word


def test_stray_marks_are_removed():
    """A mark that follows no letter sits on nothing."""
    assert clean_body_v2("فأعفاه، َوَوَامَرهُ فيمن") == "فأعفاه، وَوَامَرهُ فيمن"
    assert clean_body_v2("[الأحقاف:٥] ٍ. ثم") == "[الأحقاف:٥] . ثم"
    assert clean_body_v2("َّقال") == "قال"
    assert clean_body_v2("(١)ُ قال") == "(١) قال"


def test_removing_a_stray_mark_joins_no_words():
    """A stray mark follows something that is not a letter, so whatever parted the words is still there."""
    words = lambda text: re.findall(r"[ء-ي]+", re.sub(r"[ً-ْ]", "", text))
    for text in ("سُبع ُبدنة", "الجمعة، َ وإن حضرها", "أول ِأنك يا رسول", "قال\nِثم جاء", "والسيوطي٣ّ. ويقول", "كلمة ّ كلمة", "كلمة(ُ)كلمة"):
        assert words(clean_body_v2(text)) == words(text), text
    assert clean_body_v2("كلمةُكلمة") == "كلمةُكلمة"       # on a letter: not stray, and never touched


def test_marks_on_a_carrier_are_kept():
    """Grammars write a mark on a tatweel or a dotted circle; a ligature and a zero-width joiner carry one too."""
    for text in ("الفتحة ـَ والضمة ـُ", "الكسرة \u25CCِ", "\uFDF2ُ أكبر", "مي\u200Cَ"):
        out = clean_body_v2(text)
        assert sum(1 for c in out if "\u064B" <= c <= "\u0652") == sum(1 for c in text if "\u064B" <= c <= "\u0652"), text


def test_openiti_verse_markup():
    """`%~%` parts the halves of a line of verse; a lone `%` opens or closes one."""
    from kashshaf_pipeline import openiti_verse
    out = clean_body_v2(openiti_verse("% وقابلها الريح في دنها %~% وصلى على دنها وارتسم %"))
    assert out == "وقابلها الريح في دنها * وصلى على دنها وارتسم", out
    assert "%" not in clean_body_v2(openiti_verse("أنفقوا % % 3\n% يشب حميا الكأس"))
    assert openiti_verse("نسبة ٥٠%% منه") == "نسبة ٥٠%% منه"


def test_table_tags_part_words():
    """A table cell ends a piece of text. Deleted outright, the tags ran two cells together."""
    out = clean_body_v2("دار إحياء التراث العربي</td></tr><tr><td>سنن أبي داود")
    assert "التراث العربي سنن أبي داود" in out, out
    assert clean_body_v2("كل<b>م</b>ة") == "كلمة"          # a tag inside a word still vanishes


def test_page_references_are_not_words():
    """OpenITI writes the print page into the text as <ج3/3> or <ص: 2>."""
    assert clean_body_v2("وإن كان <ج3/3> الرجل تاجرا") == "وإن كان الرجل تاجرا"
    assert clean_body_v2("الرحمن الرحيم <ص: 2> وصلى") == "الرحمن الرحيم وصلى"
    assert clean_body_v2("يكون <لا> ينبغي") == "يكون " + chr(0x2039) + "لا" + chr(0x203A) + " ينبغي"     # a word the editor restored stays, as a word


def test_long_pages_are_cut_and_lose_nothing():
    """A page of more than 3,000 words is cut into pages of about 300; the words and their order stay."""
    import page_guard
    words = lambda t: re.findall(r"[\u0621-\u064A]+", t)
    line = " ".join(["كلمة"] * 40)
    long_body = "\n".join([line] * 100) + "\n<title id=7 parent=0>باب في " + " ".join(["عنوان"] * 5) + "</title>\n" + " ".join(["حديث"] * 900)
    book = {"id": 1, "corpus": "x", "original_id": "1", "paginated": True, "parts": [{"part": "1", "pages": [
        {"page_id": "1", "page_number": "5", "body": "صفحة قصيرة"},
        {"page_id": "2", "page_number": "6", "body": long_body},
        {"page_id": "3", "page_number": "7", "body": "صفحة بعدها"}]}]}
    before = [w for p in book["parts"][0]["pages"] for w in words(p["body"])]
    row = page_guard.guard(book)
    pages = book["parts"][0]["pages"]
    assert [w for p in pages for w in words(p["body"])] == before
    assert max(page_guard.count_words(p["body"]) for p in pages) <= 2 * page_guard.PIECE
    ids = [int(p["page_id"]) for p in pages]
    assert ids == sorted(set(ids)) and ids[0] == 1
    assert all(p["page_number"] == "6" for p in pages[1:-1]) and pages[-1]["page_number"] == "7"
    assert sum(p["body"].count("<title") for p in pages) == 1 and all(p["body"].count("<title") == p["body"].count("</title>") for p in pages)
    assert row["paginated now"] == 0 and book["paginated"] is False      # the long page was most of the book
    short = {"id": 2, "corpus": "x", "original_id": "2", "paginated": True, "parts": [{"part": "1", "pages": [{"page_id": "1", "page_number": "1", "body": "قليل"}]}]}
    assert page_guard.guard(short) is None and short["paginated"] is True


def test_no_hash_and_no_unseen_character_is_left():
    """`#####ENDNOTES#` must not leave `#### #`; rules of `#` go; so do format controls, tabs and U+FFFD."""
    nl, tab = chr(10), chr(9)
    assert clean_body_v2("الشيوخ." + nl + "#####ENDNOTES#" + nl + "(١) أما بعد") == "الشيوخ." + nl + nl + "(١) أما بعد"      # the mark's own line is left empty
    assert "#" not in clean_body_v2("على شرط الشيخين." + nl + "##########" + nl + "قال #1279 # ما جاء # فيه")
    out = clean_body_v2("أول" + chr(0x206A) + "البيان" + chr(0xFFFD) * 2 + " بل" + tab + "كان" + chr(0x200F) + "يجب")
    assert out == "أول البيان بل كان يجب", repr(out)


def test_a_page_marker_inside_a_heading():
    """OpenITI puts the marker where the page turns, even inside a heading. The heading stays whole
    on the page it starts on; a paragraph that follows on the same line is not heading."""
    from kashshaf_pipeline import heading_and_markers, process_text
    assert heading_and_markers("باب في أسرار PageV01P033A الطب") == ("باب في أسرار الطب", [], ["PageV01P033A"])
    assert heading_and_markers("اليواقيت PageV01P039A # الياقوت ثلاثة") == ("اليواقيت", [], ["PageV01P039A", "# الياقوت ثلاثة"])
    assert heading_and_markers("PageV01P010 باب كذا") == ("باب كذا", ["PageV01P010"], [])
    nl = chr(10)
    out = process_text("#META#Header#End#" + nl + "### | باب في أسرار PageV01P033A الطب" + nl + "# يا إسكندر")
    assert out.split(nl)[0] == "<title id=1 parent=0>باب في أسرار الطب</title>", out
    assert "</title>" not in out.split("V01P033")[1]


def test_openiti_labels_and_bracketed_notes():
    from kashshaf_pipeline import openiti_verse
    assert clean_body_v2(openiti_verse("<title id=1 parent=0>PARATEXT|</title> وله أيضا")) == "<title id=1 parent=0> </title> وله أيضا" or \
        "PARATEXT" not in clean_body_v2(openiti_verse("<title id=1 parent=0>PARATEXT|</title> وله أيضا"))
    assert "aphorism" not in clean_body_v2("قال أبقراط [aphorism 339: VII 13] إذا كان")


def test_what_is_beside_a_page_goes_with_its_first_piece():
    """A cut page's contents-only entries and footnote stay with the first piece."""
    import page_guard
    nl = chr(10)
    book = {"id": 1, "corpus": "x", "original_id": "1", "paginated": True, "parts": [{"part": "1", "pages": [
        {"page_id": "1", "page_number": "5", "body": nl.join([" ".join(["كلمة"] * 40)] * 100), "footnote": "حاشية",
         "toc_only": [{"id": 9, "parent": 0, "title": "كتاب العلم"}]}]}]}
    page_guard.guard(book)
    pages = book["parts"][0]["pages"]
    assert len(pages) > 5 and "toc_only" in pages[0] and "footnote" in pages[0]
    assert all("toc_only" not in p and "footnote" not in p for p in pages[1:])


def test_heading_depth_is_the_number_of_bars():
    """A text may begin at two bars, or skip from one to three. A heading's parent is the nearest
    earlier heading with fewer bars; headings with the same number are siblings."""
    from kashshaf_pipeline import process_text
    nl = chr(10)
    def tree(lines):
        out = process_text("#META#Header#End#" + nl + nl.join(lines))
        return [(int(a), int(b)) for a, b in re.findall(r"<title id=(\d+) parent=(\d+)>", out)]
    assert tree(["### || الباب الأول", "### ||| في الزهد", "### ||| وصية", "### || الباب الثاني", "### || الباب الثالث", "### ||| في فضل النبي"]) ==         [(1, 0), (2, 1), (3, 1), (4, 0), (5, 0), (6, 5)]
    assert tree(["### | كتاب", "### ||| فصل", "### ||| فصل آخر", "### | كتاب ثان", "### || باب"]) == [(1, 0), (2, 1), (3, 1), (4, 0), (5, 4)]
    assert tree(["### | كتاب", "### || باب", "### ||| فصل", "### || باب ثان"]) == [(1, 0), (2, 1), (3, 2), (4, 1)]


def test_words_an_editor_restored_are_kept():
    """`<لا>` is a word the editor supplied. In angle brackets the tagger and the reader both drop it."""
    out = clean_body_v2("وضح لنا انه <لا> ينبغى ان يكون")
    assert out == "وضح لنا انه " + chr(0x2039) + "لا" + chr(0x203A) + " ينبغى ان يكون", out
    assert "<" not in clean_body_v2("قال <هات ويحك ما شككت فيه> قال وأجد")
    assert clean_body_v2("<title id=3 parent=1>باب</title>") == "<title id=3 parent=1>باب</title>"


def test_a_heading_tag_does_not_join_two_words():
    """The tagger parts words at a tag; the reader deletes the tag. A space keeps them agreeing."""
    out = clean_body_v2("وهذا حين نبدأ ب<title id=27 parent=0>الشوارد </title>ثم نذكر")
    assert out == "وهذا حين نبدأ ب <title id=27 parent=0>الشوارد </title> ثم نذكر", out
    two = clean_body_v2("ن <title id=1 parent=0>ش</title><title id=2 parent=0>ر</title> محمد")
    assert re.sub(r"<[^>]*>", "", two).split() == ["ن", "ش", "ر", "محمد"], two
    plain = re.sub(r"<[^>]*>", "", out)
    assert plain.split() == ["وهذا", "حين", "نبدأ", "ب", "الشوارد", "ثم", "نذكر"]
    assert clean_body_v2("قال\n<title id=1 parent=0>باب</title>\nثم".replace("\\n", chr(10))) .count(" <title") == 0


def test_no_angle_bracket_is_left_but_a_heading_s():
    """Doubled brackets, a gap written `<...>`, a stray `<`: none may stay, and a second pass changes nothing."""
    lo, hi = chr(0x2039), chr(0x203A)
    for text, want in (("قال <<كان>> ثم", "قال " + lo + "كان" + hi + " ثم"), ("سقط <...> من الأصل", "سقط " + lo + "..." + hi + " من الأصل"),
                       ("العلم <❊> النظر", "العلم " + lo + "❊" + hi + " النظر"), ("أ < ب", "أ " + lo + " ب")):
        out = clean_body_v2(text)
        assert out == want, (text, out)
        assert clean_body_v2(out) == out
    assert clean_body_v2("<title id=1 parent=0>باب <لا> كذا</title>") == "<title id=1 parent=0>باب " + lo + "لا" + hi + " كذا</title>"


if __name__ == "__main__":
    sys.exit(main())
