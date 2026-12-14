"""Score the live bot on a fixed question set.

Usage (from the mini-rag folder):
  python tests/eval/run_eval.py --label baseline
  python tests/eval/run_eval.py --label after-fix --set tests/eval/legal_kw.json

For every question it measures:
  retrieval  - did the top-k search results contain the right article (file + evidence phrase)?
  answer     - does the bot's answer contain the expected facts?
  refusal    - for questions NOT covered by the documents: did the bot say so instead of inventing?
  language   - for English questions: did the bot answer in English?
Results are printed and saved to tests/eval/results/<timestamp>-<label>.json, so runs can be compared.
Needs MINIRAG_API_KEY (set by: .\\tools\\minirag.ps1 setup-key).
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

import httpx

HERE = Path(__file__).parent

REFUSAL_MARKERS = [
    # Arabic (normalized form)
    "لا يوجد", "لا توجد", "ما في", "مافي", "لم يرد", "لم ترد", "لا تتوفر", "لا يتوفر", "غير متوفر", "غير موجود",
    "لا تحتوي", "لا يحتوي", "لا تتضمن", "لا يتضمن", "لم اجد", "ما لقيت", "لا اعرف", "ما بعرف", "ليس لدي",
    "لم تذكر", "لم يذكر", "لا تذكر", "لا يذكر", "ما ذكر", "ما فيه", "ما في معلومات", "لا تشير", "لم تشر",
    "خارج نطاق", "ليست متوفره", "ليست متاحه", "غير متاحه", "ما عندي معلومات", "ما عندي اي معلومات",
    "لا تتوفر لدي", "لا املك معلومات", "ليس لدي معلومات",
    "المستندات المتوفره لا تتضمن", "المستندات المتوفره ما تتضمن", "المستندات المتوفره ما فيها",
    "المستندات المتوفره لا تحتوي", "do not cover", "does not cover", "don't cover",
    # English
    "not contain", "no information", "not mentioned", "does not", "doesn't", "not provided", "not available",
    "unable to find", "couldn't find", "could not find", "not include", "not covered", "no mention",
]


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "").lower()
    t = re.sub(r"[ً-ْٰـ]", "", t)          # diacritics, tatweel
    t = re.sub(r"[أإآٱ]", "ا", t).replace("ى", "ي").replace("ة", "ه")
    t = re.sub(r"[^\w\s]", " ", t)                               # punctuation -> space
    return " ".join(t.split())


def api_key() -> str:
    key = os.environ.get("MINIRAG_API_KEY")
    if not key and sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                key = winreg.QueryValueEx(k, "MINIRAG_API_KEY")[0]
        except OSError:
            pass
    if not key:
        sys.exit("MINIRAG_API_KEY is not set. Run: .\\tools\\minirag.ps1 setup-key")
    return key


def is_english(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    latin = sum("a" <= c.lower() <= "z" for c in letters)
    return bool(letters) and latin / len(letters) > 0.6


def score_answer(q, row):
    na = norm(row["answer"])
    # whole words only: "ما في" must not match inside "اما في شهر رمضان"
    row["refused"] = any(f" {norm(m)} " in f" {na} " for m in REFUSAL_MARKERS)
    if q.get("unanswerable"):
        row["answer_ok"] = row["refused"]
    else:
        row["missing"] = [g for g in q["must"] if not any(norm(alt) in na for alt in g)]
        row["answer_ok"] = not row["missing"]
    if q.get("lang") == "en":
        row["language_ok"] = is_english(row["answer"])


def summarize(rows):
    answerable = [r for r in rows if "retrieval_ok" in r]
    unans = [r for r in rows if "retrieval_ok" not in r]
    en = [r for r in rows if "language_ok" in r]
    pct = lambda n, d: f"{n}/{d} ({100 * n // d if d else 0}%)"
    return {
        "retrieval_hit@k": pct(sum(r["retrieval_ok"] for r in answerable), len(answerable)),
        "mrr": round(sum(1 / r["retrieval_rank"] for r in answerable if r["retrieval_rank"]) / max(len(answerable), 1), 3),
        "answer_correct": pct(sum(r["answer_ok"] for r in answerable), len(answerable)),
        "refused_when_not_in_docs": pct(sum(r["answer_ok"] for r in unans), len(unans)),
        "refused_wrongly": pct(sum(r["refused"] for r in answerable), len(answerable)),
        "english_reply_to_english": pct(sum(r["language_ok"] for r in en), len(en)),
        "avg_seconds": round(sum(r["seconds"] for r in rows) / max(len(rows), 1), 1),
    }


def rescore(path, qset):
    """Re-apply the current scoring rules to a saved run (no API calls)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    by_id = {q["id"]: q for q in qset["questions"]}
    for row in data["rows"]:
        score_answer(by_id[row["id"]], row)
    data["summary"] = summarize(data["rows"])
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"rescored {path}")
    for k, v in data["summary"].items():
        print(f"  {k:28} {v}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default=str(HERE / "legal_kw.json"))
    ap.add_argument("--label", default="run")
    ap.add_argument("--base", default="https://ibrahem-basem.duckdns.org")
    ap.add_argument("--project", type=int, default=2)
    ap.add_argument("--k", type=int, default=5, help="how many search results count as 'retrieved'")
    ap.add_argument("--only", default="", help="comma-separated question ids to run")
    ap.add_argument("--rescore", default="", help="re-score a saved results file instead of calling the API")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    qset = json.loads(Path(args.set).read_text(encoding="utf-8"))
    if args.rescore:
        return rescore(args.rescore, qset)
    questions = qset["questions"]
    if args.only:
        wanted = set(args.only.split(","))
        questions = [q for q in questions if q["id"] in wanted]

    headers = {"X-API-Key": api_key()}
    rows = []
    with httpx.Client(base_url=args.base, headers=headers, timeout=180) as c:
        for q in questions:
            row = {"id": q["id"], "q": q["q"]}
            t0 = time.time()

            if not q.get("unanswerable"):
                r = c.post(f"/api/v1/nlp/index/search/{args.project}", json={"text": q["q"], "limit": args.k})
                r.raise_for_status()
                hits = r.json().get("results") or []
                ev = norm(q["evidence"])
                rank = next((i + 1 for i, h in enumerate(hits)
                             if q["file"].lower() in str((h.get("metadata") or {}).get("file_name", "")).lower()
                             and ev in norm(h.get("text", ""))), None)
                row["retrieval_rank"] = rank
                row["retrieval_ok"] = rank is not None
                row["top_files"] = [str((h.get("metadata") or {}).get("file_name", "?")) for h in hits]

            r = c.post(f"/api/v1/nlp/index/answer/{args.project}", json={"text": q["q"], "limit": args.k})
            r.raise_for_status()
            body = r.json()
            answer = body.get("answer") or ""
            row["answer"] = answer
            row["sources"] = [f'{s.get("file_name")} p.{s.get("page_start")}' for s in body.get("sources", [])]
            score_answer(q, row)
            row["seconds"] = round(time.time() - t0, 1)
            rows.append(row)

            marks = []
            if "retrieval_ok" in row:
                marks.append(f"R:{'✔' if row['retrieval_ok'] else '✘'}{row['retrieval_rank'] or ''}")
            marks.append(f"A:{'✔' if row['answer_ok'] else '✘'}")
            if "language_ok" in row:
                marks.append(f"EN:{'✔' if row['language_ok'] else '✘'}")
            print(f"{q['id']:4} {' '.join(marks):18} {row['seconds']:5}s  {q['q'][:60]}")
            if not row["answer_ok"]:
                print(f"       answer: {answer[:160].replace(chr(10), ' ')}")

    summary = summarize(rows)
    print("\nSUMMARY")
    for k, v in summary.items():
        print(f"  {k:28} {v}")

    out = HERE / "results"
    out.mkdir(exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    path = out / f"{stamp}-{args.label}.json"
    path.write_text(json.dumps({"label": args.label, "k": args.k, "summary": summary, "rows": rows},
                               ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nsaved {path}")


if __name__ == "__main__":
    main()
