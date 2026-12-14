"""Pick a 1,000-document slice of EnterpriseRAG-Bench (Google Drive, Confluence, Jira).

The slice holds every gold document of the questions that only need those three
sources, plus random documents from the same sources as distractors, so the
questions stay answerable and the search still has to find the right file.

Input : the official release files in <bench>/zips (questions.jsonl, *_slice_*.zip)
Output: <bench>/docs/<doc files>.txt   documents ready to upload
        <bench>/selection.json        chosen questions and document ids

Usage:
    python tests/eval/enterprise/prepare.py --bench "D:/projects/mini-rag-main/enterprise-bench"
"""
import argparse
import json
import random
import re
import zipfile
from pathlib import Path

SOURCES = {"google_drive", "confluence", "jira"}
DOC_ID = re.compile(r"(dsid_[0-9a-f]{32})")


def clean(text: str) -> str:
    # Some exports contain the two characters "\n" instead of real line breaks,
    # which turns a whole document into one line the splitter cannot cut.
    text = text.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", " ")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", required=True, help="folder holding zips/")
    ap.add_argument("--total", type=int, default=1000, help="documents in the slice")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    bench = Path(args.bench)
    questions = [json.loads(line) for line in (bench / "zips" / "questions.jsonl").open(encoding="utf-8")]

    answerable = [q for q in questions
                  if q["expected_doc_ids"] and q["source_types"] and set(q["source_types"]) <= SOURCES]
    not_found = [q for q in questions if q["question_type"] == "info_not_found"]
    gold = {d for q in answerable for d in q["expected_doc_ids"]}

    # every document of the three sources: id -> (zip, member)
    index = {}
    for z in sorted((bench / "zips").glob("*_slice_*.zip")):
        if not any(z.name.startswith(s) for s in SOURCES):
            continue
        with zipfile.ZipFile(z) as f:
            for name in f.namelist():
                m = DOC_ID.search(name)
                if m and name.endswith(".txt"):
                    index[m.group(1)] = (z, name)

    missing = gold - index.keys()
    if missing:
        raise SystemExit(f"{len(missing)} gold documents not found in the zips, e.g. {sorted(missing)[:3]}")

    rng = random.Random(args.seed)
    others = sorted(index.keys() - gold)
    distractors = rng.sample(others, max(0, args.total - len(gold)))
    chosen = sorted(gold) + sorted(distractors)

    out = bench / "docs"
    out.mkdir(exist_ok=True)
    for old in out.glob("*.txt"):
        old.unlink()
    by_zip = {}
    for doc_id in chosen:
        z, name = index[doc_id]
        by_zip.setdefault(z, []).append(name)
    titles = {}
    for z, names in by_zip.items():
        with zipfile.ZipFile(z) as f:
            for name in names:
                text = clean(f.read(name).decode("utf-8", errors="replace"))
                source = name.split("/")[0]
                file_name = Path(name).name  # dsid_<id>__<slug>.txt (no folders: never trust archive paths)
                (out / f"{source}__{file_name}").write_text(text, encoding="utf-8")
                titles[DOC_ID.search(name).group(1)] = text.split("\n", 1)[0][:200]

    selection = {
        "seed": args.seed,
        "documents": len(chosen),
        "gold_documents": len(gold),
        "questions": [q["question_id"] for q in answerable],
        "not_found_questions": [q["question_id"] for q in not_found],
        "titles": titles,
    }
    (bench / "selection.json").write_text(json.dumps(selection, indent=1), encoding="utf-8")
    sizes = [p.stat().st_size for p in out.glob("*.txt")]
    print(f"questions: {len(answerable)} answerable + {len(not_found)} not-in-docs")
    print(f"documents: {len(chosen)} ({len(gold)} gold + {len(distractors)} distractors), "
          f"{sum(sizes) / 1e6:.1f} MB, written to {out}")


if __name__ == "__main__":
    main()
