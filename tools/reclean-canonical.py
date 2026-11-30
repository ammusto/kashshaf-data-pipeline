"""Run the present cleaner over a canonical folder in place.

    reclean-canonical.py <canonical folder> [processes]

The cleaner applied twice gives what it gives once, so on a folder the present
cleaner made this changes nothing. After a rule is added that works on text
already cleaned (a space between two headings that touch), it brings the folder
up to date in a few minutes, without converting from the raw files again. Only
files that change are written, in the form the conversion writes them. Run
`scripts/check_canonical.py` afterwards.
"""
import sys, json, pathlib, multiprocessing
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "scripts"))


def reclean(path):
    from body_clean import clean_body_v2
    j = json.load(open(path, encoding="utf-8"))
    changed = 0
    for part in j.get("parts", []):
        for page in part.get("pages", []):
            body = page.get("body")
            if body:
                new = clean_body_v2(body)
                if new != body:
                    page["body"] = new; changed += 1
    if changed:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(j, f, ensure_ascii=False, indent=2)
    return path, changed


def main():
    folder = pathlib.Path(sys.argv[1]); procs = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    with multiprocessing.Pool(procs) as pool:
        done = pool.map(reclean, [str(p) for p in sorted(folder.glob("*.json"))], chunksize=8)
    hit = [(p, n) for p, n in done if n]
    print(f"{len(done):,} files; {len(hit):,} changed, {sum(n for _, n in hit):,} pages")
    for p, n in sorted(hit, key=lambda x: -x[1])[:10]:
        print(f"   {n:>6}  {pathlib.Path(p).name}")


if __name__ == "__main__":
    main()
