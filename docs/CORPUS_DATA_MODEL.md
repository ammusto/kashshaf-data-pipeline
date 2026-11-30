# Corpus data model

This document describes what each stage of the pipeline reads and writes,
and every change it makes to the text along the way. The README explains how
to run the stages. The lists of cleaning and normalisation steps below are
complete, so a change to a cleaner should be recorded here as well.

```
 data/raw/openiti   data/raw/shamela   data/raw/ahlbayt   data/raw/nusus
 (mARkdown)         (JSON)             (JSON)             (TEI)
      │                  │                  │                  │
      │      collect_metadata.py: metadata/sources/*.xlsx, books.tsv   §2
      │                  │                  │                  │
      └──────── kashshaf_pipeline.py: convert, then clean ─────┘
                              │
                              ▼
                 data/canonical/<corpus>.<original_id>.json        §3
                              │
                 process_batch.py: tokenise, CAMeL Tools morphology
                              ▼
                 data/processed/<book_id>.jsonl, one line per page §4
                              │
          ┌───────────────────┼─────────────────────┬────────────────┐
          ▼                   ▼                     ▼                ▼
   build_sqlite_tokens   kashshaf-indexer     kashshaf-boundary   build_toc
   corpus.db  §5         tantivy_index/  §7   boundary_index/ §8  toc.db  §9
   metadata.db §6
```

Every stage after morphology reads `data/processed/` directly, except the
boundary index, which is built from `corpus.db` and `metadata.db`. The outputs
of a build are written to `data/build/<version>/`, and no stage before the
build reads anything in that folder.

## 1. Sources

