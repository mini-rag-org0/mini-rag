"""File-management endpoints against a real Postgres (pgvector container on 127.0.0.1:55432).

Checks:
  - GET /api/v1/data/files/{project_id} lists each file with its clean name and chunk count
  - deleting ONE file also removes its vectors (ON DELETE CASCADE), and leaves other files alone
Run from mini-rag/src. Uses its own throwaway database "filetest".
"""
import asyncio
import os
import shutil
import sys

os.environ.update({
    "APP_NAME": "test", "APP_VERSION": "0",
    "FILE_ALLOWED_TYPE": '["text/plain"]', "FILE_MAX_SIZE": "10", "FILE_DEFAULT_CHUNK_SIZE": "1000",
    "POSTGRES_USERNAME": "x", "POSTGRES_PASSWORD": "x", "POSTGRES_HOST": "x",
    "POSTGRES_PORT": "5432", "POSTGRES_MAIN_DATABASE": "x",
    "GENERATION_BACEND": "COHERE", "EMBEDDING_BACKEND": "COHERE",
    "VECTOR_DB_BACKEND": "PGVECTOR", "VECTOR_DB_PATH": "x",
    "API_KEY": "test-key-123", "ENABLE_DOCS": "False",
})
sys.path.insert(0, os.getcwd())

from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402
from controllers import ProjectController  # noqa: E402
from models.db_schemes import Asset, DataChunk, Project, SQLAlchemyBase  # noqa: E402
from stores.vectordb.providers.PGVectorProvider import PGVectorProvider  # noqa: E402

ADMIN_URL = "postgresql+asyncpg://postgres:testpw@127.0.0.1:55432/postgres"
URL = "postgresql+asyncpg://postgres:testpw@127.0.0.1:55432/filetest"
PROJECT = 9901
KEY = {"X-API-Key": "test-key-123"}
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}")


async def setup():
    admin = create_async_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    async with admin.connect() as c:
        await c.execute(text("DROP DATABASE IF EXISTS filetest"))
        await c.execute(text("CREATE DATABASE filetest"))
    await admin.dispose()

    # NullPool: the test and the app run on different event loops, so never reuse a connection
    engine = create_async_engine(URL, poolclass=NullPool)
    async with engine.begin() as c:
        await c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await c.run_sync(SQLAlchemyBase.metadata.create_all)
    db = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with db() as s:
        s.add(Project(project_id=PROJECT))
        await s.flush()
        a = Asset(asset_project_id=PROJECT, asset_type="file", asset_name="abcdefghijkl_Report A.pdf", asset_size=2048)
        b = Asset(asset_project_id=PROJECT, asset_type="file", asset_name="mnopqrstuvwx_Notes.txt", asset_size=512)
        c = Asset(asset_project_id=PROJECT, asset_type="file", asset_name="yz0123456789_NotProcessed.pdf", asset_size=100)
        s.add_all([a, b, c])
        await s.flush()
        for i in range(3):
            s.add(DataChunk(chunk_text=f"A{i}", chunk_metadata={}, chunk_order=i + 1, chunk_project_id=PROJECT, chunk_asset_id=a.asset_id))
        for i in range(2):
            s.add(DataChunk(chunk_text=f"B{i}", chunk_metadata={}, chunk_order=i + 1, chunk_project_id=PROJECT, chunk_asset_id=b.asset_id))
        await s.commit()
        ids = {"a": a.asset_id, "b": b.asset_id, "c": c.asset_id}
        chunk_ids = (await s.execute(text("SELECT chunk_id FROM chunks ORDER BY chunk_id"))).scalars().all()

    # Index all 5 chunks as vectors, like /nlp/index/push does
    p = PGVectorProvider(db_client=db, default_vector_size=4, distance_method="cosine", index_threshold=100)
    await p.connect()
    await p.create_collection(f"collection_4_{PROJECT}", embedding_size=4, do_reset=True)
    await p.insert_many(f"collection_4_{PROJECT}", texts=[f"t{i}" for i in chunk_ids],
                        vectors=[[1.0, float(i), 0.5, 0.2] for i in chunk_ids],
                        metadata=[{} for _ in chunk_ids], record_ids=list(chunk_ids))
    return engine, db, ids


async def count_vectors(db):
    async with db() as s:
        return (await s.execute(text(f"SELECT count(*) FROM collection_4_{PROJECT}"))).scalar()


