"""Upload the prepared EnterpriseRAG-Bench documents to one project, then chunk and index them.

Safe to re-run: files already in the project (same name) are skipped.

Usage:
    python tests/eval/enterprise/upload.py --bench "D:/projects/mini-rag-main/enterprise-bench" --project 3
    add --index-only to skip uploading and just re-chunk + re-index
"""
import argparse
import os
import re
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_eval import api_key  # noqa: E402  (reads MINIRAG_API_KEY)


def clean_name(name: str) -> str:
    # same rule as DataController.get_clean_file_name
    return re.sub(r"[^\w.]", "", os.path.basename(name.strip())).lstrip(".")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", required=True)
    ap.add_argument("--project", type=int, default=3)
    ap.add_argument("--base", default="https://ibrahem-basem.duckdns.org")
    ap.add_argument("--chunk-size", type=int, default=1000)
    ap.add_argument("--overlap", type=int, default=150)
    ap.add_argument("--index-only", action="store_true")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    s = requests.Session()
    s.headers["X-API-Key"] = api_key()
    api = f"{args.base}/api/v1"
    p = args.project

    if not args.index_only:
        files = sorted((Path(args.bench) / "docs").glob("*.txt"))
        r = s.get(f"{api}/data/files/{p}", timeout=60)
        existing = {f["file_name"] for f in r.json().get("files", [])} if r.status_code == 200 else set()
        todo = [f for f in files if clean_name(f.name) not in existing]
        print(f"{len(files)} files prepared, {len(files) - len(todo)} already uploaded, {len(todo)} to upload")
        failed = []
        t0 = time.time()
        for i, f in enumerate(todo, 1):
            title = f.read_text(encoding="utf-8").split("\n", 1)[0].strip()[:200]
            for attempt in range(3):
                try:
                    with f.open("rb") as fh:
                        r = s.post(f"{api}/data/upload/{p}", files={"file": (f.name, fh, "text/plain")},
                                   data={"title": title}, timeout=60)
                    if r.status_code == 200:
                        break
                except requests.RequestException as e:
                    r = e
                time.sleep(2 * (attempt + 1))
            else:
                failed.append((f.name, getattr(r, "status_code", str(r))))
            if i % 50 == 0 or i == len(todo):
                rate = i / (time.time() - t0)
                print(f"  uploaded {i}/{len(todo)}  ({rate:.1f} files/s, failed {len(failed)})", flush=True)
        if failed:
            print("FAILED uploads (re-run the script to retry):", failed[:10])

    print("1/2 splitting all files into chunks (may take a few minutes)...", flush=True)
    t0 = time.time()
    r = s.post(f"{api}/data/process/{p}", timeout=900,
               json={"chunk_size": args.chunk_size, "overlap_size": args.overlap, "do_reset": 1})
    print(f"    HTTP {r.status_code} in {time.time() - t0:.0f}s: {r.text[:200]}", flush=True)
    if r.status_code != 200:
        sys.exit(1)

    print("2/2 embedding and indexing (several minutes for ~8,000 chunks)...", flush=True)
    t0 = time.time()
    r = s.post(f"{api}/nlp/index/push/{p}", json={"do_reset": 1}, timeout=900)
    print(f"    HTTP {r.status_code} in {time.time() - t0:.0f}s: {r.text[:200]}", flush=True)
    info = s.get(f"{api}/nlp/index/info/{p}", timeout=60)
    print("index info:", info.text[:300])


if __name__ == "__main__":
    main()
