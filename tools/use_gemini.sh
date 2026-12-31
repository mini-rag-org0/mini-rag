#!/usr/bin/env bash
# Switch the server between OpenAI and Google Gemini (free tier).
#   bash tools/use_gemini.sh          ask for a Gemini key and switch to Gemini
#   bash tools/use_gemini.sh back     restore the saved OpenAI settings
# The key is typed hidden and is stored only in docker/env/.env.app.
set -euo pipefail

ENV_FILE="${ENV_FILE:-$(cd "$(dirname "$0")/.." && pwd)/docker/env/.env.app}"
SAVED="$ENV_FILE.openai"

if [ "${1:-}" = "back" ]; then
    [ -f "$SAVED" ] || { echo "No saved OpenAI settings found."; exit 1; }
    cp "$SAVED" "$ENV_FILE"
    echo "OpenAI settings restored."
else
    read -rsp "Paste the Gemini API key (nothing is shown), then press Enter: " GEMINI_KEY
    echo
    GEMINI_KEY="$(printf '%s' "$GEMINI_KEY" | tr -d '[:space:]')"
    [ "${#GEMINI_KEY}" -ge 30 ] || { echo "That does not look like a key. Nothing changed."; exit 1; }

    [ -f "$SAVED" ] || cp "$ENV_FILE" "$SAVED"
    chmod 600 "$SAVED"

    GEMINI_KEY="$GEMINI_KEY" python3 - "$ENV_FILE" <<'PY'
import os, sys
path = sys.argv[1]
new = {
    "GENERATION_BACKEND": "OPENAI",
    "EMBEDDING_BACKEND": "OPENAI",
    "OPENAI_API_KEY": os.environ["GEMINI_KEY"],
    "OPENAI_API_URL": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "GENERATION_MODEL_ID": "gemini-3.5-flash-lite",
    "EMBEDDING_MODEL_ID": "gemini-embedding-001",
    # 768 keeps the OpenAI index (1536) untouched in its own tables
    "EMBEDDING_SIZE": "768",
}
out, seen = [], set()
for line in open(path, encoding="utf-8").read().splitlines():
    name = line.split("=", 1)[0].strip()
    if name == "GENERATION_BACEND":
        name = "GENERATION_BACKEND"
    if name == "EMBEDDING_MODEL_SIZE":
        continue
    if name in new and "=" in line:
        if name not in seen:
            out.append('%s="%s"' % (name, new[name]))
            seen.add(name)
    else:
        out.append(line)
out += ['%s="%s"' % (k, v) for k, v in new.items() if k not in seen]
open(path, "w", encoding="utf-8").write("\n".join(out) + "\n")
PY
    echo "Gemini settings saved."
fi

if [ -z "${NO_RESTART:-}" ]; then
    echo "Restarting the app (your sudo password may be asked)..."
    sudo systemctl restart minirag.service
    echo "Done. The app needs about a minute to come back."
fi