def main():
    loop = asyncio.new_event_loop()
    engine, db, ids = loop.run_until_complete(setup())

    # The endpoints read these from the app; set them directly instead of running startup.
    app.db_client = db
    app.vectordb_client = app.generation_client = app.embedding_client = app.template_parser = None
    c = TestClient(app, raise_server_exceptions=True)

    check("list files needs the API key", c.get(f"/api/v1/data/files/{PROJECT}").status_code == 401)

    r = c.get(f"/api/v1/data/files/{PROJECT}", headers=KEY)
    body = r.json()
    check("list files -> 200", r.status_code == 200, f"(got {r.status_code})")
    by_name = {f["file_name"]: f for f in body.get("files", [])}
    check("3 files listed", body.get("files_count") == 3, f"(got {body.get('files_count')})")
    check("random prefix stripped from names", set(by_name) == {"Report A.pdf", "Notes.txt", "NotProcessed.pdf"}, f"({sorted(by_name)})")
    check("chunk counts per file", [by_name.get(n, {}).get("chunks") for n in ("Report A.pdf", "Notes.txt", "NotProcessed.pdf")] == [3, 2, 0])
    check("total_chunks", body.get("total_chunks") == 5)
    check("size in KB", by_name.get("Report A.pdf", {}).get("size_kb") == 2.0)
    check("asset_id returned for delete", by_name.get("Notes.txt", {}).get("asset_id") == ids["b"])

    check("empty project -> 0 files", c.get("/api/v1/data/files/424242", headers=KEY).json().get("files_count") == 0)

    before = loop.run_until_complete(count_vectors(db))
    r = c.delete(f"/api/v1/data/delete/{PROJECT}", params={"asset_id": ids["a"]}, headers=KEY)
    after = loop.run_until_complete(count_vectors(db))
    check("delete one file -> 200", r.status_code == 200, f"(got {r.status_code})")
    check("its 3 chunks deleted", r.json().get("deleted_chunks") == 3)
    check("its 3 vectors deleted too (cascade)", (before, after) == (5, 2), f"(vectors {before} -> {after})")

    names = [f["file_name"] for f in c.get(f"/api/v1/data/files/{PROJECT}", headers=KEY).json()["files"]]
    check("other files untouched", names == ["Notes.txt", "NotProcessed.pdf"], f"({names})")


    # Upload with a title -> stored, listed, and written at the top of each chunk
    r = c.post(f"/api/v1/data/upload/{PROJECT}", headers=KEY, data={"title": "قانون الاختبار رقم 1"},
               files={"file": ("rules.txt", "مادة (1)\nيحظر حجز جواز السفر.".encode("utf-8"), "text/plain")})
    check("upload with title -> 200", r.status_code == 200, f"(got {r.status_code}: {r.text[:120]})")
    listed = {f["file_name"]: f for f in c.get(f"/api/v1/data/files/{PROJECT}", headers=KEY).json()["files"]}
    check("title shown in the file list", listed.get("rules.txt", {}).get("title") == "قانون الاختبار رقم 1")
    stored = listed.get("rules.txt", {}).get("stored_name")
    r = c.post(f"/api/v1/data/process/{PROJECT}", headers=KEY,
               json={"file_id": stored, "chunk_size": 500, "overlap_size": 0, "do_reset": 0})
    check("process the titled file -> 200", r.status_code == 200, f"(got {r.status_code}: {r.text[:120]})")

    async def chunk_texts(asset_id):
        async with db() as s:
            return (await s.execute(text("SELECT chunk_text FROM chunks WHERE chunk_asset_id = :a"),
                                    {"a": asset_id})).scalars().all()
    texts = loop.run_until_complete(chunk_texts(listed.get("rules.txt", {}).get("asset_id")))
    check("chunk starts with the title", bool(texts) and texts[0].split("\n")[0] == "قانون الاختبار رقم 1",
          f"({texts[:1]})")

    # Processing ONE file with do_reset=1 must not touch the other files
    rules_id = listed.get("rules.txt", {}).get("asset_id")
    r = c.post(f"/api/v1/data/process/{PROJECT}", headers=KEY,
               json={"file_id": str(rules_id), "chunk_size": 500, "overlap_size": 0, "do_reset": 1})
    check("process by the asset_id that upload returns -> 200", r.status_code == 200, f"(got {r.status_code}: {r.text[:120]})")
    again = {f["file_name"]: f["chunks"] for f in c.get(f"/api/v1/data/files/{PROJECT}", headers=KEY).json()["files"]}
    check("single-file reset keeps other files' chunks", again.get("Notes.txt") == 2, f"({again})")
    check("reprocessing a file doesn't duplicate its chunks", again.get("rules.txt") == 1, f"({again})")

    async def reindex_same_ids():
        p = PGVectorProvider(db_client=db, default_vector_size=4, distance_method="cosine", index_threshold=100)
        name = f"collection_4_{PROJECT}"
        async with db() as s:
            ids_now = (await s.execute(text("SELECT chunk_id FROM chunks ORDER BY chunk_id"))).scalars().all()
        for _ in range(2):
            await p.insert_many(name, texts=["x"] * len(ids_now), vectors=[[1.0, 0.1, 0.5, 0.2]] * len(ids_now),
                                metadata=[{} for _ in ids_now], record_ids=list(ids_now))
        return len(ids_now), await count_vectors(db)
    n, vectors = loop.run_until_complete(reindex_same_ids())
    check("indexing the same chunks twice keeps one vector each", n == vectors, f"(chunks {n}, vectors {vectors})")

    loop.run_until_complete(engine.dispose())
    loop.close()
    shutil.rmtree(ProjectController().get_project_path(project_id=PROJECT), ignore_errors=True)


main()
print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
