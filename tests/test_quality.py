"""Stage-3 retrieval/answer quality changes, without a database or real API calls.

Run from mini-rag/src.
"""
import asyncio
import os
import sys

os.environ.update({
    "APP_NAME": "test", "APP_VERSION": "0",
    "FILE_ALLOWED_TYPE": '["text/plain"]', "FILE_MAX_SIZE": "10", "FILE_DEFAULT_CHUNK_SIZE": "1000",
    "POSTGRES_USERNAME": "x", "POSTGRES_PASSWORD": "x", "POSTGRES_HOST": "x",
    "POSTGRES_PORT": "5432", "POSTGRES_MAIN_DATABASE": "x",
    "GENERATION_BACEND": "OPENAI", "EMBEDDING_BACKEND": "OPENAI",
    "VECTOR_DB_BACKEND": "PGVECTOR", "VECTOR_DB_PATH": "x",
})
sys.path.insert(0, os.getcwd())
sys.stdout.reconfigure(encoding="utf-8")

from controllers.ProcessController import ProcessController, SECTION_START  # noqa: E402
from controllers.NLPController import NLPController  # noqa: E402
from models.db_schemes import RetrieveDocument  # noqa: E402
from stores.llm.LLMEnums import OpenAIEnum  # noqa: E402
from stores.llm.providers.OpenAIProvider import OpenAIProvider  # noqa: E402
from stores.llm.templates.template_parser import TemplateParser  # noqa: E402

results = []


def check(name, got, want):
    ok = got == want
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}: got {got!r}, want {want!r}")


class Doc:
    def __init__(self, text, meta):
        self.page_content, self.metadata = text, meta


pc = ProcessController.__new__(ProcessController)  # skip __init__ (creates folders)

# --- 1. article headings are recognised ---------------------------------------
for line, want in [("المادة 12", True), ("مادة (12)", True), ("مــادة (7)", True), ("المادة رقم 70", True),
                   ("70 المادة رقم", True), ("Article 51 In conformity with", True),
                   ("يحظر على صاحب العمل الاحتفاظ", False), ("The Article says", False), ("الباب الأول", False)]:
    check(f"heading? {line!r}", bool(SECTION_START.match(line)), want)

# --- 2. chunks start at article boundaries ------------------------------------
body = "نص " * 40  # ~120 chars per line
law = "\n".join(["مادة (1)", body, body, body, "مادة (2)", body, body, body, "مادة (3)", body, body])  # ~360 chars each
chunks = pc.process_simpler_splitter([law], [{"page": 0}], chunk_size=1000, overlap_size=150)
check("one chunk per article", len(chunks), 3)
check("every chunk starts with its heading", [c.page_content.split("\n")[0] for c in chunks],
      ["مادة (1)", "مادة (2)", "مادة (3)"])
check("no overlap carried into the next article", any("مادة (1)" in c.page_content for c in chunks[1:]), False)

chap = "\n".join(["مادة (22)", body, body, body, "الباب السابع", "مكافأة نهاية الخدمة", "مادة (23)",
                  "يستحق العامل مكافأة تعادل أجر شهر عن كل سنة."])
cc = pc.process_simpler_splitter([chap], [{}], chunk_size=1000, overlap_size=150)
check("chapter title moves with the next article", cc[-1].page_content.split("\n")[:3],
      ["الباب السابع", "مكافأة نهاية الخدمة", "مادة (23)"])
check("previous article no longer ends with the chapter title", cc[0].page_content.endswith("الخدمة"), False)
oneline = "\n".join(["مادة (21)", "يحظر تشغيل من تقل أعمارهم عن 21 سنة أو تزيد على 60 سنة ميلادية، ويجوز للوزير المختص الاستثناء من شرط السن في الحالات التي يحددها.",
                     "مادة (22)", body, body])
check("a one-sentence article gets its own chunk",
      [c.page_content.split("\n")[0] for c in pc.process_simpler_splitter([oneline], [{}], chunk_size=1000, overlap_size=150)],
      ["مادة (21)", "مادة (22)"])

items = "\n".join(["مادة (14)", body, body, "- إجازة سنوية: 30 يوماً", "- إجازة مرضية: 15 يوماً", "- إجازة طارئة: 6 أيام",
                   "مادة (15)", body])
it = pc.process_simpler_splitter([items], [{}], chunk_size=1000, overlap_size=150)
check("short list items stay with their article", ("إجازة طارئة" in it[0].page_content, it[1].page_content.split("\n")[0]),
      (True, "مادة (15)"))
check("WhatsApp: short dialect Arabic stays Arabic", NLPController.detect_language_instruction("شلون الاجازة"),
      "أجب باللغة العربية.")

tiny = "\n".join(["مادة (1)", "قصير.", "مادة (2)", "قصير أيضاً.", "مادة (3)", body])
small = pc.process_simpler_splitter([tiny], [{}], chunk_size=1000, overlap_size=150)
check("very short articles are merged, not one tiny chunk each", len(small), 1)

long_article = "\n".join(["مادة (9)"] + [body] * 12)
parts = pc.process_simpler_splitter([long_article], [{}], chunk_size=1000, overlap_size=150)
check("a long article is still split by size", len(parts) > 1, True)

