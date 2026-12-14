# Mini-RAG server guide

Everything you need to run the live server day to day.

| What | Where |
|---|---|
| Public address | `https://ibrahem-basem.duckdns.org` |
| Server | AWS Lightsail, `3.111.167.189`, SSH alias `Mini-RAG-Server` (user `github_user`) |
| Code on the server | `~/workspace/mini-rag` |
| Secrets on the server | `~/workspace/mini-rag/docker/env/.env.app` (app) and `.env.postgres` (database) |
| WhatsApp bot answers from | project **2** (`WHATSAPP_DEFAULT_PROJECT_ID`) |
| WhatsApp test number | `+1 555-660-9858`, phone number ID `1635833789612356` |

There are three ways to work with the server:

1. **The helper script** `tools/minirag.ps1` on your laptop: upload, list, delete, re-index, ask. Use this 95% of the time.
2. **DBeaver** to look inside the database (read only, please).
3. **SSH** for logs, restarts and editing secrets.

---

## 1. The helper script (files and questions)

Run these from the `mini-rag` folder in PowerShell.

### One-time setup
```powershell
.\tools\minirag.ps1 setup-key
```
Reads `API_KEY` from the server over SSH and saves it in your Windows user settings (`MINIRAG_API_KEY`). It never prints the key. Run it again if you ever change `API_KEY` on the server.

### Everyday commands

