from.BaseController import BaseController
from .ProjectController import ProjectController
import os
import re
import asyncio
import unicodedata
from langchain_community.document_loaders import TextLoader
from langchain_community.document_loaders import PyMuPDFLoader
from models import ProcessingEnum
from typing import List
from dataclasses import dataclass


# Invisible characters some PDFs insert between letters (soft hyphen, LRM/RLM, ZWSP, BOM).
_INVISIBLE_CHARS = re.compile("[\u00ad\u200b\u200e\u200f\ufeff]")


def normalize_text(text: str) -> str:
    """Make PDF text searchable.

    Many Arabic PDFs store letters as "presentation forms" (the shaped glyphs,
    U+FB50-U+FEFF) instead of normal letters. They look the same on screen but
    never match a typed question, so NFKC folds them back to normal letters.
    """
    return _INVISIBLE_CHARS.sub("", unicodedata.normalize("NFKC", text))


# A line that starts a new article/section in legal and structured documents:
# "المادة 12", "مادة (12)", "مــادة (7)", "المادة رقم 7", "70 المادة رقم", "Article 51".
SECTION_START = re.compile(
    r"^(?:(?:ال)?مـ*ادة\s*(?:رقم\s*)?[\(\d]|\d+\s*(?:ال)?مـ*ادة(?:\s*رقم)?\s*$|Article\s+\d+\b)"
)


# "الباب السادس", "الفصل الأول", "Chapter 3": the start of a block of headings
CHAPTER_START = re.compile(
    r"^(?:الباب|الفصل|الفرع|القسم)\s+(?:ال[أا]ول|الثاني|الثالث|الرابع|الخامس|السادس|السابع|الثامن|التاسع|العاشر|الحادي|تمهيدي)"
    r"|^(?:Chapter|CHAPTER|Section|SECTION|Part|PART)\s+[\dIVXLC]+\b"
)


def is_heading_line(line: str) -> bool:
    """A short title-like line: no sentence punctuation at the end, not an article heading."""
    line = line.strip()
    return (0 < len(line) <= 60 and not line.endswith((".", "،", ":", ";", "؛"))
            and not SECTION_START.match(line))


def title_from_file_name(file_name: str) -> str:
    """"Kuwait_Labor_Law_6_2010.pdf" -> "Kuwait Labor Law 6 2010"."""
    stem = os.path.splitext(file_name)[0]
    return " ".join(stem.replace("_", " ").replace("-", " ").split())


@dataclass
class Document:
    page_content :str
    metadata : dict

