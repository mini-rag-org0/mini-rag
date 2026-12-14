"""Ask the EnterpriseRAG-Bench questions to the live bot and score them.

Scores (no extra API key needed):
  doc_hit@k      at least one gold document among the answer's k sources
  doc_recall@k   share of gold documents found (questions can need several)
  fact_match     rough share of answer_facts whose key terms (numbers, names,
                 identifiers) appear in the answer - a cheap stand-in for a judge
  refused        the bot said the documents don't cover it (right for "not found")

With --judge and OPENAI_API_KEY set on this computer, an OpenAI model also
grades every answer against the gold answer and facts (correct yes/no and
fact completeness), like the official benchmark.

Writes tests/eval/results/<stamp>-enterprise-<label>.json and an
answers .jsonl in the official format ({"question_id","answer","document_ids"}).

Usage:
    python tests/eval/enterprise/run.py --bench "D:/projects/mini-rag-main/enterprise-bench" --label baseline
"""
import argparse
import collections
import concurrent.futures as cf
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_eval import REFUSAL_MARKERS, api_key, norm  # noqa: E402

DOC_ID = re.compile(r"dsid_[0-9a-f]{32}")
STOP = set("""a an the of to in on for and or with by from at as is are was were be been this that these those it its
which who whom what when where how why not no yes can could should would will may might must do does did has have had
than then into over under about after before during per via new also only any all each other such their there they them
our we you your he she his her if but so""".split())
EXTRA_REFUSALS = ["not mentioned", "no information", "not specified", "not provided", "does not include",
                  "do not include", "does not contain", "do not contain", "not covered", "cannot find",
                  "could not find", "couldn't find", "no mention", "not available in the",
                  "do not specify", "does not specify", "do not state", "does not state", "do not mention",
                  "does not mention", "do not provide", "does not provide"]


def key_terms(fact: str) -> list:
    """Words that must appear for a fact to count: numbers, identifiers, names."""
    tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9_./%:-]*[A-Za-z0-9%]|\d", fact)
    keys = [t for t in tokens if re.search(r"\d|[_./:]|[a-z][A-Z]|^[A-Z]{2,}", t)]
    if not keys:
        keys = [t for t in tokens if len(t) > 3 and t.lower() not in STOP]
    return [k.lower().rstrip(".") for k in keys]


def fact_supported(fact: str, answer: str) -> bool:
    keys = key_terms(fact)
    if not keys:
        return False
    a = answer.lower()
    found = sum(1 for k in keys if k in a)
    return found / len(keys) >= 0.6


def refused(answer: str) -> bool:
    # Only the opening counts: a full answer may still say "X is not specified" about a detail.
    na = f" {norm(answer[:160])} "
    return any(f" {norm(m)} " in na for m in list(REFUSAL_MARKERS) + EXTRA_REFUSALS)


JUDGE_PROMPT = """You grade an answer from a company-knowledge assistant.

Question: {question}
Gold answer: {gold}
Facts a complete answer should contain:
{facts}

Assistant's answer:
{answer}

Return JSON only: {{"correct": true/false, "facts_supported": [true/false for each fact, in order]}}.
"correct" means the answer is factually consistent with the gold answer and answers the question
(extra correct detail is fine; a refusal or a contradiction is not correct)."""