| Task | Command |
|---|---|
| See the files and chunk counts | `.\tools\minirag.ps1 list` |
| Add files (PDF/TXT, max 10 MB each) | `.\tools\minirag.ps1 upload "C:\docs\a.pdf" "C:\docs\b.pdf"` |
| Add one file with a readable title | `.\tools\minirag.ps1 upload "C:\docs\law.pdf" -Title "قانون العمل رقم 6 لسنة 2010"` |
| Add several files, index once at the end | `upload ... -NoRebuild` for each, then `rebuild` |
| Delete one file | `.\tools\minirag.ps1 delete 12` (12 = `asset_id` from `list`; asks you to type `yes`) |
| Re-chunk and re-index everything | `.\tools\minirag.ps1 rebuild` |
| Ask a question (like WhatsApp) | `.\tools\minirag.ps1 ask "What happened in Zambia?"` |
| Count indexed vectors | `.\tools\minirag.ps1 info` |
| Open the Streamlit chat page | `.\tools\minirag.ps1 ui` (opens http://localhost:8501; Ctrl+C stops it) |
| Work on another project | add `-Project 3` to any command |

### What happens behind each command
- **upload** sends each file to `POST /api/v1/data/upload/{project}`, then runs **rebuild** so the new file is searchable right away.
- **rebuild** has two steps:
  1. `POST /api/v1/data/process/{project}` with `do_reset=1`: deletes the old chunks and splits every file again (default 1000 characters per chunk, 150 overlap). Each chunk records its file name and page numbers.
  2. `POST /api/v1/nlp/index/push/{project}` with `do_reset=1`: makes an OpenAI embedding for every chunk and stores it in the vector index.

  Rebuilding everything (instead of only the new file) avoids duplicate chunks. With `text-embedding-3-small` it costs a fraction of a cent for a few hundred chunks.
- **delete** calls `DELETE /api/v1/data/delete/{project}?asset_id=N`. It removes the file from disk, its chunks, and their vectors. No rebuild needed.
- **list** calls `GET /api/v1/data/files/{project}`. A file with `chunks = 0` was uploaded but not processed yet: run `rebuild`.

**Titles.** The title (or, without one, the file name with `_` turned into spaces) is written on the first line of every chunk of that file and shown as the source. Give each file a clear title such as the law's full name: it helps the search pick the right document and lets the bot say which law an answer comes from.

**How files are split.** Lines such as `المادة 12`, `مادة (12)`, `مــادة (7)` or `Article 51` start a new chunk, so an article is not cut between two chunks. A chapter title just above an article (`الباب السابع`, `مكافأة نهاية الخدمة`) goes with that article. Very short articles are grouped together; very long ones are still split at about 1000 characters.

Every call sends the `X-API-Key` header. Without it the server answers `401`.

### Using Postman instead
The same endpoints work from Postman: add a header `X-API-Key` with the key. For upload use **Body → form-data**, key `file`, type *File*.

---

## 2. Looking inside the database with DBeaver

The database is not reachable from the internet. DBeaver gets in through SSH, using the same key you use for `ssh Mini-RAG-Server`.

**New connection → PostgreSQL:**

*Main* tab
- Host: `localhost`  (means "the server", because of the tunnel below)
- Port: `5432`
- Database: `minirag`
- Username: `postgres`
- Password: the `POSTGRES_PASSWORD` in the server's `.env.postgres`. To see it:
  ```powershell
  ssh Mini-RAG-Server "grep POSTGRES_PASSWORD ~/workspace/mini-rag/docker/env/.env.postgres"
  ```

*SSH* tab: tick **Use SSH Tunnel**
- Host/IP: `3.111.167.189`, Port: `22`
- User name: `github_user`
- Authentication: **Public Key**
- Private key: `D:\dev\mini-rag-aws\github_user_key`

Name the connection something like **minirag SERVER**, so you don't confuse it with your local copy (also `localhost:5432`, without a tunnel).

**Tables worth knowing:**
| Table | What it holds |
|---|---|
| `projects` | one row per project |
| `assets` | uploaded files (`asset_name` = random 12-char prefix + original name) |
| `chunks` | text pieces; `chunk_metadata` has `file_name`, `page_start`, `page_end` |
| `collection_1536_2` | vectors for project 2 (1536 = embedding size) |
| `chat_messages` | conversation history (WhatsApp and Streamlit) |

**Use DBeaver to look, not to change.** Adding or deleting rows by hand skips the file on disk and the vectors. Use the helper script for changes.

---

## 3. SSH: logs, restarts, secrets

```powershell
ssh Mini-RAG-Server
```

| Task | Command (on the server) |
|---|---|
| Last 100 lines of the app log | `sudo docker logs fastapi --tail 100` |
| Follow the log live (Ctrl+C to stop) | `sudo docker logs -f fastapi` |
| Which containers are running | `sudo docker ps` |
| Restart everything | `sudo systemctl restart minirag.service` |
| Edit secrets | `nano ~/workspace/mini-rag/docker/env/.env.app`, then restart |
| Disk space | `df -h /` |
| Leave the server | `exit` |

`sudo` asks for the server password. `nano`: Ctrl+O then Enter saves, Ctrl+X quits.

### Arabic PDFs whose words come out backwards
Some Arabic PDFs (Apple Pages exports, some government and Constitute Project files) store text in *visual* order. Copied text looks like `ةداملا` instead of `المادة`, and the bot can't find anything in them. Check a few lines with:
```powershell
& "$env:USERPROFILE\miniconda3\envs\mini-rag-app\python.exe" -c "import fitz; print(fitz.open(r'C:\docs\law.pdf')[2].get_text()[:400])"
```
If the words are reversed, rebuild the text first and upload the `.txt` instead of the PDF:
```powershell
& "$env:USERPROFILE\miniconda3\envs\mini-rag-app\python.exe" .\tools\fix_visual_arabic_pdf.py "C:\docs\law.pdf" "C:\docs\law.txt"
```
The tool reorders the letters of every line, fixes numbers and brackets, removes page headers and footers, and marks pages as `[صفحة N]`.

---

## 4. Deploying code changes

Pushing to the `main` branch on GitHub deploys automatically (`.github/workflows/deploy-main.yml`): the server runs `git pull` and `sudo systemctl restart minirag.service`, which rebuilds the containers. It takes 2–5 minutes.

After a deploy, check from your laptop:
```powershell
& "$env:USERPROFILE\miniconda3\envs\mini-rag-app\python.exe" .\tests\check_live.py
```
All lines should say PASS.

### Measuring answer quality
`tests/eval/legal_kw.json` holds 38 questions about the Kuwaiti legal files in project 2, with the article each answer comes from. Run:
```powershell
& "$env:USERPROFILE\miniconda3\envs\mini-rag-app\python.exe" .\tests\eval\run_eval.py --label my-change
```
It prints, and saves in `tests/eval/results/`:

| Score | Meaning |
|---|---|
| `retrieval_hit@k` | the right article was among the 5 chunks the search returned |
| `mrr` | how high it ranked (1.0 = always first) |
| `answer_correct` | the answer contains the key facts (numbers, durations) |
| `refused_when_not_in_docs` | for 4 questions the files can't answer, the bot said so instead of guessing |
| `refused_wrongly` | the bot said "not in the documents" although it was |
| `english_reply_to_english` | English questions got English answers |

Run it before and after changing prompts, models or chunking, and compare. Each run costs a few cents of OpenAI usage. `--only L01,D03` runs selected questions; `--rescore <file>` re-scores a saved run after you edit the scoring rules.

### Company-documents benchmark (project 3)
Project 3 holds 1,000 English documents (Google Drive, Confluence, Jira) of a fictional company from
[EnterpriseRAG-Bench](https://github.com/onyx-dot-app/EnterpriseRAG-Bench) (MIT licence): every gold
document of the 180 questions that only need those sources, plus 726 random ones as distractors.
The downloaded release files live in `D:\projects\mini-rag-main\enterprise-bench\zips`.

| Step | Command |
|---|---|
| Rebuild the 1,000-document slice | `python tests\eval\enterprise\prepare.py --bench D:\projects\mini-rag-main\enterprise-bench` |
| Upload + chunk + index into project 3 (resumable) | `python tests\eval\enterprise\upload.py --bench ... --project 3` |
| Ask the 200 questions and score | `python tests\eval\enterprise\run.py --bench ... --label my-change` |
| Also grade with an OpenAI judge | add `--judge` (needs `OPENAI_API_KEY` set on the laptop) |

Scores: `doc_hit@5` (a gold document was among the 5 sources), `doc_recall@5`, `fact_match` (rough:
key numbers and names of each expected fact found in the answer), wrong and correct refusals.
Each run also writes an `.answers.jsonl` file in the benchmark's official format.

### Models and limits (`docker/env/.env.app` on the server)
| Setting | Value | Notes |
|---|---|---|
| `GENERATION_MODEL_ID` | `gpt-4.1` | gpt-5.x models also work (the code sends the parameters they need) |
| `EMBEDDING_MODEL_ID` | `text-embedding-3-large` | asked for 1536 numbers per vector, so `EMBEDDING_SIZE` stays 1536. After changing the embedding model, run `rebuild` |
| `GENERATION_DEFAULT_MAX_TOKENS` | `800` | maximum answer length |
| `UVICORN_WORKERS` | not set = 2 | each worker uses about 180 MB; the server has 2 GB |

After editing `.env.app`: `sudo systemctl restart minirag.service`.

---

## 5. WhatsApp test number: things to know

- Only phone numbers in the **recipient list** (Meta → app *mini-rag-what* → WhatsApp → *Step 1. Try it out* → To → *Manage phone number list*) can talk to the bot. Max 5 numbers.
- A `+1 555…` test number can't be found by searching in WhatsApp. The bot has to message you first. Then just reply in that chat.
- Meta deletes test numbers that stay unused for a long time. If the bot goes silent and the logs show "Object with ID … does not exist", claim a new test number, put its phone number ID in `WHATSAPP_PHONE_NUMBER_ID`, then register it and subscribe the app (see the commit history / chat notes for the two `curl` commands).
- Webhook URL in Meta: `https://ibrahem-basem.duckdns.org/api/v1/whatsapp/webhook`. Requests are rejected unless Meta signs them with the App Secret (`WHATSAPP_APP_SECRET`).

---

## 6. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Helper says `401` | key missing or changed | `.\tools\minirag.ps1 setup-key` |
| Upload says `FILE_TYPE_NOT_SUPPORTED` | not a PDF or TXT | convert to PDF |
| Upload says `FILE_SIZE_EXCEEDED` | over 10 MB | split the file, or raise `FILE_MAX_SIZE` in `.env.app` (and `client_max_body_size` in `docker/nginx/default.conf`) |
| A file shows `chunks = 0` after rebuild | scanned PDF with no text layer | run OCR on it first |
| Bot answers "I don't know" for something that is in a file | file not in project 2, or not indexed | `list`, then `rebuild` |
| Browser warns about the certificate | renewal failed | `sudo certbot renew` on the server |
| Nothing works | a container stopped | `sudo docker ps`, then `sudo systemctl restart minirag.service` |
| Answers are words in reverse order, or "not in the documents" for an Arabic PDF | visually-ordered PDF | see *Arabic PDFs whose words come out backwards* |
| Streamlit page says `401` | it has no API key | start it with `.\tools\minirag.ps1 ui` (it passes the key); if it still fails, run `setup-key` |
| Streamlit says it can't reach the server | started with `streamlit run` directly, so it looks at `localhost:8000` | use `.\tools\minirag.ps1 ui` |
| Server slow or containers restarting | out of memory | check `free -h`; add swap (below) |

### Adding swap (one time)
The server has 2 GB of RAM and no swap. Swap is disk space Linux can use when RAM runs out, so a memory spike slows things down instead of killing a container:
```bash
sudo fallocate -l 1G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile && echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```
`fallocate` makes a 1 GB file, `chmod 600` lets only root read it, `mkswap` formats it, `swapon` turns it on now, and the line added to `/etc/fstab` turns it on after every reboot. Check with `free -h` (the `Swap:` line should show 1.0Gi).
