
# mini-rag 

This is minimal implemntation of the RAG model for question answering 

## Requirement 
- Python 3.8 or later 

### instal Python using MiniVCond
1) Download and install MiniConda from [here](https://repo.anaconda.com/archive/Anaconda3-2025.12-2-Windows-x86_64.exe)

2) create a new environment using the following command:
```bash
$ conda create -n mini-rag python=3.8
```

3) Activate the environment:
```bash
$ conda activate mini-rag
```

### (Optional) Setup you command line interface for better readability

```bash
 export PS1="\[\033[01;32m\]\u@\h:\w\n\[\033[00m\]\$ "
```

## Installation

### Install the required packages

```bash
$ pip install -r requirements.txt
```

### Setup the environment variables
```bash
$ cp .env.example .env
```
Set your environment variables in the `.env` file. Like `OPENAI_API_KEY` value.
## Run Docker Compose Services
```bash
$ cd docker
$ cp .env.example .env
```
- update `.env` with your credentials


### run FastAPI server

```bash
$ uvicorn main:app --reload --host 0.0.0.0 --port 5000
```

## Running the deployed app

The live server, the WhatsApp bot, file uploads, DBeaver access, logs and deploys are covered in
[docs/SERVER_GUIDE.md](docs/SERVER_GUIDE.md). Day-to-day work goes through `tools/minirag.ps1`
(`list`, `upload`, `delete`, `rebuild`, `ask`).

## Tests and quality checks

| What | Command (from this folder, PowerShell) |
|---|---|
| All unit and database tests (Docker Desktop must be running) | `powershell -ExecutionPolicy Bypass -File .\tests\run_tests.ps1` |
| Checks against the live server | `python .\tests\check_live.py` |
| Answer-quality evaluation (38 legal questions) | `python .\tests\eval\run_eval.py --label <name>` |

How the documents are split: lines that start an article (`المادة 12`, `مادة (12)`, `Article 51`) start a new
chunk, and every chunk begins with its document's title. Arabic PDFs stored in visual order can be repaired with
`tools/fix_visual_arabic_pdf.py` before uploading.