def judge(client, model, q, answer):
    if not q.get("answer_facts"):
        return None
    facts = "\n".join(f"{i + 1}. {f}" for i, f in enumerate(q["answer_facts"]))
    r = client.chat.completions.create(
        model=model, response_format={"type": "json_object"},
        messages=[{"role": "user", "content": JUDGE_PROMPT.format(
            question=q["question"], gold=q["gold_answer"], facts=facts, answer=answer)}])
    out = json.loads(r.choices[0].message.content)
    sup = out.get("facts_supported") or []
    return {"correct": bool(out.get("correct")),
            "completeness": sum(bool(x) for x in sup) / max(len(q["answer_facts"]), 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", required=True)
    ap.add_argument("--project", type=int, default=3)
    ap.add_argument("--base", default="https://ibrahem-basem.duckdns.org")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--label", default="run")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--limit", type=int, default=0, help="only the first N questions (quick check)")
    ap.add_argument("--judge", action="store_true", help="grade with OpenAI (needs OPENAI_API_KEY here)")
    ap.add_argument("--judge-model", default="gpt-4.1-mini")
    ap.add_argument("--rescore", default="", help="re-score a saved results .json (no questions asked)")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    bench = Path(args.bench)
    sel = json.loads((bench / "selection.json").read_text(encoding="utf-8"))
    allq = {q["question_id"]: q for q in map(json.loads, (bench / "zips" / "questions.jsonl").open(encoding="utf-8"))}
    ids = sel["questions"] + sel["not_found_questions"]
    if args.limit:
        ids = ids[:args.limit]

    client = None
    if args.judge:
        if not os.environ.get("OPENAI_API_KEY"):
            sys.exit("--judge needs OPENAI_API_KEY set on this computer")
        from openai import OpenAI
        client = OpenAI()

    s = requests.Session()
    s.headers["X-API-Key"] = api_key()
    url = f"{args.base}/api/v1/nlp/index/answer/{args.project}"

    def ask(qid):
        q = allq[qid]
        t0 = time.time()
        for attempt in range(3):
            try:
                r = s.post(url, json={"text": q["question"], "limit": args.k}, timeout=120)
                if r.status_code == 200:
                    break
            except requests.RequestException:
                pass
            time.sleep(3 * (attempt + 1))
        else:
            return {"id": qid, "type": q["question_type"], "error": True}
        data = r.json()
        answer = data.get("answer") or ""
        doc_ids = []
        for src in data.get("sources", []):
            m = DOC_ID.search(src.get("file_name") or "")
            if m and m.group(0) not in doc_ids:
                doc_ids.append(m.group(0))
        row = {"id": qid, "type": q["question_type"], "question": q["question"], "answer": answer,
               "document_ids": doc_ids, "seconds": round(time.time() - t0, 1), "refused": refused(answer)}
        gold = q["expected_doc_ids"]
        if gold:
            found = [d for d in gold if d in doc_ids]
            row["doc_hit"] = bool(found)
            row["doc_recall"] = len(found) / len(gold)
            facts = q.get("answer_facts") or []
            row["fact_match"] = sum(fact_supported(f, answer) for f in facts) / len(facts) if facts else None
        if client:
            try:
                row["judge"] = judge(client, args.judge_model, q, answer)
            except Exception as e:  # keep the run going; report it
                row["judge_error"] = str(e)[:200]
        return row

    if args.rescore:
        data = json.loads(Path(args.rescore).read_text(encoding="utf-8"))
        rows = data["rows"]
        for r in rows:
            if not r.get("error"):
                r["refused"] = refused(r["answer"])
                q = allq[r["id"]]
                facts = q.get("answer_facts") or []
                if q["expected_doc_ids"] and facts:
                    r["fact_match"] = sum(fact_supported(f, r["answer"]) for f in facts) / len(facts)
        finish(rows, allq, args, Path(args.rescore))
        return

    rows = []
    t0 = time.time()
    with cf.ThreadPoolExecutor(args.workers) as ex:
        for i, row in enumerate(ex.map(ask, ids), 1):
            rows.append(row)
            if i % 10 == 0 or i == len(ids):
                print(f"  {i}/{len(ids)} questions  ({time.time() - t0:.0f}s)", flush=True)

    finish(rows, allq, args, None)


def finish(rows, allq, args, rescore_path):
    ans = [r for r in rows if "doc_hit" in r]
    nf = [r for r in rows if allq[r["id"]]["question_type"] == "info_not_found" and not r.get("error")]
    pct = lambda n, d: f"{n}/{d} ({100 * n / d:.0f}%)" if d else "-"
    avg = lambda xs: round(sum(xs) / len(xs), 3) if xs else None
    summary = {
        "questions": len(rows),
        "errors": sum(1 for r in rows if r.get("error")),
        f"doc_hit@{args.k}": pct(sum(r["doc_hit"] for r in ans), len(ans)),
        f"doc_recall@{args.k}": avg([r["doc_recall"] for r in ans]),
        "fact_match (approx.)": avg([r["fact_match"] for r in ans if r["fact_match"] is not None]),
        "refused_although_answerable": pct(sum(r["refused"] for r in ans), len(ans)),
        "refused_when_not_in_docs": pct(sum(r["refused"] for r in nf), len(nf)),
        "avg_seconds": avg([r["seconds"] for r in rows if "seconds" in r]),
    }
    judged = [r["judge"] for r in ans if r.get("judge")]
    if judged:
        summary["judge_correct"] = pct(sum(j["correct"] for j in judged), len(judged))
        summary["judge_completeness"] = avg([j["completeness"] for j in judged])
        summary["judge_overall (correct x completeness)"] = avg([j["correct"] * j["completeness"] for j in judged])

    by_type = collections.defaultdict(list)
    for r in ans:
        by_type[r["type"]].append(r)
    summary["by_type"] = {t: {"n": len(v), "doc_hit": pct(sum(r["doc_hit"] for r in v), len(v)),
                              "fact_match": avg([r["fact_match"] for r in v if r["fact_match"] is not None])}
                          for t, v in sorted(by_type.items())}

    print("\nSUMMARY")
    for k, v in summary.items():
        if k != "by_type":
            print(f"  {k:40} {v}")
    print("  by question type:")
    for t, v in summary["by_type"].items():
        print(f"    {t:26} n={v['n']:3}  doc_hit {v['doc_hit']:12} fact_match {v['fact_match']}")

    if rescore_path:
        rescore_path.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1),
                                encoding="utf-8")
        print(f"\nrescored {rescore_path}")
        return
    out_dir = Path(__file__).resolve().parents[1] / "results"
    out_dir.mkdir(exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M")
    path = out_dir / f"{stamp}-enterprise-{args.label}.json"
    path.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    with (out_dir / f"{stamp}-enterprise-{args.label}.answers.jsonl").open("w", encoding="utf-8") as f:
        for r in rows:
            if not r.get("error"):
                f.write(json.dumps({"question_id": r["id"], "answer": r["answer"],
                                    "document_ids": r["document_ids"]}) + "\n")
    print(f"\nsaved {path}")


if __name__ == "__main__":
    main()