class ProcessController(BaseController):

    def __init__(self, project_id: str):
        super().__init__()

        self.project_id = project_id
        self.project_path = ProjectController().get_project_path(project_id=project_id)


    def get_file_extenion(self, file_id: str):
        # lower() so report.PDF is handled like report.pdf
        return os.path.splitext(file_id)[-1].lower()
    
    def get_file_loader(self, file_id:str):

        file_ext = self.get_file_extenion(file_id=file_id)
        file_path = os.path.join(
            self.project_path,
            file_id

        )

        if not os.path.exists(file_path):
            return None

        if file_ext == ProcessingEnum.TXT.value:
            return TextLoader(file_path, encoding="utf-8")
        
        if file_ext == ProcessingEnum.PDF.value:
            return PyMuPDFLoader(file_path)
        
        return None
    

    async def get_file_content(self, file_id: str):

        loader = self.get_file_loader(file_id=file_id)
        if loader:

            return await asyncio.to_thread(loader.load)
        
        return None
    
    def get_display_file_name(self, file_id: str) -> str:
        """Stored files are named "<12 random chars>_<clean name>"; return the clean name."""
        if len(file_id) > 13 and file_id[12] == "_":
            return file_id[13:]
        return file_id

    def process_file_content(self, file_content: list, file_id: str,
                             chunk_size: int=100, overlap_size: int=20, title: str = None):

        file_content_texts = [
            rec.page_content
            for rec in file_content
        ]

        file_content_metadata= [
            rec.metadata
            for rec in file_content
        ]

        chunks = self.process_simpler_splitter(
            texts=file_content_texts,
            metadatas=file_content_metadata,
            chunk_size=chunk_size,
            overlap_size=overlap_size,
        )

        # Every chunk records where it came from, so answers can be traced
        # back to a file and page (for debugging, evaluation and citations).
        file_name = self.get_display_file_name(file_id)
        # The document title goes at the top of every chunk: a chunk such as
        # "مادة (12) يحظر على صاحب العمل..." alone doesn't say which law it is from,
        # and both the search and the model need that to pick the right document.
        title = (title or "").strip() or title_from_file_name(file_name)
        for chunk in chunks:
            chunk.page_content = f"{title}\n{chunk.page_content}"
            chunk.metadata["file_name"] = file_name
            chunk.metadata["file_id"] = file_id
            chunk.metadata["title"] = title

        return chunks

    def process_simpler_splitter(self, texts: List[str], metadatas: List[dict],
                                 chunk_size: int, overlap_size: int = 0,
                                 splitter_tag: str = "\n",
                                 section_pattern=SECTION_START, min_section_chars: int = None):
        """Pack whole lines into chunks of about chunk_size characters.

        texts/metadatas are one entry per loaded page (PyMuPDF gives one per PDF
        page with a 0-based "page" key; TextLoader gives one for the whole file).
        Each line remembers its page, so a chunk knows which page(s) it spans.

        When a line matches section_pattern (an article heading) and the current
        chunk already holds at least min_section_chars of new text, the chunk is
        closed there, so articles are not cut in half and each chunk covers one
        or a few whole articles. Pass section_pattern=None to turn this off.
        """
        if min_section_chars is None:
            # Only near-empty articles are merged: a one-line article such as
            # "مادة (23) مكافأة ... أجر شهر عن كل سنة" glued to a long unrelated one
            # was outranked in search by the long one's topic.
            min_section_chars = chunk_size // 10

        # (line, page_number or None) for every non-empty line, in order
        lines = []
        for idx, page_text in enumerate(texts):
            page_meta = metadatas[idx] if metadatas and idx < len(metadatas) else {}
            page_no = page_meta.get("page")
            page_no = page_no + 1 if isinstance(page_no, int) else None  # 1-based for humans
            for raw in normalize_text(page_text).split(splitter_tag):
                line = raw.strip()
                if len(line) > 1:
                    lines.append((line, page_no))

        def make_chunk(chunk_lines):
            pages = [pg for _, pg in chunk_lines if pg is not None]
            metadata = {}
            if pages:
                metadata["page_start"] = min(pages)
                metadata["page_end"] = max(pages)
            return Document(
                page_content=splitter_tag.join(ln for ln, _ in chunk_lines).strip(),
                metadata=metadata,
            )

        chunks = []
        current_chunk_lines = []
        current_len = 0
        # True once the current chunk holds a line that is not just overlap
        # carried over from the previous chunk.
        has_new_content = False

        for item in lines:
            if section_pattern is not None and section_pattern.match(item[0]):
                if has_new_content and current_len >= min_section_chars:
                    # Chapter titles just before the article ("الباب السابع",
                    # "مكافأة نهاية الخدمة") belong to it, not to the previous one.
                    carry = []
                    while (len(carry) < 4 and len(current_chunk_lines) > len(carry) + 1
                           and is_heading_line(current_chunk_lines[-1 - len(carry)][0])):
                        carry.insert(0, current_chunk_lines[-1 - len(carry)])
                    # Carry only from a chapter marker on. Short last lines of an
                    # article (list items, amounts) must stay with their article.
                    first = next((i for i, (ln, _) in enumerate(carry) if CHAPTER_START.match(ln)), None)
                    carry = carry[first:] if first is not None else []
                    if carry:
                        current_chunk_lines = current_chunk_lines[:-len(carry)]
                    chunks.append(make_chunk(current_chunk_lines))
                    current_chunk_lines = carry
                    current_len = sum(len(ln) + len(splitter_tag) for ln, _ in carry)
                    has_new_content = False
                elif not has_new_content:
                    # only overlap from the previous article: don't carry it into a new one
                    current_chunk_lines, current_len = [], 0
            current_chunk_lines.append(item)
            current_len += len(item[0]) + len(splitter_tag)
            has_new_content = True
            if current_len >= chunk_size:
                chunks.append(make_chunk(current_chunk_lines))

                # Implement overlap: keep trailing lines up to overlap_size characters
                overlap_lines = []
                overlap_len = 0
                for prev in reversed(current_chunk_lines):
                    if overlap_len + len(prev[0]) > overlap_size:
                        break
                    overlap_lines.insert(0, prev)
                    overlap_len += len(prev[0])
                current_chunk_lines = overlap_lines
                current_len = overlap_len
                has_new_content = False

        # Without the has_new_content check, the overlap left over after the last
        # full chunk was emitted again as an extra, duplicate chunk.
        if len(current_chunk_lines) > 0 and has_new_content:
            chunks.append(make_chunk(current_chunk_lines))

        return chunks