| corpus | arrives as | produced by |
|---|---|---|
| `openiti` | mARkdown, one file per version URI | [OpenITI](https://openiti.org); `extract/fetch_openiti.py` downloads by URI |
| `shamela` | JSON with `parts`, `pages` and `body` | `extract/shamela/`, from an installed Shamela library |
| `ahlbayt` | JSON in the same shape as Shamela | `extract/ab_extractor.py`, from the Maktabat Ahl al-Bayt desktop app |
| `nusus` | TEI, one `<text_id>.xml` per text | [nusus](https://github.com/ammusto/nusus) |

A book's `original_id` is its identifier in the source: the version URI for
OpenITI (the file name without its `.mARkdown` or `.completed` ending),
the book id for Shamela and Ahl al-Bayt, and for nusus the file's number
padded to six digits, so `5.xml` is `000005`.

## 2. Metadata

### 2.1 Source tables

`scripts/collect_metadata.py` writes one table per source to
`metadata/sources/`, with one row for each raw file. Each table records what
its source says about a book, and nothing is corrected or merged at this
stage. The tables share these columns:

| column | content |
|---|---|
| `corpus`, `original_id` | the source and the book's identifier in it |
| `title`, `author_name`, `death_ah` | as the source gives them |
| `author_key` | the source's own identifier for the author (see §2.3) |
| `category` | the source's subject heading, where it has one |
| `paginated` | whether the source carries printed page numbers |
| `tags`, `book_meta`, `author_meta` | JSON lists of the source's free-text fields |

Each table then adds what is particular to its source. OpenITI rows come
from the OpenITI release metadata, a TSV published on Zenodo, and add the
edition information (`ed_info`) and token count. Shamela rows come from each
JSON header and add co-authors, the death date as written, the book type, the
print flag and PDF links. The Ahl al-Bayt table is written by the extractor itself and keeps the
library's full record of volumes, contributors and publishers. Nusus rows
come from the TEI header and `text_contrib.csv`. The TEI carries no death
date, so nusus rows leave `death_ah` blank.

### 2.2 The master: `metadata/books.tsv`

The build reads `books.tsv`, with one row per book, and the two files beside
it when they are there. `books.tsv` is the only place a book receives its
Kashshaf `id`, its author and genre ids, and its `in_corpus` flag. The source
tables are evidence for it, not inputs to the build.

Beside it are `persons.tsv` (one row a person, whatever author ids the
sources gave them) and `book_persons.tsv` (who wrote a book, role `author`,
and whose work it is built on, role `original_author`, each with a
position). `collect_metadata.py` does not write these two, and a build does
not need them: without them the `persons` and `book_persons` tables of
`metadata.db` are empty. Their columns:

```
persons.tsv        person_id, canonical_key, name_ar, name_ar_short, name_lat_short,
                   name_lat_full, death_ah, death_uncertain, flags, author_ids
book_persons.tsv   book_id, person_id, role, position
```

`name_ar` is the full name and `name_ar_short` the one a list shows
(`ابن الإفليلي`, `أبو بكر الشافعي`). The short Arabic name is the short
romanized one in Arabic letters: `tools/person-short-names.py` matches each
of its words to a word of the full name or of the names the person's books
carry, and leaves a cell that is already filled as it is.

The three are tab-separated UTF-8 with one header row and nothing
quoted: a cell is the text between two tabs, so no cell holds a tab or a
line break, and an empty cell is a missing value. They are plain text so
that git shows what changed and nothing retypes a cell (a workbook turns
`000005` into 5). `scripts/metadata_tables.py check` validates them,
`to-xlsx` writes a workbook to edit, and `from-xlsx` reads one back,
checking first and writing nothing if the check fails.

`death_ah` is a signed Hijri year: negative is before the Hijra (Aristotle
−972), empty or 0 is unknown. `metadata.db` and both indexes keep the sign
(`death_ah` is an i64 field), so pre-Hijra authors sort first.

The century in `metadata.db` is worked out from `death_ah` whenever there is a
date, so the two cannot disagree: 1 to 100 is century 1, 101 to 200 is
century 2, and 1 to 100 before the Hijra is −1, so −972 is −10. The
`century_ah` column is used only for a row with no date, for an author known
by century alone.

| column | required for an in-corpus row | content |
|---|---|---|
| `id` | yes | a whole number, unique and permanent, since citations use it |
| `corpus`, `original_id` | yes | which raw file the row describes |
| `in_corpus` | yes | `1` to build the book, `0` to keep the row and skip the book |
| `title` | yes | the title shown in the app |
| `author_id`, `author_name` | yes | one name for each `author_id` |
| `paginated` | yes | `1` if `page_number` is a printed page number |
| `genre_id`, `genre` | no | fill both or neither; one name for each `genre_id` |
| `death_ah`, `century_ah` | no | the author's death year (AH) and century; the century is read only when there is no year (above) |
| `tags`, `book_meta`, `author_meta` | no | JSON lists, kept as they are |
| `metadata_json`, `citation_json` | no | a structured record and a citation, when there is one |
| `title_original`, `author_original` | no | the source's own title and author name |
| `page_count`, `token_count`, `parts` | no | recounted by every build |
| `author_canonical_key`, `pagination_basis`, `citation_arabic` | no | the key of the author's row in `persons.tsv`, what the page numbers rest on (§3.5), and the citation in Arabic; copied to `metadata.db` |
| `author_person_key`, `author_secondary_keys`, `author_identity_status`, `corrections_flags` | no | kept from the source sheet, not read by the build |

There is no separate authors or genres file. The `authors` and `genres`
tables in `metadata.db` are built from the distinct pairs in these columns,
and the build stops if an id appears with two different names.

This file is the source of every fact about a book, so a change here
never requires morphology to run again. The search indices hold one of these
facts, the death date, which sets the order of results (§7).

### 2.3 How new rows are added

`collect_metadata.py` never changes a row that already exists. For each raw
file without a row, it appends one with the next free `id`, `in_corpus = 1`,
and the source's title, author name and death date. The author is matched to
an existing `author_id` in this order:

1. by the source's own author key, which is the author part of an OpenITI
   URI, the Shamela author id, the Ahl al-Bayt contributor id, or the author
   name in a nusus TEI header;
2. by an exact match on the author's name;
3. if neither matches, by a new `author_id`.

An OpenITI text that the release metadata does not list takes its title and
author from its URI, so every new row can be built without editing.

Genre is left blank, because no source maps cleanly onto a genre list. In
the Kashshaf corpus, 35 of Shamela's 40 categories are spread across more
than one genre. A corpus without genres builds normally, and its books have
no genre in `metadata.db`. Duplicates between sources are also left to you: set
`in_corpus` to `0` on the copy you do not want.

## 3. Canonical JSON

`kashshaf_pipeline.py` converts every raw file whose row has
`in_corpus = 1` into `data/canonical/<corpus>.<original_id>.json`:

```json
{"id": 11, "corpus": "openiti", "original_id": "0001HarithIbnHilliza...", "title": "...",
 "paginated": true, "token_count": null, "tags": [], "book_meta": [], "author_meta": [],
 "cleaner_version": 2,
 "parts": [{"part": "1", "pages": [{"page_id": "1", "page_number": "3", "body": "..."}]}]}
```

The header fields come from the master. A Shamela page may have two more
fields beside `body`: `footnote`, the page's notes as the extractor separated
them, and `toc_only` (§3.2). Neither is cleaned, tagged or indexed; only
`body` is the text of the corpus. `page_id` counts pages from 1 across
the whole book, while `page_number` is the printed number, kept for display
and citation. Every later stage identifies a page by `(part_index, page_id)`,
because some books restart `page_id` in each part.

### 3.1 OpenITI

1. Everything up to `#META#Header#End#` is dropped. In a file without that
   line, the `#META#` lines at its head and the `######OpenITI#` line are
   dropped.
2. A heading line (`### |`, `### ||` and so on; one to three `#`, then pipes)
   becomes `<title id=N parent=M>…</title>`. `id` counts
   from 1 within the book and `parent` is the enclosing heading's id, or 0.
   The number of pipes gives the depth: a heading's parent is the nearest
   earlier heading with fewer pipes, so a text may begin at two pipes or go
   from one to three, and headings with the same number are siblings. A
   second heading mark on the same line is removed, and a heading with no
   text makes no `<title>`. `### $`, which opens a biography, becomes a
   paragraph marker. Other `# ` paragraph markers are
   removed and the paragraph is kept.
2a. A page marker inside a heading line (`باب في ... أسرار PageV01P033A الطب`: the
   printed heading runs over the page turn) does not cut the heading. The
   heading is kept whole on the page it starts on and the marker follows it;
   a marker that stands before the heading's first word stays before it.
   Where a paragraph mark follows the marker on the same line, what comes
   after is the next paragraph. The labels OpenITI writes on its structure
   (`EDITOR|`, `PARATEXT|`) are removed.
3. `PageV<vol>P<page>` splits the text into pages. A marker closes its page:
   the text before it takes its number, and text after the last marker is a
   page with no number. The volume becomes the part
   and the page becomes `page_number`, both without leading zeros. A stretch
   with no text between two markers makes no page. A text without these
   markers is unpaginated: it is one part with an empty label, cut into pages
   of about 300 words at line breaks, and a heading line is not counted
   towards the 300.
4. `~~` line continuations become a space and `ms<digits>` milestones are
   deleted. A `#` left standing alone, in any number, is
   removed. In verse, `%~%` between the two halves of a line becomes ` * `
   (as the Ahl al-Bayt library's texts write it) and any other single `%`,
   which opens or closes a line of verse, becomes a space. Runs of spaces
   collapse, white space before `.` or `،` is removed, a line break included,
   and blank lines are removed.

Steps 1 to 3 and the first sentence and the last of step 4 are done before
the text is split into pages. The verse marks, the lone `#` and the labels of
step 2a are done page by page, just before the cleaner of §3.4.

OpenITI regenerates its `ms` milestones between releases, so downloading a
text again can give the same words with different page boundaries.

### 3.2 Shamela and Ahl al-Bayt

These files already have pages and `<title id=N parent=M>` headings, written
by their extractors. Their `parts` are copied unchanged before cleaning.

Shamela keeps a contents table for each book. Most of its entries have a
marker in the text of the page they start on and become a `<title>` there.
Some have none: the entry is in the contents list alone (in مجمع الزوائد,
«٢ - كتاب العلم», whose 114 chapters are marked and name it as their parent;
about 9% of entries in a sample of 60 books). The extractor puts such an
entry on the page it points to as `toc_only`, a list of
`{"id", "parent", "title"}`, beside the body and not in it: it is a place in
the contents, not text of the page, so it is not tagged or counted. The
conversion and the tagger carry it with its page (to the next page written,
if its own has no words), and `build_toc.py` puts it in `toc.db` before the
page's own headings. Without it those chapters name a parent that is nowhere.

### 3.3 Nusus

The TEI body contains only `pb`, `p`, `div type="chapter"` and `head`. Each
`<pb n=…>` starts a new page whose `page_number` is `n`, even across chapter
boundaries. Each `<p>` becomes one line with its whitespace collapsed, and
empty paragraphs are dropped. A `<head>` becomes `<title id=N parent=0>…</title>`,
where N is the chapter's `n`. Every text is a single part. Any other element
in the body, a `div` inside a `div`, or text outside a `<p>` or `<head>`, is
treated as an error rather than guessed at.

### 3.4 The cleaner

`body_clean.clean_body_v2` runs on every page of every source, before
morphology. Apart from the conversions of §3.1 to §3.3, it is the only step
that changes the text a reader sees. The tags of each heading (`<title …>` and
`</title>`) are set aside after step 0 and restored unchanged at the end; the
text inside a heading is cleaned like any other. The steps, in order:

| step | what | pattern | becomes |
|---|---|---|---|
| 0 | characters that are not text | U+2060 to U+2064, U+206A to U+206F, U+061C, a tab, control characters, private-use characters, U+FFFD | a space |
| 1 | doubled entities used as quotes | `&lt;&lt;` `&gt;&gt;` | `«` `»` |
| 2 | HTML entities | `&name;` `&#N;` `&#xN;` | decoded, except `&lt;` and `&gt;`, which become `‹` and `›` |
| 3 | line breaks | `<br>` `<br/>` | a newline |
| 4 | tags that part text | `td` `th` `tr` `table` `p` `div` `li` `ul` `ol` `h1`–`h6` `hr` `blockquote` and the like | a space, so the last word of a table cell does not run into the first of the next |
| 4 | tags with Latin names | `</?[A-Za-z!]…>`, up to 200 characters | deleted; tags with Arabic names such as `<رمز>` hold a word and stay |
| 4 | page references | `<ج3/3>` `<ص: 2>`: ج or ص with numbers in angle brackets | a space |
| 4 | words an editor restored | `<لا>`, `<هات ويحك>`: angle brackets with Arabic inside that are not a heading | `‹لا›`, with a space on each side. In angle brackets the tagger and the reader both took them for tags and dropped the word |
| 4 | any other `<` or `>` | `<...>` for a gap, `<❊>`, a stray bracket | `‹` and `›`: nothing between angle brackets survives the tagger or the reader, so none is left but a heading's |
| 5 | footnote anchors | `(¬١)` | `(١)` |
| 5 | stray vowel marks | a run of marks (U+064B to U+065F, U+0670) whose first mark does not follow an Arabic letter, a tatweel, a presentation form, another mark, a Quranic sign, a zero-width joiner or the dotted circle | deleted. Marks stacked on one letter, such as shadda with its vowel, all stay |
| 6 | OpenITI `@` markers | any `@` or `@@`, with the control word and digits after it if there are any: `@HAD12` `@@QUR` `@NUM3` `@AUTO` `@CHECK` `@MS…` | a space |
| 6 | bare control words | `HAD1` `QUR` `QB` `QE` `AUTO` `CHECK` `NUM2` `MS12`, outside a Latin word | a space |
| 6 | hash markers | `#12#`, `#12 #`, `#word`, `#$word`, and then any `#` left | a space |
| 6 | editorial brackets | `[book …]` `[chapter …]` `[part …]` `[vol …]` `[volume …]` | a space |
| 6 | Markdown images | `![…](…)` with no Arabic inside, and an orphan `![](` | a space |
| 6 | file references | names ending in `.png`, `.jpg`, `.gif`, `.pdf`, `.htm`, `.tif`, `.jp2`, `.djvu`, `.xml`, `.txt` and similar | a space |
| 6 | URLs | `http(s)://…`, `inr://…`, `ftp://…`, `www.…` | a space |
| 6 | page markers | `PageV…P…`, `PageW…P…`, `MS_PAGE…` | a space |
| 6 | OCR and editor words | `kraken` `local` `hadeeth` `Note` `hunayn` | a space |
| 6 | rules | three or more `=` or `_`, with or without `¬`; any run of `_`; two or more `\|` | a space |
| 6 | bracketed Latin | `[Latin text]` | a space |
| 6 | stray `¬` | `¬` | a space |
| 7 | Latin words | `[A-Za-z][A-Za-z0-9'’.-]*` | a space, unless Latin is more than a quarter of the page's letters (a bibliography) |
| 8 | invisible characters | U+200B to U+200F, U+202A to U+202E, U+2066 to U+2069, U+FEFF, U+00A0, U+2007, U+202F | a space |
| 9 | joining dashes | runs of `-`, `–`, `—` or `·` between two Arabic letters, with any spaces beside them | a space, so `أيضا-ابن` becomes two words |
| 10 | whitespace | spaces around newlines, two or more spaces, three or more newlines | removed, one space, two newlines; then the page is trimmed |
| 11 | a heading tag touching a word | `ب<title …>الشوارد </title>ثم` | a space on the outer side, `ب <title …>الشوارد </title> ثم`: the tagger parts words at a tag and the reader deletes it, so without the space they count the words differently |
| 11 | one heading ending where the next begins | `</title><title …>` | a space between the two |

The converter still has three options from before 5.0.0: `--cleaner v1`,
`--no-clean` and `--fix-pages`. They are the earlier behaviour, a build does
not use them, and their rules are not listed here.

### 3.5 Pages too long to be pages

After cleaning and before the file is written, `page_guard.py` looks at every
book. 99.9% of the corpus's pages are under 1,200 words.

- An OpenITI text whose page markers are so few that the pages between them
  would average more than 3,000 words is not paginated (one text has one marker
  for 11,708 words). It is cut into pages of about 300 words like a text with
  no markers, and `paginated` is false.
- Any page of more than 3,000 words is cut into pages of about 300 words, at
  line breaks where it can and between words where a line is itself too long.
  A heading is never cut. Each piece keeps the printed number of the page it
  came from; the pages after it in the same part are renumbered. What stands
  beside the body (`toc_only`, `footnote`) stays with the first piece.
- `paginated` becomes false for any book that had a page cut. The report
  says what the long pages were: the whole book, a block of notes gathered
  at the end of an OpenITI file (it opens with `####`), or a share of the
  text.

`data/page_guard_report.tsv` lists each book changed and why.
`python scripts/page_guard.py apply-metadata` sets `paginated` to 0 and
`pagination_basis` to `machine_cut` in `books.tsv` for the books that lost
their pagination. `paginated` 1 means the page numbers follow a printed
edition; 0 means they cannot be trusted to. `pagination_basis` says why, and
is `print_matched`, `unknown`, `not_print_matched`, `auto_numbered` or
`machine_cut`. A book with one of the last three is 0: Shamela's
«غير موافق للمطبوع» and «الكتاب مرقم آليا», and texts cut by the page guard.
Only `machine_cut` is set by a script; the others are entered in `books.tsv`
by hand and nothing checks them against `paginated`.

**Words, and the app.** The tagger makes a word of each run of Arabic letters;
punctuation, digits, Latin letters and tags each end a word (in corpora before
5.0.0 they were deleted, which joined `قوله:"فعظوهن` into one), and a run of
tatweel alone is a drawn line, not a word. The app marks a hit by word number,
counting the words of the page's body itself, so its tokeniser
(`packages/kashshaf-shared/src/utils/arabicTokenizer.ts` and
`engine/src/snippet.rs` in kashshaf-app) must count exactly as the tagger does.
`tools/tokeniser-agreement.py` checks tagged files against the app's rules,
and `tools/tokeniser-agreement-canonical.py` does the same for canonical
files before they are tagged.

The cleaner does not apply a Unicode normalisation form, fold hamza or alef
forms, remove diacritics, change Arabic punctuation, or touch the
presentation-form ligatures (U+FB50 to U+FDFF and U+FE70 to U+FEFF). The
stored `body` keeps its diacritics and its spelling.

## 4. Morphology: `process_batch.py`

Each canonical page that has a word becomes one line of
`data/processed/<book_id>.jsonl`. A page with no words is written no line.

```json
{"id": 1, "part_index": 0, "page_id": 1, "death_ah": 412, "part_label": "1", "page_number": "55",
 "body": "...",
 "surface_text": "...", "lemma_text": "...", "root_text": "...",
 "tokens": [{"idx": 0, "surface": "كرز", "lemma": "كرز", "root": "ك.ر.ز", "pos": "noun",
             "features": ["INDEF", "SG", "MASC", "NOM"],
             "clitics": [{"type": "wa_conj", "display": "و"}],
             "alt": [["كرزة", null, 0.12]]},
            {"idx": 1, "surface": "وكيع", "lemma": "وكيع", "root": null, "pos": "noun_prop",
             "features": ["INDEF", "SG", "MASC"], "clitics": [], "src": "guess",
             "pred": {"pos": "noun_prop", "features": ["INDEF", "SG", "MASC"]}}]}
```

`body` is the canonical body, unchanged. Every other text field is derived
from a working copy of it, prepared as described below. The JSONL holds
nothing about the book beyond its `id` and a copy of `death_ah`, which is empty
when the death date is missing or zero; a negative year is before the Hijra
and is kept. The indices do not read that copy. `alt`, on a token, is
described under Ties in §4.2. A page that has contents-only entries carries
them as `toc_only` (§3.2).

### 4.1 Text sent to the tagger

These steps are applied to the working copy, in order:

| step | what | detail |
|---|---|---|
| 1 | tags | `<…>` becomes a space, headings included |
| 2 | punctuation and symbols | each becomes a space: `. , ، : ; ! ? ؟ ؛ « » " ' ( ) [ ] { } ⦗ ⦘ ﴾ ﴿ / \ – — - _ … · • ● ○ ◦ ۔ ؍ ٫ ٬ ٭ ± × ÷ = ≠ < > ≤ ≥ ∞ ∑ ∏ √ ∫ ∂ ∇ ¡ ¿ † ‡ § ¶ © ® ™ ° ′ ″ ‴` |
| 3 | Latin letters | `A-Z`, `a-z`, U+00C0 to U+024F and U+1E00 to U+1EFF each become a space |
| 4 | digits | any character Python counts as a digit, in every script, becomes a space |
| 5 | spaces | a run of spaces or tabs becomes one space; line breaks are kept |
| 6 | Unicode | NFC |
| 7 | alef | `أ` `إ` `آ` `ٱ` become `ا` |
| 8 | alef maqsura | `ى` becomes `ي` |

A word is then a run of characters in the Arabic blocks (U+0600 to U+06FF,
U+0750 to U+077F, U+08A0 to U+08FF). Short vowels and other tashkil (U+064B
to U+065F and U+0670) inside a word are dropped, tatweel inside a word is kept, and any other character ends
the word. A run of tatweel standing alone (`ــــــ`, a drawn line) is not a
word and is dropped; before 5.0.0 each such run was stored as a word.
The number of words found this way is the page's token count in every later
stage.

Steps 1 to 4 put a space where the character was, so two words with only a
mark between them stay two words: `قوله:"فعظوهن` is `قوله` and `فعظوهن`.
Corpus versions before 5.0.0 deleted those characters and read it as one
word.

### 4.2 Tagging

Each page is split into paragraphs at line breaks, and each paragraph into
chunks of at most 400 words. Where possible a chunk is cut at a word that
often starts a sentence, such as `قال`, `حدثنا` or `ثم`.

Two things analyse a chunk. The MSA model of CAMeL Tools'
`BERTUnfactoredDisambiguator` predicts each word's part of speech and
features. The morphology database lists every analysis the word could have,
and the one that best matches the prediction is kept. The database is Camel
Morph MSA v1.0, or whatever `[morphology] database` in `config.toml` names,
such as the corrected copy described under roots below.
Lemma and root always come from the database. To save time, a tagging process
remembers the database's analyses of its last 10,000 words and the ranking of
its last 60,000 pairs of word and prediction; the library's own cache is off.
The rules, in order:

1. A word the database has an entry for gets one of its entries. The
   database is never asked to guess beside them.
2. A word it has no entry for is looked up again under each spelling in the
   table below, and takes the entries of the first one that has any. Its
   `surface` stays as written.
3. Otherwise, if `morph_overrides.json` or `morph_overrides_auto.json` has an
   entry for that exact word, the entry's analysis is used. A word with an
   override skips step 2.
4. Otherwise it is looked up in `morph_supplement.tsv`, a list of words the
   database lacks with their lemma, root and part of speech.
5. Otherwise, unless BERT tagged it a verb, it is looked up in
   `morph_names.tsv`, a list of proper names. A name is stored as `noun_prop`
   with no root.
6. Otherwise it is respelt by the second table below, or a clitic the
   database will not attach is taken off it, and it takes an entry of what
   the database then finds (`src` `respelt` or `clitic`).
6a. Otherwise it is looked up in the supplement once more, this time among
   the rows marked `unattested` (a root the database does not have). These
   rows are skipped at step 4, so one never takes a word from another row, a
   name or the database.
7. Otherwise the word is stored as a guess: BERT's prediction with nothing
   from the database.

Steps 4 and 5 look the word up whole first, then without its proclitics
(`و` `ف`, then `ب` `ل` `ك`, then `ال`), without the alef of the accusative
and, in the supplement, without a pronoun suffix, taking the reading that
removes least. Both lists are tried on each reading before the next reading
is tried, so `وكيع` is found as itself and never as `و` + `كيع`, and
`وبالمحذوف` is found as `محذوف` with three clitics. A word with the article
takes no pronoun: `المخزومي` is not `مخزوم` + `ي`. The same holds for a
supplement row listed with its article because its word is too short to be
found without it (`القال`, `الذب`): `القالي` is not `القال` + `ي`. A supplement row may leave
its part of speech empty. A row written by hand then takes BERT's when that
is `noun` or `adj` and is otherwise a `noun`: its verbs are always written
out. A row derived by rule takes BERT's when that is a noun, adjective, verb
or adverb, and is otherwise a `noun`. A generated name is left out of the
name list when it is another row with the article or a clitic in front
(`المنكدر` beside `منكدر`, `للعيص` beside `عيص`), so the bare name's lemma is
the one stored; names written by hand with their article keep it. A name may also lose the final alef of the accusative, and a
name listed with its article keeps it: `للطحاوي` is `ل` + `الطحاوي`.

`morph_readings.json` fixes the reading of words the tagger gets wrong as a
habit. It has three lists, and each entry applies to its word alone and
behind `و` `ف` `ب` `ل` `ك`.

`readings` narrows what the database offers for a word at step 1. It has
three words, `ابي`, `ابو` and `ابا`. The
database offers a dozen proper-noun readings for `ابي` and the tagger chose one
for the kunya, so `أبي هريرة` was stored as a name. Now only `أب`, the verb
`أبى` and (for `بابي`) `باب` are offered, and the tagger chooses
among them. `ابو` is offered only `أب`, and `ابا` only `أب` and `باب`. If a
word has none of its listed readings, all its entries are offered as before.

`prefer` names, for 23 words, the lemma that wins when the tagger scores it
level with another: `الاخرة` is `آخرة` and not the feminine of `آخر`, `يصلون`
is `صلّى` and not `وصل`. Nothing is removed: the other readings stay, lose
the tie, and are stored with the token as `alt` (see Ties below).

`context` replaces a token by what follows it. It has one rule, for `ابي`: after
the tagger has chosen, when the next word is `بن` or `ابن`, the token is
replaced by the name `أبي` and stored with `src` `rule`: `أبي بن كعب`. Two
errors are accepted. The name on its own (`وقرأ أبي`, `في مصحف أبي`) is stored
as `أب`, and "my father, son of X" is stored as the name.

| written | looked up as | example |
|---|---|---|
| `اي` before a letter | `ائ` | `جايز`, `حقايق` |
| final `ئ` | `يء` | `شئ`, `مجيئ` |
| final `يء` | `ئ` | `يبديء` |
| `ءو` | `ؤو` | `جاءوا` |
| final `اوا`, `اون` | `ؤوا`, `ؤون` | `يقراون` |
| final `ؤن` | `ئون` | `مستهزؤن` |
| `ؤس` | `ؤوس` | `رؤسهم` |
| `هاهنا`, `هولاء`, `ثلثمائة`, `سوال` | `ههنا`, `هؤلاء`, `ثلاثمائة`, `سؤال` | |
| `هاذا`, `هاذه`, `هاؤلاء` | `هذا`, `هذه`, `هؤلاء` | |

Step 6 has its own spellings, tried in this order. One that writes `أ` or `آ`
accepts only entries with that letter there, since the database reads `ا` as
any alef: `تقرء` is `تقرأ` of `قرأ`, not `تقرّا` of `قرّ`.

| written | looked up as | example |
|---|---|---|
| final `ؤا` | `ؤوا` | `جاؤا`, `اقرؤا` |
| `ئو` | `ؤو` | `مئونته`, `يتوضئون` |
| `ؤ` before `ل ن د س ف`, not after `ه` | `ؤو` | `مسؤل`, `شؤنهم` |
| `ءا` | `آ` | `القرءان`, `ءامنوا` |
| `ء` inside a word | `ئ`, then `ؤ` | `يستهزءون`, `رءياي` |
| `ؤ` not after `ي ت ن ا` | `ئ` | `يسوؤه`, `رؤيت` |
| `ئ` after a consonant, not final | `أ` | `مسئلة`, `فسئلوهم` |
| `ائ` before `ة ه ت ا و` | `اء` | `قرائته`, `جائهم` |
| final `ي` | `يء` | `يجي`, `البذي` |
| final `ء` after a consonant other than `ه` | `أ` | `يقرء`, `مبتدء` |
| final `ا` of a word with the article | `اء` | `الهندبا`, `الانبيا` |

If no spelling is found, three particles and a second pronoun, which the
database will not attach, are tried. The word stays one token; the particle
or pronoun is listed among its `clitics`.

| written | read as | condition |
|---|---|---|
| `يا` + word, after `و` `ف` or not | the noun or name, clitic `yA_voc` | four letters or more, or one of `قوم رب بن ابن بني ابت ابا ابي اهل اخي ادم ذا عم ام`; no pronoun but the speaker's (`ياعبادي`) |
| `لا` + word | the imperfect verb, clitic `lA_neg` | three letters or more |
| `ما` + word | the verb, clitic `mA_part` | four letters or more, or one of `دام زال شاء جاء زاد كان قال زلت دمت كنت شئت` |
| verb + pronoun + `ه ها هما هم هن` | the verb with both pronouns | what is left without the second pronoun is four letters or more, and the first pronoun is first or second person: `أنشدنيه`, `زوجتكها` |

At step 6 a name is taken only when it is the whole word looked up, and the
entry is chosen by BERT's prediction: for a respelt word the entries with the
predicted part of speech, or failing those the others if they share one
root; then the entry sharing most features with the prediction, then the
most frequent in the database, then the one whose lemma is the word. A
clitic reading is refused when BERT predicted a noun or adjective where the
rule needs a verb, or a verb after `يا`. Entries still level that differ in
lemma and root decide nothing, and the word is a guess.

| field | from the database or an override | from the supplement or the name list | for a guess |
|---|---|---|---|
| `surface` | the word as tokenised in §4.1 | the same | the same |
| `lemma` | the lemma without diacritics, alef wasla written `ا` | the row's lemma | the surface |
| `root` | the root, letters joined by `.`, or `null` (below) | the row's root; `null` for a name | `null` |
| `pos` | the part of speech (`noun`, `verb`, `noun_prop`, `prep`, `noun_num`, `adj_comp` and so on) | the row's; `noun_prop` for a name | BERT's predicted part of speech |
| `features` | state, number, gender and case: `DEF`, `INDEF` or `CNST`; `SG`, `DU` or `PL`; `MASC` or `FEM`; `NOM`, `GEN` or `ACC` | from BERT's prediction | from BERT's prediction |
| `clitics` | one `{type, display}` for each proclitic and enclitic, displayed in Arabic | the clitics removed to find the row | empty |
| `src` | absent, or `override`; `respelt` or `clitic` from step 6 | `derived`, `unattested` or `supplement` as the row says; `name` | `guess` |
| `pred` | absent; BERT's `{pos, features}` under an override | BERT's `{pos, features}` | BERT's `{pos, features}` |

`src` says where the analysis came from, and is absent when it came from the
database. `rule` marks a token replaced by a context rule of
`morph_readings.json`; it has no `pred`. `derived` marks a supplement row whose root was assigned by rule and is a root the database has; `unattested` one whose root only the root file has (the file gives the form that one root, and its radicals are in the form in order),
`supplement` one that was reviewed.

The words in the override files, the supplement and the name list are matched
as the tokeniser writes a word: NFC, without diacritics, `أ` `إ` `آ` `ٱ` as
`ا`, and `ى` as `ي`.

Because every token without a database entry keeps `pred`, it can be decided
again without the model. `scripts/apply_lists.py` reads the JSONL, resolves
each such token afresh through steps 3 to 7, and rewrites `lemma_text` and
`root_text` on the pages that change. Tokens from the database and word
boundaries are never touched. This is how the lists grow after a corpus has
been tagged.

A root is Arabic radicals and nothing else, so `root` is `null` when:

- the part of speech is not derived from a root: prepositions, conjunctions,
  pronouns of every kind, particles, `verb_pseudo`, interjections,
  abbreviations, foreign words, the interrogative and relative adverbs, and
  the database's classes for punctuation, digits and Latin, whatever the
  database lists for them;
- the database gives no root (its `NTWS`), as for most proper nouns;
- an override gives something that is not radicals, such as the `ق.#.ل` of
  the database used before 5.0.0;
- the word is a guess.

`morph_root_patches.json` replaces the database's root for the few lemmas
where it is wrong (`يد` is listed under `أ.ي.د`). A patch names the root it
replaces and stands aside if the database no longer gives that root.
`morph_root_lexica.tsv` does the same for the roots the classical lexica
correct (256 lines: `ادّعى` from `د.ع.ي` to `د.ع.و`). The file itself records,
for each line, the basis of the correction, the lexica that file the word
under the new root, and a passage. A hand patch wins over it. Proper names,
foreign words and words the lexica leave open are not corrected.

The tagger applies both files as it runs, to whatever database it reads.
`scripts/correct_database.py <database> <copy>` also writes a copy of the
database with both applied: each stem line of a corrected lemma, part of
speech and root gets the new root, and nothing else changes. Name the copy as
`[morphology] database` in `config.toml` to tag from it; against the copy the
two files find nothing left to correct. With `--supplement` in place of the
copy, the same script brings the roots of `morph_supplement.tsv` into line
with the corrections.

**Ties.** The tagger predicts features, never a lemma: each analysis the
database offers is scored by how many predicted features it matches, and
several often share the top score. Among those the tagger takes the one the
database's own frequency figures rank first, unless `morph_readings.json`
lists a lemma to `prefer` for that word (`TIE_BREAK` in `morphology.py` is
`"database"`; `"kashshaf"` would rank by `morph_lemma_freq.tsv` instead).

The readings that lost the tie are not thrown away. A token from the database
carries `alt`: each other reading, a lemma and its root, that shared the top
score with the one taken, as `[lemma, root, share]`. A reading with the
token's own lemma and root is not another reading and is left out. `share`
is how often Kashshaf has the tied lemma for each time it has the one taken
(1.0 as often, 0.01 a hundredth as often), from `morph_lemma_freq.tsv`; it is
0 when the file has no figure for the tied lemma and `null` when it has none
for the one taken. `tools/kashshaf-lemma-freq.py` writes that file from a
built corpus. Nothing is left out for a small share: a search decides how
small a share is worth showing. A token without `alt` had no tie. Tokens from
an override, a list, a rule or a guess have none.

Number and gender are the word's own where the database knows them (`رجال`
is plural); a guess has only the number and gender of the form. A first-person
verb has no gender. A clitic value with no Arabic form on record is kept
under the database's name for it.

### 4.3 Search fields

`surface_text`, `lemma_text` and `root_text` join the tokens with single
spaces for indexing. `surface_text` also passes each surface through the
search normalisation below. The search engine applies the same table to
every query, so the two always agree.

| class | rule |
|---|---|
| removed | U+064B to U+065F, U+0670 |
| alef | `أ` `إ` `آ` `ٱ` become `ا` |
| ya | `ى` `ئ` `ی` `ے` become `ي` |
| waw | `ؤ` becomes `و` |
| ha and ta marbuta | `ۀ` `ە` become `ه`; `ۃ` becomes `ة` |
| Persian and Urdu letters | `ک` `گ` `ڭ` become `ك`; `ٹ` becomes `ت`; `پ` becomes `ب`; `چ` becomes `ج`; `ژ` becomes `ز`; `ڤ` becomes `ف`; `ڨ` becomes `ق` |

`root_text` leaves out tokens without a root, so its positions do not line
up with the other two fields. For that reason it is indexed without
positions (§7).

## 5. `corpus.db`

Each distinct value is stored once and referred to by number, and each page
is stored as a compressed list of token numbers. The database holds no text
that is not a token.

```
roots(id, root)                     lemmas(id, lemma)         pos_types(id, pos)
feature_sets(id, features JSON)     clitic_sets(id, clitics JSON)
sources(id, source)                 0 lexicon, 1 override, 2 derived, 3 supplement, 4 name, 5 guess, 6 rule, 7 respelt, 8 clitic, 9 unattested
token_definitions(id, surface, lemma_id, root_id, pos_id, feature_set_id, clitic_set_id, source_id, triple_id)
triples(id, surface, lemma_id, root_id)         one per distinct (surface, lemma, root)
triple_alts(triple_id, lemma_id, root_id, tokens, share)
                                    a reading (lemma and root) that tied with the triple's own, in how
                                    many of its tokens, and its mean share; root_id is NULL for no root
alt_reading_counts(surface, lemma_id, root_id, alt_lemma_id, alt_root_id, tokens, share_sum)
                                    the same before triples are numbered; root id 0 is no root
page_tokens(book_id, part_index, page_id, encoding, token_ids BLOB)
token_codec(key, data, meta)
db_info(corpus_version, schema_version, built_at, book_count, page_count, token_count)
```

A page's blob is the token count followed by a zstd frame, compressed with a
trained dictionary, of each token's frequency rank. The most common words
therefore take one byte each. `token_codec` holds the dictionary and the
table from rank back to token definition.

A triple is the unit that search matches: the surface as tokenised in §4.1,
the lemma and the root of a token, without part of speech, features or
clitics. Triples are numbered in order of frequency.

`triple_alts` is built from the `alt` of the tokens (§4.2). In the mean share
a token whose share is `null` counts as 1. A lemma or root search may add the
triples it finds there, down to whatever share it chooses.

## 6. `metadata.db`

```
authors(id, author)        genres(id, genre)
books(id, corpus, title, author_id, death_ah, century_ah, genre_id, page_count, token_count,
      parts, original_id, paginated, tags, book_meta, author_meta, metadata_json, citation_json, in_corpus,
      author_canonical_key, pagination_basis, citation_arabic)
persons(id, canonical_key, name_ar, name_ar_short, name_lat_short, name_lat_full, death_ah, death_uncertain, flags, author_ids)
book_persons(book_id, person_id, role, position)
db_info(corpus_version, schema_version, built_at, book_count, page_count, token_count)
```

Every row of the master is loaded, including rows with `in_corpus = 0`. A
death date of 0 is stored as no date; a negative one, before the Hijra, is
kept. `century_ah` is worked out from the death date where there is one, and
taken from `books.tsv` only where there is none (§2.2).
`page_count`, `token_count` and `parts` are recounted from `corpus.db` after
each build rather than read from `books.tsv`. `persons` and `book_persons`
are loaded from the two files beside `books.tsv` and are empty without them;
the build stops if `book_persons.tsv` names a book or a person that is not
there.

## 7. `tantivy_index/`

The index holds one document per page, in reading order. Books are sorted by
death date and id, and pages by part and page. The index is merged into a
single segment, and `check_order` confirms the order. Each page's `death_ah` is
read from `metadata.db` at this stage, unknown years sort last, and a book with
`in_corpus = 0` is left out even if its JSONL exists.

| field | kind | content |
|---|---|---|
| `text_id`, `part_index`, `page_id` | number, stored | the page's address |
| `death_ah` | number, not stored | the reading-order key; absent when the year is unknown |
| `part_label`, `page_number` | string, stored | for display |
| `body` | stored only | the JSONL body, unchanged |
| `tokens` | text with positions | one term per token, its triple number written as seven digits |
| `root_text` | text without positions | the JSONL `root_text` |

Surface, lemma and root searches are all translated into sets of triple
numbers. One positional field therefore serves all three, and phrase and
proximity searches work across them.

## 8. `boundary_index/`

A second, small index with one document for each pair of consecutive pages
in a book. Each document holds the last 20 tokens of the first page and the
first 20 of the next. The engine keeps only the hits that cross the page
break, so a phrase split between two pages can still be found. It carries the
same `death_ah` as the main index, because the engine merges results from the
two by that key. The build stops if the two indices disagree about any book.

## 9. `toc.db`

Every `<title>` heading in the corpus, with its book, its parent heading and
the page it falls on, for building tables of contents. The contents-only
entries of §3.2 are there too, before the headings of the page they point to.

```
toc(book_id, id, parent, title, part_index, page_id, page_number)
db_info(key, value)
```

A title is stored without any markup inside it, with its white space
collapsed, and cut at 500 characters. A heading id that appears twice in a
book is stored once, at its first page. `build_toc.py` reads every JSONL in
the folder, so it also lists a book whose `in_corpus` is 0 if its JSONL is
still there.

## 10. Versions

A corpus version follows semantic versioning from a reader's point of view.
A change that moves a page boundary or renumbers `page_id` is a major
version, because every citation into that book changes with it. Adding books
is a minor version. A change to where words begin and end, or to the
morphology database, is a major version too, because token positions, lemmas
and roots all change: 5.0.0 moved to the Camel Morph database and to the word
boundaries of §4.1. Growing the override files, the supplement or the name
list is a minor version: it changes only tokens the database had no entry
for, and no position. A change to the metadata alone keeps the version: it
replaces `metadata.db`, and rebuilds the two indices if a death date or
`in_corpus` changed.

## 11. What is not normalised

- `body` has no Unicode normalisation form applied. It keeps diacritics,
  tatweel, hamza forms and presentation-form ligatures.
- Tatweel remains in `surface` and `lemma`, and the search table does not
  remove it.
- `lemma` keeps hamza and alef forms as the database writes them, and only its
  diacritics are removed. A guess's lemma is the whole word, clitics included.
- Presentation forms (U+FB50 to U+FDFF, U+FE70 to U+FEFF) end a word rather
  than belonging to one, so a word written in them produces no token.
- `features` records state, number, gender and case only. Aspect, person,
  voice and mood are not kept.
