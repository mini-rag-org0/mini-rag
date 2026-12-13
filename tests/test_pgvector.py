"""Integration check for PGVectorProvider against a real pgvector container.

Verifies: search returns the right neighbours and scores, and Postgres uses
the HNSW index for the search query. Run from mini-rag/src.
"""
import asyncio
import os
import random
import sys

sys.path.insert(0, os.getcwd())
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from stores.vectordb.providers.PGVectorProvider import PGVectorProvider  # noqa: E402

URL = "postgresql+asyncpg://postgres:testpw@127.0.0.1:55432/postgres"
DIM, N = 8, 300
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}")


async def main():
    engine = create_async_engine(URL)
    db = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with db() as s:
        await s.execute(text("DROP TABLE IF EXISTS collection_8_1"))
        await s.execute(text("DROP TABLE IF EXISTS chunks"))
        await s.execute(text("CREATE TABLE chunks (chunk_id serial PRIMARY KEY)"))
        await s.execute(text(f"INSERT INTO chunks SELECT generate_series(1, {N})"))
        await s.commit()

    for method in ("cosine", "dot"):
        p = PGVectorProvider(db_client=db, default_vector_size=DIM, distance_method=method, index_threshold=100)
        await p.connect()
        await p.create_collection("collection_8_1", embedding_size=DIM, do_reset=True)

        random.seed(1)
        vecs = [[random.uniform(-1, 1) for _ in range(DIM)] for _ in range(N)]
        if method == "dot":  # normalise so dot == cosine and ranking is comparable
            vecs = [[x / sum(y * y for y in v) ** 0.5 for x in v] for v in vecs]
        await p.insert_many("collection_8_1", texts=[f"doc{i}" for i in range(N)], vectors=vecs,
                            metadata=[{"file_name": f"f{i}.pdf", "page_start": i % 7 + 1} for i in range(N)],
                            record_ids=list(range(1, N + 1)))

        check(f"[{method}] HNSW index created after {N} rows", await p.is_index_existed("collection_8_1"))

        hits = await p.search_by_vector("collection_8_1", vecs[42], limit=5)
        check(f"[{method}] exact vector is top hit", hits and hits[0].text == "doc42",
              f"(top={hits[0].text if hits else None}, score={hits[0].score:.4f})" if hits else "")
        check(f"[{method}] top score ~1.0", hits and abs(hits[0].score - 1.0) < 1e-4)
        check(f"[{method}] metadata comes back with the hit",
              hits and hits[0].metadata == {"file_name": "f42.pdf", "page_start": 42 % 7 + 1},
              f"(metadata={hits[0].metadata if hits else None})")
        check(f"[{method}] scores sorted high->low", all(hits[i].score >= hits[i + 1].score for i in range(len(hits) - 1)))

        # Ask the planner how it runs the exact search SQL; force index use to be
        # judged fairly on a tiny table (with 300 rows a seq scan can be cheaper).
        op = "<#>" if method == "dot" else "<=>"
        vec = "[" + ",".join(map(str, vecs[42])) + "]"
        async with db() as s:
            await s.execute(text("SET enable_seqscan = off"))
            plan = (await s.execute(text(
                f"EXPLAIN SELECT text, 1 - (vector {op} CAST(:v AS vector)) AS score FROM collection_8_1 "
                f"ORDER BY (vector {op} CAST(:v AS vector)) ASC LIMIT 5"), {"v": vec})).scalars().all()
            old_plan = (await s.execute(text(
                "EXPLAIN SELECT text, 1 - (vector <=> :v) AS score FROM collection_8_1 "
                "ORDER BY score DESC LIMIT 5"), {"v": vec})).scalars().all()
        plan_s, old_s = " | ".join(plan), " | ".join(old_plan)
        check(f"[{method}] new query uses the HNSW index", "collection_8_1_vector_idx" in plan_s)
        if method == "cosine":
            check("[cosine] old query could NOT use the index (confirms the bug)",
                  "collection_8_1_vector_idx" not in old_s)

    await engine.dispose()


asyncio.run(main())
print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
