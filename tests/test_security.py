"""Smoke-test the stage-2 security changes without a database.

Run from mini-rag/src. TestClient is used without a `with` block, so the
startup hook (DB + LLM clients) never runs; we only exercise the guards.
"""
import hashlib
import hmac
import json
import os
import sys

os.environ.update({
    "APP_NAME": "test", "APP_VERSION": "0",
    "FILE_ALLOWED_TYPE": '["text/plain"]', "FILE_MAX_SIZE": "10", "FILE_DEFAULT_CHUNK_SIZE": "1000",
    "POSTGRES_USERNAME": "x", "POSTGRES_PASSWORD": "x", "POSTGRES_HOST": "x",
    "POSTGRES_PORT": "5432", "POSTGRES_MAIN_DATABASE": "x",
    "GENERATION_BACEND": "COHERE", "EMBEDDING_BACKEND": "COHERE",
    "VECTOR_DB_BACKEND": "PGVECTOR", "VECTOR_DB_PATH": "x",
    "API_KEY": "test-key-123", "ENABLE_DOCS": "False",
    "WHATSAPP_VERIFY_TOKEN": "verify-me", "WHATSAPP_APP_SECRET": "app-secret",
})
sys.path.insert(0, os.getcwd())

from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402

c = TestClient(app, raise_server_exceptions=False)
results = []

def check(name, got, want):
    ok = got == want
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}: got {got}, want {want}")

# Public endpoint still works
check("GET /api/v1/ (public)", c.get("/api/v1/").status_code, 200)

# Docs hidden
check("GET /docs hidden", c.get("/docs").status_code, 404)
check("GET /openapi.json hidden", c.get("/openapi.json").status_code, 404)

# Protected routes
check("answer without key", c.post("/api/v1/nlp/index/answer/1", json={"text": "hi"}).status_code, 401)
check("answer wrong key", c.post("/api/v1/nlp/index/answer/1", json={"text": "hi"},
                                 headers={"X-API-Key": "nope"}).status_code, 401)
check("delete project without key", c.delete("/api/v1/data/delete/1").status_code, 401)
check("upload without key", c.post("/api/v1/data/upload/1").status_code, 401)
# With the right key the guard passes; the handler then fails on the missing DB (500),
# which proves the request got past authentication.
check("info with correct key passes guard",
      c.get("/api/v1/nlp/index/info/1", headers={"X-API-Key": "test-key-123"}).status_code != 401, True)

# WhatsApp GET verification
check("webhook verify ok", c.get("/api/v1/whatsapp/webhook", params={
    "hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"}).text, "42")
check("webhook verify bad token", c.get("/api/v1/whatsapp/webhook", params={
    "hub.mode": "subscribe", "hub.verify_token": "bad", "hub.challenge": "42"}).status_code, 403)

# WhatsApp POST signature (status-only payload: no background task is queued)
body = json.dumps({"object": "whatsapp_business_account", "entry": []}).encode()
good_sig = "sha256=" + hmac.new(b"app-secret", body, hashlib.sha256).hexdigest()
check("webhook no signature", c.post("/api/v1/whatsapp/webhook", content=body).status_code, 403)
check("webhook forged signature", c.post("/api/v1/whatsapp/webhook", content=body,
                                         headers={"X-Hub-Signature-256": "sha256=" + "0" * 64}).status_code, 403)
check("webhook valid signature", c.post("/api/v1/whatsapp/webhook", content=body,
                                        headers={"X-Hub-Signature-256": good_sig}).status_code, 200)

# Fail closed when API_KEY is unset
from helpers.config import get_setting  # noqa: E402
get_setting().API_KEY = None
check("no API_KEY configured -> 503", c.get("/api/v1/nlp/index/info/1",
                                            headers={"X-API-Key": "anything"}).status_code, 503)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
