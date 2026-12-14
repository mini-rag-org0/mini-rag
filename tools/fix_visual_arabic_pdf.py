"""Rebuild readable text from an Arabic PDF whose text is stored in *visual* order.

Some exporters (e.g. Apple Pages) write Arabic right-to-left glyph by glyph, so a
normal text extractor returns every line with its words reversed, and ligatures
such as "لا" / "لم" come out swapped ("ال" / "مل"). The bot then can't match a
question against that text.

Fix: sort each line's characters by their x position (right to left). A ligature
is stored as one real glyph plus a zero-width character; that zero-width character
is placed right after the glyph whose left edge it touches, restoring logical order.

Usage:
  python tools/fix_visual_arabic_pdf.py input.pdf output.txt
Then upload the .txt instead of the PDF.
"""
import re
import sys
import unicodedata

import fitz  # PyMuPDF


_LTR_RUN = re.compile(r"[0-9A-Za-z\u0660-\u0669](?:[0-9A-Za-z\u0660-\u0669/.:\-]*[0-9A-Za-z\u0660-\u0669])?")
_MIRROR = str.maketrans("()[]{}<>", ")(][}{><")


def line_text(chars):
    wide = [c for c in chars if c["bbox"][2] - c["bbox"][0] > 0.01]
    keyed = []
    for c in chars:
        x0, x1 = c["bbox"][0], c["bbox"][2]
        if x1 - x0 > 0.01:
            key = (x0 + x1) / 2
        else:
            # zero-width part of a ligature: goes just after (to the left of) the glyph it touches
            owner = next((g for g in wide if abs(g["bbox"][2] - x0) < 0.05), None)
            key = ((owner["bbox"][0] + owner["bbox"][2]) / 2 - 1e-3) if owner else x0
        keyed.append((key, c["c"]))
    keyed.sort(key=lambda kc: -kc[0])  # right to left
    text = "".join(ch for _, ch in keyed)
    # Numbers and Latin are left-to-right inside the line, so the reversal above
    # flipped them ("12" -> "21", "2015/7/26" -> "62/7/5102"): flip those runs back.
    text = _LTR_RUN.sub(lambda m: m.group()[::-1], text)
    # Brackets are mirrored in visual order: ")7(" -> "(7)".
    text = text.translate(_MIRROR)
    text = " ".join(unicodedata.normalize("NFKC", text).split())
    # Sentence-final punctuation of an RTL line can land at the start: ".السلطة" -> "السلطة."
    m = _LEADING_PUNCT.match(text)
    if m:
        text = text[m.end():] + m.group().strip()
    return text


_LEADING_PUNCT = re.compile(r"^[.،,:؛]+\s*(?=[\u0600-\u06FF])")
_DOT_LEADER = re.compile(r"(?:\.\s*){6,}")
_DIGITS = re.compile(r"[0-9\u0660-\u0669]+")
_ARTICLE = re.compile(r"^(?:ال)?مـ*ادة\b|^Article\b")


def drop_repeated_lines(pages):
    """Remove page headers/footers: lines (ignoring digits) found on 70%+ of pages."""
    if len(pages) < 4:
        return pages
    counts = {}
    for lines in pages:
        for key in {_DIGITS.sub("#", t) for t in lines}:
            counts[key] = counts.get(key, 0) + 1
    limit = 0.7 * len(pages)

    def keep(t):
        if _ARTICLE.match(t):  # "المادة 12" / "مادة (12)" repeat on every page but are content
            return True
        if _DIGITS.fullmatch(t.replace(" ", "")):  # bare page numbers (table of contents)
            return False
        return counts[_DIGITS.sub("#", t)] < limit

    return [[t for t in lines if keep(t)] for lines in pages]


def convert(pdf_path):
    pages = []
    for page in fitz.open(pdf_path):
        lines = []
        for block in page.get_text("rawdict")["blocks"]:
            for line in block.get("lines", []):
                chars = [c for span in line["spans"] for c in span["chars"]]
                t = line_text(chars)
                if t and not _DOT_LEADER.search(t):  # skip table-of-contents lines
                    lines.append((line["bbox"][1], t))
        lines.sort(key=lambda yl: yl[0])  # top to bottom
        pages.append([t for _, t in lines])
    pages = drop_repeated_lines(pages)
    return "\n\n".join(f"[صفحة {n}]\n" + "\n".join(lines) for n, lines in enumerate(pages, start=1)) + "\n"


if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]
    with open(dst, "w", encoding="utf-8") as f:
        f.write(convert(src))
    print(f"wrote {dst}")
