"""Checks for stage-2 part C: every chunk records its file and page(s),
and answers return those sources. No database needed. Run from mini-rag/src."""
import asyncio
import os
import sys

os.environ.update({
    "APP_NAME": "test", "APP_VERSION": "0",
    "FILE_ALLOWED_TYPE": '["text/plain"]', "FILE_MAX_SIZE": "10", "FILE_DEFAULT_CHUNK_SIZE": "1000",
    "POSTGRES_USERNAME": "x", "POSTGRES_PASSWORD": "x", "POSTGRES_HOST": "x",
    "POSTGRES_PORT": "5432", "POSTGRES_MAIN_DATABASE": "x",
    "GENERATION_BACKEND": "COHERE", "EMBEDDING_BACKEND": "COHERE",
    "VECTOR_DB_BACKEND": "PGVECTOR", "VECTOR_DB_PATH": "x",
})
sys.path.insert(0, os.getcwd())

from controllers.NLPController import NLPController  # noqa: E402
from controllers.ProcessController import Document, ProcessController  # noqa: E402
from models.db_schemes import RetrieveDocument  # noqa: E402
from stores.llm.LLMEnums import CohereEnum  # noqa: E402
from stores.llm.templates.template_parser import TemplateParser  # noqa: E402

results = []


def check(name, got, want):
    ok = got == want
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}: got {got!r}, want {want!r}")


pc = ProcessController.__new__(ProcessController)  # skip __init__ (creates folders)

# --- 1. A 3-page "PDF" as PyMuPDF returns it: one document per page, 0-based page ---
pdf_pages = [
    Document("Refund policy\nRefunds are allowed within 14 days.", {"page": 0, "source": "/x/a.pdf"}),
    Document("Shipping\nOrders ship within 2 business days.", {"page": 1, "source": "/x/a.pdf"}),
    Document("Contact\nEmail support for help.", {"page": 2, "source": "/x/a.pdf"}),
]
chunks = pc.process_file_content(pdf_pages, file_id="k3j9x0a1b2c3_refund_policy.pdf",
                                 chunk_size=60, overlap_size=0)
first, last = chunks[0].metadata, chunks[-1].metadata
check("display name strips the random prefix", first["file_name"], "refund_policy.pdf")
check("stored file id kept for tracing", first["file_id"], "k3j9x0a1b2c3_refund_policy.pdf")
check("first chunk starts on page 1 (1-based)", first["page_start"], 1)
check("last chunk ends on page 3", last["page_end"], 3)
check("every chunk has page info", all("page_start" in c.metadata for c in chunks), True)
shipping = [c.metadata for c in chunks if "Shipping" in c.page_content][0]
check("chunk holding page-2 text covers page 2",
      shipping["page_start"] <= 2 <= shipping["page_end"], True)
spanning = pc.process_simpler_splitter([p.page_content for p in pdf_pages], [p.metadata for p in pdf_pages],
                                       chunk_size=1000, overlap_size=0)
check("one big chunk spans pages 1-3", (spanning[0].metadata["page_start"], spanning[0].metadata["page_end"]), (1, 3))
check("chunks don't share one metadata dict", chunks[0].metadata is not chunks[1].metadata, True)

# --- 2. A .txt file: no pages, but the file name is still recorded ---
txt = pc.process_file_content([Document("line one here\nline two here", {"source": "/x/n.txt"})],
                              file_id="abcdefghijkl_notes.txt", chunk_size=1000, overlap_size=0)
check("txt chunk has file name", txt[0].metadata.get("file_name"), "notes.txt")
check("txt chunk has no page numbers", "page_start" in txt[0].metadata, False)

# --- 3. Source labels and the sources list ---
check("label single page", NLPController.format_source_label(
    {"file_name": "a.pdf", "page_start": 3, "page_end": 3}), "a.pdf (p. 3)")
check("label page range", NLPController.format_source_label(
    {"file_name": "a.pdf", "page_start": 3, "page_end": 4}), "a.pdf (p. 3-4)")
check("label without pages", NLPController.format_source_label({"file_name": "n.txt"}), "n.txt")
check("old chunks without metadata", NLPController.format_source_label({}), "unknown file")


# --- 4. answer_rag_question returns sources in rank order ---
class FakeGen:
    enums = CohereEnum

    def process_text(self, t):
        return t.strip()

    def construct_prompt(self, prompt, role):
        return {"role": role, "text": prompt}

    async def generate_text(self, prompt, chat_history=None, max_output_tokens=None, temperature=None):
        return "answer"


class FakeVDB:
    default_vector_size = 384

    async def search_by_vector(self, collection_name, vector, limit):
        return [
            RetrieveDocument(text="a", score=0.91234, metadata={"file_name": "a.pdf", "page_start": 2, "page_end": 2}),
            RetrieveDocument(text="b", score=0.8, metadata={}),
        ]


class FakeEmb:
    async def embed_text(self, text, document_type=None):
        return [[0.1, 0.2]]


class P:
    project_id = 1


nlp = NLPController(generation_client=FakeGen(), embedding_client=FakeEmb(), vectordb_client=FakeVDB(),
                    template_parser=TemplateParser("en", "en"))
answer, _, _, sources = asyncio.run(nlp.answer_rag_question(P(), "refunds?"))
check("answer still returned", answer, "answer")
check("sources in rank order", [s["rank"] for s in sources], [1, 2])
check("source file and page", (sources[0]["file_name"], sources[0]["page_start"]), ("a.pdf", 2))
check("score rounded", sources[0]["score"], 0.9123)
check("chunk without metadata doesn't crash", sources[1]["file_name"], None)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