plain = "\n".join(f"line number {i:02d}" for i in range(10))
check("text without headings: unchanged behaviour",
      [c.page_content for c in pc.process_simpler_splitter([plain], [{}], chunk_size=45, overlap_size=15)],
      [c.page_content for c in pc.process_simpler_splitter([plain], [{}], chunk_size=45, overlap_size=15, section_pattern=None)])

# --- 3. document title at the top of every chunk ------------------------------
ch = pc.process_file_content([Doc("مادة (12)\nيحظر على صاحب العمل الاحتفاظ بجواز السفر.", {"page": 0})],
                             file_id="abcdefghijkl_Domestic_Workers_Law.txt", chunk_size=500, overlap_size=0,
                             title="قانون العمالة المنزلية رقم 68 لسنة 2015")
check("given title is the first line", ch[0].page_content.split("\n")[0], "قانون العمالة المنزلية رقم 68 لسنة 2015")
check("title stored in metadata", ch[0].metadata["title"], "قانون العمالة المنزلية رقم 68 لسنة 2015")
ch2 = pc.process_file_content([Doc("some text here", {})], file_id="abcdefghijkl_Kuwait_Labor-Law_2010.pdf",
                              chunk_size=500, overlap_size=0)
check("no title: built from the file name", ch2[0].metadata["title"], "Kuwait Labor Law 2010")

# --- 4. source labels and reply language --------------------------------------
check("label prefers the title", NLPController.format_source_label(
    {"title": "دستور الكويت", "file_name": "c.txt", "page_start": 3, "page_end": 3}), "دستور الكويت (p. 3)")
check("label falls back to the file name", NLPController.format_source_label({"file_name": "a.pdf"}), "a.pdf")
check("English question -> English instruction", NLPController.detect_language_instruction("How long is annual leave?"),
      "Answer in English.")
check("Arabic question -> Arabic instruction", NLPController.detect_language_instruction("كم مدة الإجازة السنوية؟"),
      "أجب باللغة العربية.")


class FakeGen:
    enums = OpenAIEnum

    def process_text(self, t):
        return t.strip()

    def construct_prompt(self, prompt, role):
        return {"role": role, "content": prompt}

    async def generate_text(self, prompt, chat_history=None, max_output_tokens=None, temperature=None):
        return "ok"


class FakeVDB:
    default_vector_size = 2

    async def search_by_vector(self, collection_name, vector, limit):
        return [RetrieveDocument(text="Labor Law\nArticle 70 ...", score=0.8,
                                 metadata={"file_name": "l.pdf", "title": "Labor Law", "page_start": 10, "page_end": 10})]


class FakeEmb:
    async def embed_text(self, text, document_type=None):
        return [[0.1, 0.2]]


class P:
    project_id = 1


nlp = NLPController(generation_client=FakeGen(), embedding_client=FakeEmb(), vectordb_client=FakeVDB(),
                    template_parser=TemplateParser("ar", "en"))
_, full_prompt, _, _ = asyncio.run(nlp.answer_rag_question(P(), "How long is annual leave?"))
check("prompt names each excerpt's source", "Labor Law (p. 10)" in full_prompt, True)
check("prompt asks for an English answer", "Answer in English." in full_prompt, True)
_, full_prompt, _, _ = asyncio.run(nlp.answer_rag_question(P(), "كم مدة الإجازة؟", language_instruction="Please answer in Arabic."))
check("an explicit language instruction is kept", "Please answer in Arabic." in full_prompt, True)

# --- 5. OpenAI request parameters ----------------------------------------------
class Capture:
    def __init__(self):
        self.kwargs = None

    async def create(self, **kwargs):
        self.kwargs = kwargs

        class R:
            pass
        r = R()
        if "messages" in kwargs:
            msg = type("M", (), {"content": "hi"})()
            r.choices = [type("C", (), {"message": msg})()]
        else:
            r.data = [type("E", (), {"embedding": [0.0] * 3})()]
        return r


def provider(gen=None, emb=None, size=1536):
    p = OpenAIProvider(api_key="x", default_generation_max_output_tokens=800, default_generation_temprature=0.1)
    cap = Capture()
    p.client = type("Cl", (), {"chat": type("Ch", (), {"completions": cap})(), "embeddings": cap})()
    if gen:
        p.set_generation_model(gen)
    if emb:
        p.set_embedding_model(emb, size)
    return p, cap


p, cap = provider(gen="gpt-4.1")
asyncio.run(p.generate_text("q"))
check("gpt-4.1: max_tokens + temperature", (cap.kwargs.get("max_tokens"), cap.kwargs.get("temperature"),
                                            "max_completion_tokens" in cap.kwargs), (800, 0.1, False))
p, cap = provider(gen="gpt-5.4-mini")
asyncio.run(p.generate_text("q"))
check("gpt-5.x: max_completion_tokens, no temperature",
      (cap.kwargs.get("max_completion_tokens"), "temperature" in cap.kwargs, "max_tokens" in cap.kwargs), (800, False, False))
p, cap = provider(emb="text-embedding-3-large", size=1536)
asyncio.run(p.embed_text("q"))
check("text-embedding-3-large asks for 1536 dimensions", cap.kwargs.get("dimensions"), 1536)
p, cap = provider(emb="text-embedding-ada-002", size=1536)
asyncio.run(p.embed_text("q"))
check("older embedding model: no dimensions parameter", "dimensions" in cap.kwargs, False)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
