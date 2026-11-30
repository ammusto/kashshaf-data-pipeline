"""Writes morph_lemma_freq.tsv: how often the tagger chose each lemma of the
morphology database in Kashshaf, for breaking ties in place of the database's own
figures (counted on modern text; 86,798 of 102,034 lemmas have none).

    kashshaf-lemma-freq.py <corpus.db> <def_counts.npy> [processes]

Every word form the corpus took from the lexicon is looked up again, and each of
its tokens is given to the database lemma the tagger stored for it (the same
lemma and part of speech; where two database lemmas are stored alike, divided
by the database's own figures). `decided` is the part of the count that comes from forms where no other
lemma had that part of speech, so no tie-break can have shaped it.

Two ways of sharing ambiguous forms without the tagger's choice were tried and
dropped (27 November): by the lemmas' unambiguous counts (في went to وفى), and
by rounds of re-estimation (lemmas with the same forms, بِنْ and بُنّ, cannot be
told apart by counting forms). The lookups are kept in form-candidates.pkl.
"""
import sys, math, sqlite3, pathlib, collections, multiprocessing, unicodedata
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "scripts"))

_lex = None


def look(words):
    global _lex
    import morphology as m
    if _lex is None:
        _lex = m.open_lexicon(m.load_readings()[0])
    out = []
    for w in words:
        seen = {}
        for a in _lex(w):
            seen[(unicodedata.normalize("NFC", a.get("lex", "")), a.get("pos"))] = a.get("pos_lex_logprob", -99.0)
        out.append((w, sorted(seen.items())))
    return out


def main():
    import numpy as np, pickle
    db = sqlite3.connect(sys.argv[1]); counts = np.load(sys.argv[2])
    procs = int(sys.argv[3]) if len(sys.argv) > 3 else 8
    import morphology as m
    pos_name = dict(db.execute("select id, pos from pos_types")); lemma_name = dict(db.execute("select id, lemma from lemmas"))
    forms = collections.defaultdict(collections.Counter)      # word form -> (lemma, part of speech) -> tokens
    for i, surface, lemma, pos in db.execute("select id, surface, lemma_id, pos_id from token_definitions where source_id = 0"):
        forms[surface][(lemma_name[lemma], pos_name[pos])] += int(counts[i])
    words = list(forms)
    print(f"{len(words):,} word forms, {sum(sum(c.values()) for c in forms.values()):,} tokens", flush=True)
    cache = HERE.parent / "data" / "lists" / "form-candidates.pkl"
    if cache.exists():
        cands_of = pickle.load(open(cache, "rb"))
    else:
        step = 2000; cands_of = {}
        batches = [words[i:i + step] for i in range(0, len(words), step)]
        with multiprocessing.Pool(procs) as pool:
            for n, part in enumerate(pool.imap_unordered(look, batches)):
                cands_of.update(part)
                if n % 100 == 0: print(f"   {n * step:,}", flush=True)
        pickle.dump(cands_of, open(cache, "wb"))
    alone = collections.Counter(); share = collections.Counter(); camel = {}; left = 0
    for w, chosen in forms.items():
        cands = cands_of.get(w, [])
        for key, lp in cands: camel[key] = lp
        for (lemma, pos), tokens in chosen.items():
            keys = [k for k, _ in cands if k[1] == pos and m.lemma_of(k[0]) == lemma]
            if not keys: left += tokens; continue
            lone = sum(1 for k, _ in cands if k[1] == pos) == 1
            # Lemmas stored alike (the stored lemma has no vowels: بِنْ and بُنّ) divide by the
            # database's own figures, a natural log of a share of its text; equally without them.
            weight = [math.exp(lp) if lp > -90 else 0.0 for k, lp in cands if k in keys]
            if not sum(weight): weight = [1.0] * len(keys)
            for k, x in zip(keys, weight): (alone if lone else share)[k] += tokens * x / sum(weight)
    rows = sorted(camel, key=lambda k: -(alone[k] + share[k]))
    with open(HERE.parent / "morph_lemma_freq.tsv", "w", encoding="utf-8", newline="\n") as f:
        f.write("lex\tpos\tkashshaf\tdecided\tshared\tthe database's own logprob\n")
        for k in rows:
            f.write(f"{k[0]}\t{k[1]}\t{alone[k] + share[k]:.1f}\t{alone[k]}\t{share[k]:.1f}\t{camel[k]}\n")
    print(f"{len(rows):,} lemmas; decided tokens {sum(alone.values()):,.0f}; among several {sum(share.values()):,.0f}; left out {left:,}")


if __name__ == "__main__":
    main()
