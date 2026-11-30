# kashshaf-data-pipeline

This is the pipeline that builds the text corpus for
[Kashshaf](https://kashshaf.com). It takes Arabic texts from four
sources, cleans them, analyses each token with
[CAMeL Tools](https://github.com/CAMeL-Lab/camel_tools), and builds the
SQLite databases and Tantivy search indices that the app reads.

It is published so that others can see exactly how the texts are cleaned and
processed, and can run the same steps on texts of their own. You can use any
mix of the four sources, from a handful of books to tens of thousands.
Publishing and release tooling are not part of this repository.

Every cleaning and normalisation step, and every file format, is described
in [docs/CORPUS_DATA_MODEL.md](docs/CORPUS_DATA_MODEL.md).

## The five stages

| stage | what it does | run with |
|---|---|---|
| 1. Extract | gets texts from their sources into `data/raw/` | `extract/`, or files you already have |
| 2. Metadata | reads each source's metadata and writes `metadata/books.tsv`, which you can use as it is or edit | `scripts/collect_metadata.py` |
| 3. Convert | turns every raw text into one canonical JSON format and cleans it | `scripts/kashshaf_pipeline.py` |
| 4. Morphology | tokenises each page and tags every word with lemma, root and part of speech | `scripts/process_batch.py` |
| 5. Build | writes the databases and the search indices | `scripts/build_sqlite_tokens.py`, the Rust indexers, `scripts/build_boundary_index.py` and `scripts/build_toc.py` |

Stages 3 to 5 run together with one command, `scripts/build_corpus.py`.

## Folder layout

```
kashshaf-data-pipeline/
  data/
    raw/
      openiti/      OpenITI mARkdown files, one per version URI
      shamela/      Shamela JSON, one per book
      ahlbayt/      Ahl al-Bayt library JSON, one per work
      nusus/        nusus TEI, one <text_id>.xml per text, and text_contrib.csv
    canonical/      stage 3 output
    processed/      stage 4 output, one JSONL file per book
    build/          stage 5 output, one folder per corpus version
    morphology/     the Camel Morph MSA database, downloaded once (see Setup)
  metadata/
    sources/        stage 2 output, one table per source
    books.tsv       the master metadata, written in stage 2 and edited by you
    persons.tsv, book_persons.tsv
                    optional: one row a person, and who wrote which book
  extract/          tools that fetch or extract raw texts
  scripts/          the pipeline itself, stages 2 to 5
  tools/            checks and repairs that are not build steps
  indexer/          the Rust programs that build the search indices
  tests/            unit tests, and a sample corpus in tests/sample/
  docs/             the data model
  config.example.toml
                    a template for config.toml, your machine's paths
  morph_overrides.json, morph_overrides_auto.json
                    analyses for words the morphology database has no entry for
  morph_supplement.tsv, morph_names.tsv
                    words and proper names the morphology database lacks
  morph_root_patches.json
                    roots stored in place of the database's, for a few lemmas
  morph_root_lexica.tsv
                    roots corrected from the classical lexica
  morph_readings.json
                    words whose reading is fixed or preferred by rule
  morph_lemma_freq.tsv
                    how often Kashshaf has each lemma, for the share stored
                    with a tied reading
```

The folders under `data/` start empty. Put your texts into the raw folders
for whichever sources you use and leave the others empty. Nothing under
`data/` or `metadata/sources/` is tracked by git.

## Setup

You will need:

- **Python 3.11.**
- **An NVIDIA GPU with CUDA.** Morphology runs a BERT model. Without a GPU it
  runs on the CPU, which is fine for a few books and very slow for many.
- **Rust**, through [rustup](https://rustup.rs), to compile the indexer.
- **A Java JDK, version 21 or later,** only if you extract texts from Shamela.
- **Adequate disk space (~300GB).** CAMeL Tools will take at least 1 GB, raw files can take up to 30-40GB, processed up to 220GB, and final indices and databases around 10 GB.

```
python -m venv venv
venv\Scripts\activate                     (on Linux or macOS: source venv/bin/activate)
pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cu121
pip install -r requirements.txt
camel_data -i disambig-bert-unfactored-msa
mkdir data\morphology
curl -L -o data\morphology\camel_morph_msa_v1.0.db https://github.com/CAMeL-Lab/camel_morph/raw/main/official_releases/lrec-coling2024_release/databases/camel-morph-msa/camel_morph_msa_v1.0.db
cd indexer && cargo build --release && cd ..
python tests/run_sample.py
```

The `curl` line fetches the morphology database, 85 MB.
[Camel Morph MSA v1.0](https://github.com/CAMeL-Lab/camel_morph) © 2024 by
[New York University Abu Dhabi](https://nyuad.nyu.edu) is licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). A corpus built with
it should carry the same notice, and the notice for `morph_supplement.tsv`
given under [License](#license).

`run_sample.py` runs every stage on a few pages from each source, in a
temporary folder. If it ends with `ok`, your setup works.

The commands below are written for Windows. On Linux or macOS, use forward
slashes and the same arguments.

### Configuration

Paths that differ between machines live in `config.toml`. Copy
`config.example.toml` to that name and fill in what you use. Every key is
optional, and a command-line argument always overrides it.

| key | meaning | default |
|---|---|---|
| `paths.data` | where raw texts and build output live | `data` |
| `paths.metadata` | where `books.tsv` and `sources/` live | `metadata` |
| `morphology.database` | the morphology database: a `.db` file, or the name of one CAMeL Tools installs | `data/morphology/camel_morph_msa_v1.0.db` |
| `sources.shamela` | your Shamela folder | none |
| `sources.ahlbayt` | the Ahl al-Bayt app's `backend` folder | none |

To use a configuration file somewhere else, put its path in the environment
variable `KASHSHAF_CONFIG`.

## Stage 1: Extract texts

The pipeline comes with extractors for Shamela and Maktabat Ahl al-Bayt, and it also has an OpenITI downloader.

**OpenITI.** `extract/fetch_openiti.py` downloads texts by version URI from
OpenITI's GitHub repositories. You can also copy files from an OpenITI
release on [Zenodo](https://zenodo.org/records/17767721).

```
python extract\fetch_openiti.py --uris 0630IbnCunayn.Diwan.JK007597-ara1
python extract\fetch_openiti.py --uri-file my_texts.txt
```

**Shamela.** This needs an installed copy of the Shamela library (version 4)
and a Java JDK, version 21 or later. Set `sources.shamela` in `config.toml`, then:

```
python extract\shamela\extract_indices.py
python extract\shamela\build_jsons.py
```

The first command exports Shamela's search indices to `data/shamela_export/`,
about 17 GB for the whole library. The second joins them with its databases
and writes one JSON per book to `data/raw/shamela/`. Both accept
`--test-single-book`. The exporter reads Shamela's indices with the Lucene jars
that the install ships in `app/lucene/`, so it follows Shamela's own updates. An
install without them is read with the Lucene 10.4 jars in `extract/shamela/lib/`
(Apache License 2.0).

**Ahl al-Bayt library.** This needs the Maktabat Ahl al-Bayt desktop app,
with its books downloaded, and `sources.ahlbayt` set in `config.toml`. The
extractor reads the app's own databases. It writes one JSON per work to `data/raw/ahlbayt/`, and the library's catalogue
record for each work to `metadata/sources/ahlbayt.xlsx`. By default it takes
works in Arabic by authors who died by 1348 AH, but this can be changed in `extract/ab_extractor.py` or as an argument with `--max-death-ah`.

```
python extract\ab_extractor.py
python extract\ab_extractor.py --dry-run          (selection and metadata only)
```

**Nusus.** Copy the TEI files and `text_contrib.csv` from the
[nusus](https://github.com/ammusto/nusus) repository into `data/raw/nusus/`.

## Stage 2: Metadata

```
python scripts\collect_metadata.py
```

This writes one table per source to `metadata/sources/`, using the metadata provided by each. The OpenITI table comes from OpenITI's release
metadata, which is downloaded from Zenodo the first time you run it.

It then writes `metadata/books.tsv`, the master that the build reads, with
one row per book. A new book gets the next free `id`, `in_corpus = 1`, and its
title, author and death date from the source. Books by an author the master
already knows receive that author's `author_id`. Rows that already exist are
never changed, so you can run this again after adding texts without impacting existing data.

You can build from this file straight away. The following edits are optional, and can
be made manually before or after a build:

1. **Remove duplicates.** If the same work arrives from two sources, set
   `in_corpus` to `0` on the copy you do not want. The row stays and the
   book is skipped. Nothing removes duplicates for you.
2. **Merge authors.** An author who arrives from two sources under different
   names gets two `author_id`s. Give those rows the same `author_id` and
   `author_name`.
3. **Add genres.** Fill in `genre_id` and `genre` to classify the books in
   `metadata.db`. No source supplies a usable genre list, so they start blank. Each
   `genre_id` must always carry the same `genre` name.
4. **Correct what you like,** such as titles, author names and death dates.
   Each `author_id` must always carry the same `author_name`.

Treat `id` as permanent once a corpus is in use and cannot be updated without rebuilding. The full list of columns is in section 2.2 of the
[data model](docs/CORPUS_DATA_MODEL.md).

If you already have a master from an earlier build, put it in `metadata/`
before running this stage. Only books it does not list will be added.

Two more files may sit beside `books.tsv`: `persons.tsv`, with one row a
person, and `book_persons.tsv`, which says who wrote each book. This stage
does not write them and a build does not need them; when they are there, the
build loads them into `metadata.db`. All three are plain tab-separated text.

```
python scripts\metadata_tables.py check                  (validate the files)
python scripts\metadata_tables.py to-xlsx my.xlsx        (a workbook to edit)
python scripts\metadata_tables.py from-xlsx my.xlsx      (write the files back from it)
```

## Stage 3: Convert to canonical JSON

```
python scripts\kashshaf_pipeline.py
```

Every raw file whose row has `in_corpus = 1` becomes
`data/canonical/<corpus>.<original_id>.json`, with its pages and headings in
one shared JSON format. OpenITI's mARkdown is split into pages and its headings
are converted. Nusus TEI is read page by page. Shamela and Ahl al-Bayt texts
already have pages, and their headings are preserved. Shamela's contents entries that no page marks are carried beside the page as `toc_only`, for the table of contents. Every page then goes through the same cleaner, which
removes markup, editorial markers, Latin text and stray symbols, and keeps
the Arabic exactly as written. The cleaner's steps are listed in section 3.4
of the data model.

A page of more than 3,000 words is not a real page: the source left its page
breaks out. Such a page is cut into pages of about 300 words, and its book is
marked as not paginated. `data/page_guard_report.tsv` lists the books this
changed.

```
python scripts\check_canonical.py
```

This checks the canonical folder before anything is tagged from it: that every
book is there once, that each file is well formed, and that nothing the cleaner
removes is left. It changes nothing, and writes its findings to
`data/canonical_check.txt`.

## Stage 4: Morphology

```
python scripts\process_batch.py --all --input-dir data\canonical --output-dir data\processed
```

Each page is tokenised, and every word is tagged with its lemma, root, part of
speech, case, number, gender and clitics. CAMeL Tools' BERT model for Modern
Standard Arabic predicts the tags, and the Camel Morph MSA database supplies
the lemma and root. A word the database has an entry for always gets one of
its entries. A word it has no entry for is first retried under a modern
spelling (`شئ` as `شيء`, `جايز` as `جائز`), then looked up in the override
files, the supplement and the name list, then respelt once more or read with
a particle written onto it (`ياقوم`, `لايجوز`), and otherwise stored as a
guess: the word itself as lemma, no root, and BERT's own tags. Every token
records where its analysis came from, in the JSONL (`src`) and in `corpus.db`
(`token_definitions.source_id`).

Often several entries of the database fit the predicted tags equally well. One
is taken, and the token also records the others as `alt`: each other lemma and
root that scored as high. The build keeps them in `corpus.db`, so a search can
offer them.

`morph_overrides.json` contains 5 hand-written analyses for words such as `ثنا`, an abbreviation of `حدثنا` that no database lists.

`morph_overrides_auto.json` contains 23 closed-class words the database lacks, such as `ياليت`, with the analysis the tagger most often gave them in an earlier corpus.

`morph_supplement.tsv` lists words the database lacks, such as `محذوف`, with their lemma, root and part of speech. `morph_names.tsv` lists proper names it lacks. Both are looked up with and without the word's clitics.

`morph_root_patches.json` replaces the database's root for a handful of lemmas where it is wrong, such as `يد`. `morph_root_lexica.tsv` does the same for 256 roots that the classical lexica correct. The tagger applies both as it runs. You can also write a copy of the database with both applied, and tag from it by naming the copy as `[morphology] database` in `config.toml`:

```
python scripts\correct_database.py data\morphology\camel_morph_msa_v1.0.db data\morphology\corrected.db
```

`morph_readings.json` fixes the reading of words the tagger habitually gets wrong. It keeps the tagger from reading `ابي`, `ابو` and `ابا` as proper names, turns `ابي` into the name `أبي` before `بن`, and names the lemma that wins a tie for 23 words such as `الاخرة`.

### Growing the lists

The lists can grow after the corpus has been tagged. A token the database had
no entry for keeps BERT's prediction, so it can be decided again without the
model:

```
python scripts\apply_lists.py --report
python scripts\apply_lists.py --output-dir data\processed-next
```

The lists themselves are filled from a survey of the tagged corpus:

```
python scripts\survey_words.py
python scripts\grow_lists.py --report
python scripts\grow_lists.py --roots-dir <folder of word#root files>
```

`survey_words.py` lists every distinct word with its count, how often it stands
where names stand, and whether the database has an entry for it. `grow_lists.py`
turns the words with no entry into name rows (by position, and nisbas) and,
given a word-to-root list, into `derived` supplement rows. Rows you write above
the marker line in either file are kept and take precedence.

`--report` on `apply_lists.py` counts what would change and writes nothing. The second form
writes every book to a new folder with the lists applied; build the databases
and indices from that folder. Tokens that came from the database, and the
number of tokens on every page, never change.

```
python scripts\build_corpus.py 1.0.0 --from sqlite --processed data\processed-next
```

If a book's canonical file is lost, `scripts\canonical_from_processed.py
--book <id>` rebuilds it from the page bodies kept in its JSONL. The rebuilt
file is enough to tag the book again. It does not carry the cleaner's stamp,
so `check_canonical.py` reports it.

Both override files apply only to a word the database has no entry for, and the hand-written file takes precedence. The result is one JSONL file per book, named by its `id`, with one line per page.

This stage takes some time. With six processes it handles about 5,000 to 14,000 words a
second depending on the text (unvowelled OpenITI texts are the slowest), which is about two days for the
entire Kashshāf corpus of roughly 1.2B words on a 6-core CPU and one 12 GB GPU. It records its
progress in `data/processing_progress.json`, so an interrupted run continues from
where it stopped: run the same command again. Everything it prints also goes to
`data/processing_progress.log` with the time (`--log-file` to move it). A book
that fails, or that a dead worker left half done, is tried again within the same
run, up to `--passes` times (5 by default).

## Stage 5: Build databases and indices

The build command runs every step of stages 3 to 5 in order:

```
python scripts\build_corpus.py 1.0.0
```

It starts by checking `books.tsv`, and stops with a list of the rows to
fix if anything the build needs is missing. When it finishes,
`data/build/1.0.0/` contains:

| file | content |
|---|---|
| `corpus.db` | every page as a compressed list of tokens, and every distinct token analysis |
| `metadata.db` | books, authors, genres, persons and who wrote what, from the metadata files |
| `tantivy_index/` | the search index, one document per page |
| `boundary_index/` | a small index for phrases that run across a page break |
| `toc.db` | every heading, for tables of contents |

Each step records itself in `data/build/<version>/.build_state.json`, so a
build that stops partway resumes from the step that failed.

```
python scripts\build_corpus.py 1.0.0 --list             (show the steps and what is done)
python scripts\build_corpus.py 1.0.0 --from indexer     (start at a later step)
python scripts\build_corpus.py 1.0.0 --books 812 813    (tag only these books and add them to the build)
python scripts\build_corpus.py 1.0.0 --only metadata    (reload metadata.db after editing books.tsv)
```

Editing the metadata never requires morphology to run again. Reloading
`metadata.db` is enough for titles, authors and genres. A book's century is
worked out from its death date; the `century_ah` column is used only for a
book with no date. If you
changed a death date, which sets the order of search results, or `in_corpus`,
also rebuild the indices:

```
python scripts\build_corpus.py 1.0.0 --from indexer --force
```

`--books` adds to a build that already exists in that version's folder. To
release the result as a new version, copy the previous version's folder to
the new name first and run `--books` there.

A change that moves page boundaries, such as re-downloading an OpenITI text,
changes the page numbers that citations rely on. Give that build a new major
version. Adding books is a minor version.

## Tests

```
python -m pytest tests -q
```

The tests cover the cleaner, the OpenITI converter, the page guard, the
morphology rules and lists, the Ahl al-Bayt extractor, the nusus converter
and the metadata checks. With the nusus TEI in place, the converter is also
checked against the 69 nusus texts as they appear in Kashshaf.

`tests/run_sample.py` runs the pipeline itself on `tests/sample/`, which has
the same folders as `data/` and `metadata/` and a short excerpt from each
source:

```
python tests\run_sample.py                             (all four sources)
python tests\run_sample.py --corpora openiti nusus     (only these)
python tests\run_sample.py --extract                   (also try the extractors)
```

With `--extract`, each extractor runs on one text using the paths in
`config.toml`. A source that is not available on your machine is reported as
skipped, and does not fail the run.

Three tools work on the tables and on a finished build:

```
python tools\build-sample.py data\sample-5.0                 (a corpus of 77 tagged books, built in seconds)
python tools\counts-to-books.py data\build\5.0.0 --write   (the build's page, token and part counts into books.tsv)
python tools\person-short-names.py --write                  (fills name_ar_short in persons.tsv where it is empty)
```

The app's engine tests read the sample (`KASHSHAF_SAMPLE_DIR`).

## License

MIT, see [LICENSE](LICENSE), with one exception.

`morph_supplement.tsv` is under the
[GNU General Public License version 2](https://www.gnu.org/licenses/old-licenses/gpl-2.0.html).
Its `derived` and `unattested` rows take their roots from a word-to-root list
that combines two works:

- [Sarf](https://github.com/alsaydi/sarf), a database of Arabic words and
  their roots compiled by Abdalaziz Alsaydi. MIT License, Copyright (c) 2021
  Abdalaziz Alsaydi.
- [Arramooz](https://github.com/linuxscout/arramooz), an Arabic dictionary for
  morphological analysis, whose noun list was made by Taha Zerrouki. GNU
  General Public License version 2.

A corpus built with that file stores roots taken from it (the tokens marked
`derived`), so it should credit both works and carry the GPL notice for them,
beside the Camel Morph notice.
