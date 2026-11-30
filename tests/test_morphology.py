#!/usr/bin/env python3
"""The rules in scripts/morphology.py and the word boundaries of process_batch.py.

No model and no database are loaded: analyses are written out by hand in the
shape Camel Morph MSA and BERT give them.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import morphology as m  # noqa: E402
import process_batch as pb  # noqa: E402

PATCHES = m.load_root_patches()
TABLES = m.Tables(patches=PATCHES)


def words(body: str) -> list:
    return pb.tokenize_arabic(pb.preprocess_for_camel(body))


# ---- word boundaries ---------------------------------------------------
def test_punctuation_between_words_separates_them():
    """The cases found in the corpus: each was one token before."""
    assert words('قوله:"فعظوهن') == ["قوله", "فعظوهن"]
    assert words("الله:يذكرني عبدي،وإذا") == ["الله", "يذكرني", "عبدي", "واذا"]
    assert words("ذلك.وأن") == ["ذلك", "وان"]
    assert words('خيرًا".[حكم') == ["خيرا", "حكم"]


def test_digits_latin_and_tags_separate_words():
    assert words("القاهرة-ق٢أ-قرأت") == ["القاهرة", "ق", "ا", "قرات"]
    assert words("قالHADحدثنا") == ["قال", "حدثنا"]
    assert words("<title>باب</title>قال") == ["باب", "قال"]
    assert words("سنة123هجرية") == ["سنة", "هجرية"]


def test_diacritics_do_not_separate():
    assert words("جَعْفَرٌ قَالَ") == ["جعفر", "قال"]


def test_line_breaks_survive_preprocessing():
    assert pb.preprocess_for_camel("قال:\nحدثنا").count("\n") == 1


def test_spaces_are_collapsed():
    assert "  " not in pb.preprocess_for_camel('قال : " ( حدثنا')


# ---- lemma -------------------------------------------------------------
def test_alef_wasla_is_kept_as_alef():
    assert m.lemma_of("ٱِسْم") == "اسم"
    assert m.lemma_of("ٱِسْتِئْجَار") == "استئجار"
    assert m.lemma_of("هَٰذَا") == "هذا"
    assert m.lemma_of("قَال") == "قال"


# ---- roots -------------------------------------------------------------
def test_a_line_of_tatweel_is_not_a_word():
    assert words("قال ـــــــــ حدثنا ـ") == ["قال", "حدثنا"]
    assert words("ــــ") == []
    assert words("اهـ كتـاب ـه") == ["اهـ", "كتـاب", "ـه"]


def test_only_radicals_are_roots():
    assert m.is_root("ق.و.ل") and m.is_root("ط.م.أ.ن")
    for not_a_root in ("NTWS", "O", "ق.#.ل", "خفّ", "ثلث", "", None):
        assert not m.is_root(not_a_root)


def test_function_words_have_no_root():
    assert m.root_of({"lex": "ذَٰلِكَ", "pos": "pron_dem", "root": "ذ.و.ي"}, PATCHES) is None
    assert m.root_of({"lex": "فِي", "pos": "prep", "root": "NTWS"}, PATCHES) is None
    assert m.root_of({"lex": "إِنَّ", "pos": "verb_pseudo", "root": "NTWS"}, PATCHES) is None


def test_content_words_keep_their_root():
    assert m.root_of({"lex": "قَال", "pos": "verb", "root": "ق.و.ل"}, PATCHES) == "ق.و.ل"
    assert m.root_of({"lex": "عَلِيّ", "pos": "noun_prop", "root": "ع.ل.و"}, PATCHES) == "ع.ل.و"
    assert m.root_of({"lex": "يزيد", "pos": "noun_prop", "root": "NTWS"}, PATCHES) is None


def test_root_patch_applies_only_to_the_root_it_names():
    assert m.root_of({"lex": "يَد", "pos": "noun", "root": "أ.ي.د"}, PATCHES) == "ي.د.ي"
    assert m.root_of({"lex": "مَع", "pos": "noun", "root": "م.ع.ي"}, PATCHES) is None
    # the database has since been corrected: the patch stands aside
    assert m.root_of({"lex": "يَد", "pos": "noun", "root": "ي.د.و"}, PATCHES) == "ي.د.و"


# ---- features and clitics ----------------------------------------------
def test_features_use_the_words_own_number():
    rijal = {"stt": "i", "num": "p", "gen": "m", "form_num": "s", "form_gen": "m", "cas": "u"}
    assert m.extract_features(rijal) == ["INDEF", "PL", "MASC"]


def test_first_person_verb_has_no_gender():
    assert m.extract_features({"stt": "na", "num": "s", "gen": "u", "cas": "na"}) == ["SG"]


def test_features_of_a_bert_prediction():
    assert m.extract_features({"stt": "d", "form_num": "s", "form_gen": "f", "cas": "g"}) == ["DEF", "SG", "FEM", "GEN"]


def test_clitics_of_camel_morph_are_all_kept():
    a = {"prc0": "Al_det", "prc1": "bi_prep", "prc1.5": "0", "prc2": "fa_conn", "prc3": ">a_ques",
         "enc0": "3ms_poss", "enc1": "0", "enc2": "na"}
    got = m.extract_clitics(a)
    assert [c["type"] for c in got] == ["Al_det", "bi_prep", "fa_conn", ">a_ques", "3ms_poss"]
    assert [c["display"] for c in got] == ["الـ", "بـ", "فـ", "أ", "ـه"]


def test_unknown_clitic_is_kept_under_its_name():
    assert m.extract_clitics({"prc1": "new_thing"}) == [{"type": "new_thing", "display": "new_thing"}]


def test_object_and_possessive_pronouns_display_alike():
    for value in ("3fs_pron", "3fs_poss", "3fs_dobj"):
        assert m.extract_clitics({"enc0": value})[0]["display"] == "ـها"
    assert m.extract_clitics({"enc0": "1s_dobj"})[0]["display"] == "ـني"


# ---- spelling retry ----------------------------------------------------
def test_spelling_variants():
    cases = {"جايز": "جائز", "حقايق": "حقائق", "وستماية": "وستمائة", "الشئ": "الشيء", "لمجيئ": "لمجيء",
             "يبديء": "يبدئ", "جاءوا": "جاؤوا", "تشاءون": "تشاؤون", "يقراون": "يقرؤون", "اخطاوا": "اخطؤوا",
             "مستهزؤن": "مستهزئون", "رؤسهم": "رؤوسهم", "وهاهنا": "وههنا", "ثلثمائة": "ثلاثمائة"}
    for written, modern in cases.items():
        assert modern in m.spelling_variants(written), written


def test_ordinary_words_have_no_variants():
    for word in ("قال", "كتاب", "محذوف", "التثويب", "الوضين"):
        assert m.spelling_variants(word) == []


class FakeAnalyzer:
    def __init__(self, lexicon):
        self.lexicon, self.asked = lexicon, []

    def analyze(self, word):
        self.asked.append(word)
        return self.lexicon.get(word, [])


def test_analyzer_answers_from_the_lexicon_first():
    inner = FakeAnalyzer({"قال": [{"lex": "قَال", "source": "lex"}]})
    assert m.LexiconAnalyzer(inner).analyze("قال") == [{"lex": "قَال", "source": "lex"}]
    assert inner.asked == ["قال"]


def test_analyzer_retries_a_classical_spelling():
    inner = FakeAnalyzer({"شيء": [{"lex": "شَيْء", "source": "lex"}]})
    assert m.LexiconAnalyzer(inner).analyze("شئ") == [{"lex": "شَيْء", "source": "lex"}]


def test_analyzer_returns_nothing_rather_than_a_guess():
    inner = FakeAnalyzer({"وكيع": [{"lex": "وكيع", "source": "backoff"}]})
    assert m.LexiconAnalyzer(inner).analyze("وكيع") == []


def test_analyzer_does_not_respell_a_word_with_an_override():
    inner = FakeAnalyzer({"شيء": [{"lex": "شَيْء", "source": "lex"}]})
    assert m.LexiconAnalyzer(inner, keep_unanalysed={"شئ"}).analyze("شئ") == []


# ---- the stored token --------------------------------------------------
QAL = {"lex": "قَال", "root": "ق.و.ل", "pos": "verb", "source": "lex", "stt": "na", "num": "s", "gen": "m",
       "cas": "na", "prc0": "0", "prc1": "0", "prc2": "fa_conj", "prc3": "0", "enc0": "0"}
PREDICTION = {"pos": "noun", "stt": "d", "cas": "n", "form_gen": "m", "form_num": "s",
              "prc0": "Al_det", "prc2": "wa_conj", "lex": "والمحذوف", "diac": "والمحذوف"}


def test_token_from_the_database():
    token = m.token_from("فقال", QAL, {}, TABLES)
    assert token == {"surface": "فقال", "lemma": "قال", "root": "ق.و.ل", "pos": "verb",
                     "features": ["SG", "MASC"], "clitics": [{"type": "fa_conj", "display": "فـ"}]}


def test_guess_keeps_the_surface_and_berts_tags():
    token = m.token_from("والمحذوف", PREDICTION, {}, TABLES)
    assert token["lemma"] == "والمحذوف" and token["root"] is None
    assert token["pos"] == "noun" and token["features"] == ["DEF", "SG", "MASC", "NOM"]
    assert token["clitics"] == [] and token["src"] == "guess"


def test_override_replaces_a_guess_only():
    override = {"lex": "حَدَّثَنَا", "root": "ح.د.ث", "pos": "verb", "source": "override", "enc0": "1p_dobj"}
    token = m.token_from("ثنا", {"pos": "noun_prop", "lex": "ثنا", "diac": "ثنا"}, {"ثنا": override}, TABLES)
    assert (token["lemma"], token["root"], token["pos"], token["src"]) == ("حدثنا", "ح.د.ث", "verb", "override")
    assert m.token_from("فقال", QAL, {"فقال": override}, TABLES)["lemma"] == "قال"


def test_override_written_for_the_old_database_loses_its_root():
    old = {"lex": "قِيل", "root": "ق.#.ل", "pos": "noun"}
    assert m.token_from("قيل", {"pos": "noun"}, {"قيل": old}, TABLES)["root"] is None


def test_word_with_no_analysis_at_all():
    token = m.token_from("كذا", None, {}, TABLES)
    assert (token["lemma"], token["root"], token["pos"], token["src"]) == ("كذا", None, "UNK", "guess")


# ---- the supplement and the name list ----------------------------------
LISTS = m.Tables(
    supplement={"محذوف": ("محذوف", "ح.ذ.ف", "adj", "derived"),
                "استصحاب": ("استصحاب", "ص.ح.ب", "noun", "supplement"),
                "يتحادر": ("تحادر", "ح.د.ر", "verb", "supplement")},
    names={"وكيع": "وكيع", "الطحاوي": "الطحاوي", "اسيد": "أسيد"},
    patches=PATCHES,
)
NOUN = {"pos": "noun", "features": ["DEF", "SG", "MASC", "NOM"]}
VERB = {"pos": "verb", "features": ["SG", "MASC"]}


def unknown(word, pred=NOUN, overrides=None):
    return m.resolve_unknown(word, pred, overrides or {}, LISTS)


def types(token):
    return [c["type"] for c in token["clitics"]]


def test_whole_word_is_tried_before_any_clitic_is_removed():
    assert m.splits("وكيع", ())[0] == ("وكيع", (), "")
    assert ("كيع", ("wa_conj",), "") in m.splits("وكيع", ())


def test_supplement_word_with_its_clitics():
    token = unknown("وبالمحذوف")
    assert (token["lemma"], token["root"], token["pos"], token["src"]) == ("محذوف", "ح.ذ.ف", "adj", "derived")
    assert types(token) == ["Al_det", "bi_prep", "wa_conj"]
    assert token["features"] == NOUN["features"] and token["pred"] == NOUN


def test_supplement_word_with_a_pronoun():
    token = unknown("واستصحابه")
    assert (token["lemma"], token["src"]) == ("استصحاب", "supplement")
    assert types(token) == ["wa_conj", "3ms_poss"]
    assert types(unknown("يتحادرها", VERB)) == ["3fs_dobj"]


def test_lil_is_li_and_al():
    assert types(unknown("للمحذوف")) == ["Al_det", "li_prep"]


def test_name_whole_then_without_proclitics():
    assert (unknown("وكيع")["lemma"], unknown("وكيع")["clitics"]) == ("وكيع", [])
    token = unknown("ووكيع")
    assert (token["lemma"], token["root"], token["pos"], token["src"]) == ("وكيع", None, "noun_prop", "name")
    assert types(token) == ["wa_conj"]
    assert unknown("والطحاوي")["lemma"] == "الطحاوي" and types(unknown("والطحاوي")) == ["wa_conj"]


def test_name_listed_with_its_article():
    token = unknown("وللطحاوي")
    assert token["lemma"] == "الطحاوي" and types(token) == ["li_prep", "wa_conj"]


def test_schema_version_follows_the_tables():
    import sqlite3
    import build_sqlite_tokens as b
    conn = sqlite3.connect(":memory:")
    conn.executescript(b.CORPUS_SCHEMA)
    assert b.corpus_schema_version(conn) == 3
    conn.executescript(b.TRIPLES_SCHEMA)
    conn.execute("ALTER TABLE token_definitions ADD COLUMN triple_id INTEGER")
    assert b.corpus_schema_version(conn) == 5
    old = sqlite3.connect(":memory:")
    old.executescript("CREATE TABLE triples (id INTEGER); CREATE TABLE token_definitions (id INTEGER, triple_id INTEGER);")
    assert b.corpus_schema_version(old) == 4


def test_name_in_the_accusative_and_with_its_stored_spelling():
    assert unknown("وكيعا")["lemma"] == "وكيع"
    assert unknown("اسيد")["lemma"] == "أسيد"


def test_a_word_bert_tags_as_a_verb_is_not_a_name():
    assert unknown("وكيع", VERB)["src"] == "guess"


def test_a_name_takes_no_pronoun():
    assert unknown("وكيعه")["src"] == "guess"


def test_override_comes_before_the_lists():
    override = {"lex": "وَكِيع", "root": "و.ك.ع", "pos": "noun"}
    token = unknown("وكيع", NOUN, {"وكيع": override})
    assert (token["src"], token["root"], token["pred"]) == ("override", "و.ك.ع", NOUN)


def test_unlisted_word_stays_a_guess_with_its_prediction():
    token = unknown("قذعمل")
    assert (token["lemma"], token["root"], token["pos"], token["src"], token["pred"]) == ("قذعمل", None, "noun", "guess", NOUN)


def test_resolving_twice_gives_the_same_token():
    first = unknown("وبالمحذوف")
    assert m.resolve_unknown(first["surface"], first["pred"], {}, LISTS) == first


def test_supplement_file(tmp_path=None):
    import tempfile
    folder = Path(tmp_path or tempfile.mkdtemp())
    good = folder / "s.tsv"
    good.write_text("# comment\nمحذوف\tمحذوف\tح.ذ.ف\tadj\tderived\nهاهنا\tههنا\t\tadv\tsupplement\n", encoding="utf-8")
    table = m.load_supplement(good)
    assert table["محذوف"] == ("محذوف", "ح.ذ.ف", "adj", "derived") and table["هاهنا"][1] is None
    for bad in ("محذوف\tمحذوف\tح.#.ف\tadj\tderived\n", "محذوف\tمحذوف\tح.ذ.ف\tadj\tguess\n", "محذوف\t\tح.ذ.ف\tadj\tderived\n"):
        f = folder / "bad.tsv"
        f.write_text(bad, encoding="utf-8")
        try:
            m.load_supplement(f)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_names_file(tmp_path=None):
    import tempfile
    f = Path(tmp_path or tempfile.mkdtemp()) / "n.tsv"
    f.write_text("# names\nوكيع\nأسيد\tأسيد\n", encoding="utf-8")
    assert m.load_names(f) == {"وكيع": "وكيع", "اسيد": "أسيد"}


def test_missing_list_files_are_empty():
    assert m.load_supplement(Path("no-such-file.tsv")) == {} and m.load_names(Path("no-such-file.tsv")) == {}


# ---- applying the lists to tagged pages --------------------------------
def test_apply_lists_resolves_guesses_and_leaves_the_rest():
    import apply_lists
    from collections import Counter
    page = {"lemma_text": "قال والمحذوف وكيع", "root_text": "ق.و.ل", "tokens": [
        {"idx": 0, "surface": "قال", "lemma": "قال", "root": "ق.و.ل", "pos": "verb", "features": ["SG", "MASC"], "clitics": []},
        {"idx": 1, "surface": "والمحذوف", "lemma": "والمحذوف", "root": None, "pos": "noun",
         "features": NOUN["features"], "clitics": [], "src": "guess", "pred": NOUN},
        {"idx": 2, "surface": "وكيع", "lemma": "وكيع", "root": None, "pos": "noun",
         "features": NOUN["features"], "clitics": [], "src": "guess"}]}
    before, after = Counter(), Counter()
    assert apply_lists.resolve_page(page, {}, LISTS, before, after) is True
    assert before == {"guess": 2} and after == {"derived": 1, "name": 1}
    assert page["tokens"][0] == {"idx": 0, "surface": "قال", "lemma": "قال", "root": "ق.و.ل", "pos": "verb",
                                 "features": ["SG", "MASC"], "clitics": []}
    assert (page["tokens"][1]["idx"], page["tokens"][1]["lemma"], page["tokens"][1]["root"]) == (1, "محذوف", "ح.ذ.ف")
    assert page["tokens"][2]["pos"] == "noun_prop" and page["tokens"][2]["pred"]["pos"] == "noun"
    assert page["lemma_text"] == "قال محذوف وكيع" and page["root_text"] == "ق.و.ل ح.ذ.ف"
    assert apply_lists.resolve_page(page, {}, LISTS, Counter(), Counter()) is False


def test_apply_lists_follows_a_removed_row():
    import apply_lists
    from collections import Counter
    page = {"tokens": [{"idx": 0, "surface": "قذعمل", "lemma": "قذعمل", "root": "ق.ذ.ع", "pos": "noun", "features": [],
                        "clitics": [], "src": "supplement", "pred": {"pos": "noun", "features": []}}]}
    apply_lists.resolve_page(page, {}, LISTS, Counter(), Counter())
    assert (page["tokens"][0]["src"], page["tokens"][0]["root"]) == ("guess", None)


def test_every_source_has_an_id_in_corpus_db():
    import build_sqlite_tokens as b
    assert set(b.SOURCES) == {None, "override", "guess", "name", "rule", "respelt", "clitic", *m.SUPPLEMENT_SOURCES}
    assert sorted(b.SOURCES.values()) == sorted(b.SOURCE_NAMES)


# ---- rebuilding a canonical file ----------------------------------------
def test_canonical_from_processed_keeps_part_positions(tmp_path=None):
    import json
    import tempfile
    import canonical_from_processed as c
    f = Path(tmp_path or tempfile.mkdtemp()) / "7.jsonl"
    pages = [{"id": 7, "part_index": 0, "page_id": 1, "part_label": "1", "page_number": "3", "body": "قال <b>ف</b>"},
             {"id": 7, "part_index": 2, "page_id": 5, "part_label": "3", "page_number": "", "body": "ثم\nقال"}]
    f.write_text("\n".join(json.dumps(p, ensure_ascii=False) for p in pages) + "\n", encoding="utf-8")
    book = c.rebuild(f, {"id": 7, "corpus": "openiti", "original_id": "0001X.Y.Z-ara1", "title": "t"})
    assert [len(p["pages"]) for p in book["parts"]] == [1, 0, 1]
    assert book["parts"][2] == {"part": "3", "pages": [{"page_id": "5", "page_number": "", "body": "ثم\nقال", "footnote": ""}]}
    assert c.check(book, f) == 2


# ---------------------------------------------------------------------
# Readings fixed by rule
# ---------------------------------------------------------------------
class _Fixed:
    def __init__(self, table):
        self.table = table

    def analyze(self, word):
        return list(self.table.get(word, []))


ABI = [{"lex": "أَب", "pos": "noun", "source": "lex"}, {"lex": "أَبِي", "pos": "noun_prop", "source": "lex"},
       {"lex": "أَبَى", "pos": "verb", "source": "lex"}]


def test_readings_file_loads_and_covers_clitic_forms():
    readings, context = m.load_readings()
    for form in ("ابي", "وابي", "لابي", "ولابي", "بابي"):
        assert ("أَب", "noun") in readings[form] and form in context
    assert "الابي" not in readings


def test_listed_readings_are_the_only_ones_offered():
    readings, _ = m.load_readings()
    analyzer = m.LexiconAnalyzer(_Fixed({"ابي": ABI, "قال": ABI}), readings=readings)
    assert [a["pos"] for a in analyzer.analyze("ابي")] == ["noun", "verb"]
    assert len(analyzer.analyze("قال")) == 3


def test_a_word_with_none_of_its_listed_readings_keeps_what_it_has():
    readings, _ = m.load_readings()
    only = [{"lex": "أَبِي", "pos": "noun_prop", "source": "lex"}]
    assert m.LexiconAnalyzer(_Fixed({"ابي": only}), readings=readings).analyze("ابي") == only


def test_context_rule_makes_the_name_before_bin():
    tables = m.Tables(None, None, None, *m.load_readings())
    father = {"surface": "ولابي", "lemma": "أب", "root": "أ.ب.و", "pos": "noun",
              "features": ["CNST", "SG", "MASC", "GEN"], "clitics": []}
    assert m.apply_context(father, "هريرة", tables) is father
    assert m.apply_context(father, None, tables) is father
    name = m.apply_context(father, "بن", tables)
    assert (name["lemma"], name["root"], name["pos"], name["src"]) == ("أبي", None, "noun_prop", "rule")
    assert name["features"] == ["DEF", "SG", "MASC", "GEN"]
    assert [c["type"] for c in name["clitics"]] == ["li_prep", "wa_conj"]
    assert m.apply_context({**father, "surface": "ابيه"}, "بن", tables)["pos"] == "noun"


def test_supplement_row_without_pos_takes_the_taggers():
    tables = m.Tables(supplement={"تجويز": ("تجويز", "ج.و.ز", "", "derived")}, names={"مخزوم": "مخزوم"})
    assert m.resolve_unknown("تجويز", {"pos": "adj", "features": []}, {}, tables)["pos"] == "adj"
    assert m.resolve_unknown("تجويز", {"pos": "noun_prop", "features": []}, {}, tables)["pos"] == "noun"
    token = m.resolve_unknown("تجويزا", NOUN, {}, tables)
    assert (token["lemma"], token["root"], token["clitics"]) == ("تجويز", "ج.و.ز", [])


def test_a_hand_row_without_pos_is_a_noun_or_an_adjective():
    tables = m.Tables(supplement={"جؤذر": ("جؤذر", "ج.أ.ذ.ر", "", "supplement"),
                                  "يتعاطا": ("تعاطى", "ع.ط.و", "", "derived")})
    assert m.resolve_unknown("جؤذر", {"pos": "adj", "features": []}, {}, tables)["pos"] == "adj"
    assert m.resolve_unknown("جؤذر", {"pos": "verb", "features": []}, {}, tables)["pos"] == "noun"
    assert m.resolve_unknown("جؤذر", {"pos": "adv", "features": []}, {}, tables)["pos"] == "noun"
    assert m.resolve_unknown("يتعاطا", {"pos": "verb", "features": []}, {}, tables)["pos"] == "verb"    # derived


def test_generated_names_that_are_another_row_with_something_in_front_are_left_out():
    import grow_lists as g
    count = {"البلقيني": 900, "لقيني": 40, "للعيص": 30, "عيص": 500, "برسباي": 300, "رسباي": 2,
             "كمراسيل": 70, "مراسيل": 9000, "كيخسر": 10, "يخسر": 400}.get
    names = {n: n for n in "المنكدر منكدر للعيص عيص بلقيني لقيني برسباي رسباي كمراسيل كيخسر القالي قالي".split()}
    supplement = {"مراسيل": ("مراسيل", "ر.س.ل", "", "derived"), "يخسر": ("خسر", "خ.س.ر", "", "derived")}
    dropped = g.prefixed_names(names, {"القالي"}, supplement, lambda w: count(w, 0))
    assert dropped == {"المنكدر": "منكدر", "للعيص": "عيص", "كمراسيل": "مراسيل"}


def test_a_root_only_the_root_file_has():
    import grow_lists as g
    known = {"ك.ت.ب"}
    assert g.file_only_root("ذمول", {"ذ.م.ل"}, known) == "ذ.م.ل"
    assert g.file_only_root("ذمول", {"ذ.م.ل", "ذ.و.ل"}, known) is None      # several roots: none is chosen
    assert g.file_only_root("مكتوب", {"ك.ت.ب"}, known) is None              # the database has it: a derived row
    assert g.file_only_root("الفئ", {"ل.ف.أ"}, known) is None               # the ل is the article's
    assert g.file_only_root("هاذا", {"ه.ذ.ذ"}, known) is None               # listed as wrong
    tables = m.Tables(supplement={"ذمول": ("ذمول", "ذ.م.ل", "", "unattested")})
    token = m.resolve_unknown("وذمول", {"pos": "verb", "features": []}, {}, tables)
    assert (token["src"], token["root"], token["pos"]) == ("unattested", "ذ.م.ل", "verb")
    # such a row answers only when nothing else does: not before a shorter reading that a hand row has
    tables = m.Tables(supplement={"ينهان": ("ينهان", "ن.ه.أ", "", "unattested"),
                                  "ينها": ("نهى", "ن.ه.ي", "verb", "supplement")})
    assert m.resolve_unknown("ينهانا", {"pos": "verb", "features": []}, {}, tables)["lemma"] == "نهى"
    assert m.resolve_unknown("ينهان", {"pos": "verb", "features": []}, {}, tables)["src"] == "unattested"


def test_a_word_with_the_article_takes_no_pronoun():
    tables = m.Tables(supplement={"مخزوم": ("مخزوم", "خ.ز.م", "", "derived")})
    assert m.resolve_unknown("المخزومي", NOUN, {}, tables)["src"] == "guess"
    assert m.resolve_unknown("مخزومي", NOUN, {}, tables)["clitics"][-1]["type"] == "1s_poss"


def test_a_row_listed_with_its_article_takes_no_pronoun():
    tables = m.Tables(supplement={"القال": ("قال", "ق.و.ل", "", "supplement"),
                                  "التماس": ("التماس", "ل.م.س", "", "supplement")})
    assert m.resolve_unknown("والقال", NOUN, {}, tables)["lemma"] == "قال"
    assert m.resolve_unknown("القالي", NOUN, {}, tables)["src"] == "guess"
    assert m.resolve_unknown("التماسه", NOUN, {}, tables)["lemma"] == "التماس"     # ال is part of this word


def test_a_name_listed_whole_comes_before_a_stripped_supplement_word():
    tables = m.Tables(supplement={"كيع": ("كيع", "ك.و.ع", "", "derived")}, names={"وكيع": "وكيع"})
    assert m.resolve_unknown("وكيع", NOUN, {}, tables)["src"] == "name"
    assert m.resolve_unknown("فوكيع", NOUN, {}, tables)["src"] == "name"


# ---------------------------------------------------------------------
# Filling the lists from the survey
# ---------------------------------------------------------------------
def _survey(words, roots, known):
    import grow_lists as g
    survey = g.Survey({w: (*row, "none") for w, row in words.items()}, roots, known, analyzer=None)
    survey.find_names()
    survey.find_nisbas()
    survey.find_derived()
    return survey


def test_root_letters_must_be_in_the_word_in_order():
    import grow_lists as g
    assert g.letters_in_order("ح.ذ.ف", "محذوف") and g.letters_in_order("د.ل.ل", "مستدل")
    assert g.letters_in_order("ن.ج.و", "استنجاء") and not g.letters_in_order("ب.ر.س", "سرب")


def test_survey_sorts_names_nisbas_and_words_with_a_root():
    words = {                    # count, after بن, after ابو, after حدثنا, before بن, noun_prop, verb
        "قتيبة": (100, 60, 0, 30, 5, 100, 0), "وقتيبة": (10, 5, 0, 0, 0, 10, 0),
        "الطحاوي": (50, 0, 0, 2, 0, 50, 0), "والطحاوي": (5, 0, 0, 0, 0, 5, 0),
        "المستوفي": (9, 0, 0, 0, 0, 9, 0),
        "المحذوف": (40, 0, 0, 0, 0, 40, 0), "محذوف": (80, 0, 0, 0, 0, 80, 0), "محذوفا": (7, 0, 0, 0, 0, 7, 0),
        "بيبرس": (30, 1, 0, 0, 0, 30, 0), "دارد": (20, 0, 0, 0, 0, 20, 0),
    }
    roots = {"قتيبة": {"ق.ت.ب"}, "محذوف": {"ح.ذ.ف"}, "محذوفا": {"ح.ذ.ف"}, "مستوفي": {"و.ف.ي"},
             "يبرس": {"ب.ر.س"}, "دارد": {"د.ر.د"}}
    survey = _survey(words, roots, {"ق.ت.ب", "ح.ذ.ف", "و.ف.ي", "ب.ر.س", "د.ر.د"})
    assert survey.names == {"قتيبة": "position", "طحاوي": "nisba"}
    assert survey.derived == {"محذوف": ("محذوف", "ح.ذ.ف"), "مستوفي": ("مستوفي", "و.ف.ي")}


def test_rows_written_by_hand_survive_a_rewrite(tmp_path):
    import grow_lists as g
    path = tmp_path / "names.tsv"
    path.write_text("# header\nاصبهان\n" + g.MARKER + "\nقديم\n", encoding="utf-8")
    assert g.kept_forms(path) == {"اصبهان"}
    g.write_list(path, [("قتيبة",), ("وكيع",)])
    assert path.read_text(encoding="utf-8").splitlines() == ["# header", "اصبهان", g.MARKER, "قتيبة", "وكيع"]


def test_keeping_the_supplement_keeps_its_words_out_of_the_names():
    # المستوفي ends in ي and takes the article, as a nisba does; the supplement has it.
    words = {"المستوفي": (9, 0, 0, 0, 0, 9, 0), "الطحاوي": (50, 0, 0, 2, 0, 50, 0)}
    import grow_lists as g
    survey = g.Survey({w: (*row, "none") for w, row in words.items()}, {}, set(), analyzer=None)
    survey.derived["مستوفي"] = ("مستوفي", "و.ف.ي")
    survey.find_names()
    survey.find_nisbas()
    assert survey.names == {"طحاوي": "nisba"}


# ---------------------------------------------------------------------
# Roots from patterns
# ---------------------------------------------------------------------
def _patterns():
    from pattern_roots import PatternAnalyzer
    return PatternAnalyzer({"ح.ذ.ف", "ح.ب.ب", "ص.ح.ب", "ع.ك.ف", "ض.ر.ب", "د.ل.ل", "س.د.ل", "ق.و.م", "ق.ي.م",
                            "ع.ي.ن", "ع.و.ن", "ن.ج.س", "ش.ق.ص", "ر.ض.ع", "ث.ف.ر", "و.ص.ف", "أ.م.م"},
                           attested=lambda word: word == "نجاسة")


def test_a_template_gives_the_root_and_the_lemma():
    a = _patterns()
    assert a.root("محذوف")[:3] == ("ح.ذ.ف", "محذوف", "noun")
    assert a.root("استحباب").root == "ح.ب.ب" and a.root("استصحاب").root == "ص.ح.ب"
    assert a.root("اعتكاف").root == "ع.ك.ف" and a.root("اضطراب").root == "ض.ر.ب"
    assert a.root("نجاسات")[:2] == ("ن.ج.س", "نجاسة")
    assert a.root("ارتضعت")[:3] == ("ر.ض.ع", "ارتضع", "verb")
    assert a.root("تستثفر")[:3] == ("ث.ف.ر", "استثفر", "verb")
    assert a.root("ماموم").root == "أ.م.م" and a.root("اتصاف").root == "و.ص.ف"


def test_templates_that_disagree_decide_nothing():
    a = _patterns()
    assert {r.root for r in a.analyse("مستدل")} == {"د.ل.ل", "س.د.ل"} and a.root("مستدل") is None
    assert a.root("مستدل", prefer_fixed=True).root == "د.ل.ل"
    assert {r.root for r in a.analyse("استقامة")} == {"ق.و.م", "ق.ي.م"}     # the weak radical is not written


def test_a_radical_is_read_as_written_and_a_short_word_only_as_itself():
    a = _patterns()
    assert a.root("متعين").root == "ع.ي.ن"            # not ع.و.ن
    assert a.root("شقص").root == "ش.ق.ص" and a.root("قام") is None
    assert a.root("خود") is None and a.root("ميشود") is None


# ---- last before a guess: a respelling, or a clitic the database will not attach ----
def _entry(lex, root, pos, diac=None, frequency=-99.0, **more):
    return {"lex": lex, "root": root, "pos": pos, "diac": diac or lex, "pos_lex_logprob": frequency, "source": "lex",
            **more}


LEXICON = {
    "جاؤوا": [_entry("جاء", "ج.ي.أ", "verb")],
    # the database reads ا as any alef: تقرأ comes back with تقرّا beside it
    "تقرأ": [_entry("قَرّ", "ق.ر.ر", "verb", "تَقَرَّا", -8.0), _entry("قَرَأ", "ق.ر.أ", "verb", "تَقْرَأُ", -10.0)],
    "الخبأ": [_entry("خَبّ", "خ.ب.ب", "adj", "الخَبَّا")],
    "الضياء": [_entry("ضياء", "NTWS", "noun_prop", "الضياء"), _entry("ضِياء", "ض.ي.أ", "noun", "الضِياء")],
    "يئمن": [_entry("أَمّ", "أ.م.م", "verb"), _entry("آمَن", "أ.م.ن", "verb", frequency=-9.0)],
    "شئن": [_entry("شَأْن", "ش.أ.ن", "noun"), _entry("شان", "ش.ي.ن", "verb")],
    "رسول": [_entry("رسول", "NTWS", "noun_prop", frequency=-13.0), _entry("رَسُول", "ر.س.ل", "noun", frequency=-10.0)],
    "عائشة": [_entry("عائِش", "ع.ي.ش", "noun"), _entry("عائشة", "NTWS", "noun_prop")],
    "عبادي": [_entry("عَبْد", "ع.ب.د", "noun", enc0="1s_poss")],
    "منهم": [_entry("مَنّ", "م.ن.ن", "noun", enc0="3mp_poss")],
    "يجوز": [_entry("جاز", "ج.و.ز", "verb", asp="i", frequency=-9.0), _entry("جَوَّز", "ج.و.ز", "verb", asp="i")],
    "ند": [_entry("نَدّ", "ن.د.د", "verb", asp="p")],
    "زال": [_entry("زال", "ز.ي.ل", "verb", asp="p"), _entry("زال", "ز.و.ل", "verb", asp="p")],
    "انشدني": [_entry("أَنْشَد", "ن.ش.د", "verb", enc0="1s_dobj")],
    "تنها": [_entry("وَنَى", "و.ن.ي", "verb", enc0="3fs_dobj")],
    "نعيته": [_entry("نَعَى", "ن.ع.ي", "verb", enc0="3ms_dobj")],
}
WITH_LEXICON = m.Tables(supplement={"هاؤم": ("هاؤم", None, "interj", "supplement")}, patches=PATCHES)
WITH_LEXICON.lexicon = lambda word: LEXICON.get(word, [])


def last(word, pos="noun_prop", features=()):
    return m.resolve_unknown(word, {"pos": pos, "features": list(features)}, {}, WITH_LEXICON)


def test_without_a_lexicon_the_step_finds_nothing():
    assert m.resolve_unknown("جاؤا", VERB, {}, LISTS)["src"] == "guess"


def test_a_respelt_word_takes_the_lexicon_entry_and_keeps_its_spelling():
    token = last("جاؤا", "verb")
    assert (token["surface"], token["lemma"], token["root"], token["src"]) == ("جاؤا", "جاء", "ج.ي.أ", "respelt")
    assert token["pred"] == {"pos": "verb", "features": []}
    assert m.resolve_unknown("جاؤا", token["pred"], {}, WITH_LEXICON) == token


def test_a_hamza_the_rule_writes_must_be_in_the_entry():
    assert last("تقرء", "verb")["root"] == "ق.ر.أ"          # not the more frequent قرّ, which has no hamza
    assert last("الخبء")["src"] == "guess"


def test_a_name_is_taken_only_as_the_whole_word():
    assert (last("الضيا")["lemma"], last("الضيا")["pos"]) == ("ضياء", "noun")
    assert last("ياعائشة", "part_voc")["pos"] == "noun_prop"


def test_the_prediction_chooses_and_a_tie_between_roots_decides_nothing():
    assert last("يءمن", "verb")["lemma"] == "آمن"            # the more frequent of two verbs
    assert last("شءن", "noun")["root"] == "ش.أ.ن" and last("شءن", "verb")["root"] == "ش.ي.ن"
    assert last("شءن", "adj")["src"] == "guess"              # neither part of speech, two roots


def test_a_list_comes_before_the_step():
    assert last("هاؤم")["src"] == "supplement"


def test_a_joined_particle_is_a_clitic_of_the_word():
    token = last("ويارسول", "part_voc")
    assert (token["lemma"], token["root"], token["pos"], token["src"]) == ("رسول", "ر.س.ل", "noun", "clitic")
    assert types(token) == ["yA_voc", "wa_conj"]
    assert types(last("ياعبادي", "part_voc")) == ["yA_voc", "1s_poss"]
    token = last("لايجوز", "part_neg")
    assert (token["lemma"], types(token)) == ("جاز", ["lA_neg"])
    assert last("مازال", "verb")["root"] == "ز.ي.ل"          # one lemma under two roots: the database's first


def test_a_clitic_reading_the_prediction_contradicts_is_refused():
    assert last("يامنهم", "noun")["src"] == "guess"          # يأمنهم: no calling on "their" anything
    assert last("مانعيته", "noun")["src"] == "guess"         # مانعية
    assert last("مانعيته", "pron_rel")["src"] == "clitic"    # the tagger read the ما
    assert last("مانند", "noun_prop")["src"] == "guess"      # Persian; ند is too short to be the verb


def test_a_second_pronoun_follows_the_speaker_or_the_one_spoken_to():
    token = last("انشدنيه", "verb")
    assert (token["lemma"], token["src"], types(token)) == ("أنشد", "clitic", ["1s_dobj", "3ms_dobj"])
    assert last("تنهاه", "verb")["src"] == "guess"           # تنهى + ه, not تني + ها + ه


if __name__ == "__main__":
    import inspect
    import tempfile
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            if "tmp_path" in inspect.signature(fn).parameters:
                with tempfile.TemporaryDirectory() as folder:
                    fn(Path(folder))
            else:
                fn()
    print("ok")
