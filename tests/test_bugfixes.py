"""Unit checks for stage-2 part B fixes (no database needed). Run from mini-rag/src."""
import os
import sys

BASE_ENV = {
    "APP_NAME": "test", "APP_VERSION": "0",
    "FILE_ALLOWED_TYPE": '["text/plain"]', "FILE_MAX_SIZE": "10", "FILE_DEFAULT_CHUNK_SIZE": "1000",
    "POSTGRES_USERNAME": "x", "POSTGRES_PASSWORD": "x", "POSTGRES_HOST": "x",
    "POSTGRES_PORT": "5432", "POSTGRES_MAIN_DATABASE": "x",
    "EMBEDDING_BACKEND": "COHERE", "VECTOR_DB_BACKEND": "PGVECTOR", "VECTOR_DB_PATH": "x",
}
os.environ.update(BASE_ENV)
sys.path.insert(0, os.getcwd())
results = []


def check(name, got, want):
    ok = got == want
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}: got {got!r}, want {want!r}")


# --- 1. config aliases -------------------------------------------------------
from helpers.config import Setting  # noqa: E402

os.environ["GENERATION_BACEND"] = "COHERE"          # old misspelled name (server .env)
s = Setting(_env_file=None)
check("old GENERATION_BACEND still read", s.GENERATION_BACKEND, "COHERE")
del os.environ["GENERATION_BACEND"]
os.environ["GENERATION_BACKEND"] = "OPENAI"         # corrected name
check("new GENERATION_BACKEND read", Setting(_env_file=None).GENERATION_BACKEND, "OPENAI")
check("distance method defaults to cosine", Setting(_env_file=None).VECTOR_DB_DISTANCE_METHOD, "cosine")
os.environ["VECTOR_DB_METHOD"] = "dot"              # name used in the old example files
check("old VECTOR_DB_METHOD still read", Setting(_env_file=None).VECTOR_DB_DISTANCE_METHOD, "dot")
del os.environ["VECTOR_DB_METHOD"]

# --- 2. splitter -------------------------------------------------------------
from controllers.ProcessController import ProcessController  # noqa: E402

pc = ProcessController.__new__(ProcessController)  # skip __init__ (creates folders)
text = "\n".join(f"line number {i:02d}" for i in range(10))  # 10 lines x 14 chars
chunks = pc.process_simpler_splitter([text], [{"source": "a.txt"}], chunk_size=45, overlap_size=15)
contents = [c.page_content for c in chunks]
check("no duplicate chunks", len(contents), len(set(contents)))
last_line = "line number 09"
check("last line is kept", last_line in contents[-1], True)
check("last chunk is not only overlap", contents[-1] != contents[-2].split("\n")[-1], True)
check("overlap carried into next chunk", contents[1].split("\n")[0], contents[0].split("\n")[-1])
# exact fit: ends exactly on a boundary; old code emitted an extra overlap-only chunk
exact = "\n".join(["aaaaaaaaa", "bbbbbbbbb", "ccccccccc", "ddddddddd"])
ex = pc.process_simpler_splitter([exact], [{}], chunk_size=20, overlap_size=10)
check("exact-fit text: no trailing overlap-only chunk", [c.page_content for c in ex],
      ["aaaaaaaaa\nbbbbbbbbb", "bbbbbbbbb\nccccccccc\nddddddddd"])
check("uppercase extension", pc.get_file_extenion("Report.PDF"), ".pdf")

# --- 3. role mapping for Cohere ---------------------------------------------
import asyncio  # noqa: E402
from controllers.NLPController import NLPController  # noqa: E402
from stores.llm.LLMEnums import CohereEnum  # noqa: E402
from stores.llm.templates.template_parser import TemplateParser  # noqa: E402
from models.db_schemes import RetrieveDocument  # noqa: E402


class FakeGen:
    enums = CohereEnum

    def __init__(self):
        self.calls = []

    def process_text(self, t):
        return t.strip()

    def construct_prompt(self, prompt, role):
        return {"role": role, "text": prompt}

    async def generate_text(self, prompt, chat_history=None, max_output_tokens=None, temperature=None):
        self.calls.append(chat_history)
        return "ok"


class FakeVDB:
    default_vector_size = 384

    async def search_by_vector(self, collection_name, vector, limit):
        return [RetrieveDocument(text="doc", score=0.9)]


class FakeEmb:
    async def embed_text(self, text, document_type=None):
        return [[0.1] * 3]


gen = FakeGen()
nlp = NLPController(generation_client=gen, embedding_client=FakeEmb(), vectordb_client=FakeVDB(),
                    template_parser=TemplateParser("ar", "en"))


class P:
    project_id = 1


asyncio.run(nlp.answer_rag_question(P(), "وشو كمان؟", chat_history=[
    {"role": "user", "content": "سؤال"}, {"role": "assistant", "content": "جواب"}]))
roles = [m["role"] for m in gen.calls[-1]]
check("Cohere roles mapped", roles, ["SYSTEM", "USER", "CHATBOT"])

# --- 4. templates ------------------------------------------------------------
tp = TemplateParser("ar", "en")
footer = tp.get("rag", "footer_template", {"query": "QQ"})
check("Arabic footer puts the query on its own line", "\nQQ\n" in footer, True)

# --- Arabic PDFs stored as presentation forms (shaped glyphs) ---
from controllers.ProcessController import normalize_text  # noqa: E402
shaped = "\ufed7\ufe8e\ufee7\ufeee\ufee5 \ufe8d\ufee0\ufecc\ufee4\ufede"  # "قانون العمل" as glyphs
check("presentation forms -> normal Arabic letters", normalize_text(shaped), "قانون العمل")
check("soft hyphen / RLM removed", normalize_text("قانون\u00ad العمل\u200f"), "قانون العمل")
check("normal Arabic unchanged", normalize_text("المادة 23"), "المادة 23")
ch = pc.process_file_content(file_content=[type("D", (), {"page_content": shaped, "metadata": {"page": 0}})()],
                             file_id="abcdefghijkl_law.pdf", chunk_size=100, overlap_size=0)
check("chunks are stored normalized", ch[0].page_content.split("\n")[-1], "قانون العمل")

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
