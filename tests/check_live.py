"""Check the security of the LIVE server from the outside (like an attacker would).

Usage:  python tests/check_live.py [base_url]
Optional: set MINIRAG_API_KEY to also check that the correct key is accepted.
Sends no WhatsApp messages and changes no data.
"""
import os
import sys

import httpx

BASE = (sys.argv[1] if len(sys.argv) > 1 else "https://ibrahem-basem.duckdns.org").rstrip("/")
results = []


def check(name, got, want):
    ok = got in want if isinstance(want, (list, tuple, set)) else got == want
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}: got {got}, want {want}")


with httpx.Client(timeout=20, verify=True) as c:
    # TLS: verify=True means the certificate must be valid and not expired
    r = c.get(f"{BASE}/api/v1/")
    check("HTTPS certificate valid + public health endpoint", r.status_code, 200)

    check("/docs hidden", c.get(f"{BASE}/docs").status_code, 404)
    check("/openapi.json hidden", c.get(f"{BASE}/openapi.json").status_code, 404)
    check("telemetry hidden", c.get(f"{BASE}/telemetry_x7b92mq").status_code, 404)

    check("answer without key", c.post(f"{BASE}/api/v1/nlp/index/answer/1", json={"text": "hi"}).status_code, 401)
    check("answer with wrong key", c.post(f"{BASE}/api/v1/nlp/index/answer/1", json={"text": "hi"},
                                         headers={"X-API-Key": "wrong"}).status_code, 401)
    check("delete project without key", c.delete(f"{BASE}/api/v1/data/delete/1").status_code, 401)
    check("upload without key", c.post(f"{BASE}/api/v1/data/upload/1").status_code, 401)

    body = b'{"object":"whatsapp_business_account","entry":[]}'
    check("WhatsApp webhook without signature", c.post(f"{BASE}/api/v1/whatsapp/webhook", content=body).status_code, 403)
    check("WhatsApp webhook forged signature", c.post(f"{BASE}/api/v1/whatsapp/webhook", content=body,
          headers={"X-Hub-Signature-256": "sha256=" + "0" * 64}).status_code, 403)

    key = os.getenv("MINIRAG_API_KEY")
    if key:
        r = c.get(f"{BASE}/api/v1/nlp/index/info/2", headers={"X-API-Key": key})
        check("correct key is accepted", r.status_code != 401, True)
    else:
        print("SKIP  correct key is accepted (set MINIRAG_API_KEY to run it)")

# Port 8000 must not be reachable from the internet (only through Nginx)
try:
    httpx.get(BASE.replace("https://", "http://").split("/api")[0] + ":8000/api/v1/", timeout=5)
    check("port 8000 closed to the internet", "open", "closed")
except httpx.HTTPError:
    check("port 8000 closed to the internet", "closed", "closed")

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
