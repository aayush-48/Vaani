"""Turn the organiser KB .docx files into product-level chunks for grounded answers.

Usage: python -m scripts.build_kb

Each product (a bold paragraph starting with "AU ...") becomes one chunk holding its
full text, tables included, in document order. Duplicate sections (the KB repeats
"AU Royale Savings Account") are dropped. Output: data/kb/kb_chunks.json
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import docx
from docx.table import Table
from docx.text.paragraph import Paragraph

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DOCS = {
    "CASA+TD KB.docx": "Savings accounts, current accounts and term deposits",
    "Assets_KB.docx": "Loans",
    "MF HI LI 3IN1 KB.docx": "Mutual funds, health and life insurance, 3-in-1 account",
}
NOT_PRODUCT = ("AU 0101", "AU's Distributor", "AU\u2019s Distributor")
EXTRA_PRODUCT_TITLES = {"Current Accounts"}


def iter_blocks(document):
    body = document.element.body
    for child in body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            yield Paragraph(child, document)
        elif tag == "tbl":
            yield Table(child, document)


def is_bold(p: Paragraph) -> bool:
    runs = [r for r in p.runs if r.text.strip()]
    return bool(runs) and all(r.bold for r in runs)


def table_text(t: Table) -> str:
    rows = []
    for r in t.rows:
        cells = []
        for c in r.cells:
            txt = " ".join(c.text.split())
            if not cells or cells[-1] != txt:
                cells.append(txt)
        rows.append(" | ".join(cells))
    return "\n".join(rows)


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def main() -> None:
    chunks: list[dict] = []
    seen_titles: dict[str, str] = {}
    for fname, category in DOCS.items():
        document = docx.Document(ROOT / "data" / "raw" / "kb_docs" / fname)
        current = None
        for block in iter_blocks(document):
            if isinstance(block, Paragraph):
                text = block.text.strip()
                if not text:
                    continue
                bold = is_bold(block)
                if bold and len(text) < 80 and (
                    (text.startswith("AU ") and not text.startswith(NOT_PRODUCT)) or text in EXTRA_PRODUCT_TITLES
                ):
                    current = {"title": text, "source": fname, "category": category, "lines": []}
                    chunks.append(current)
                    continue
                if current is None:
                    current = {"title": category, "source": fname, "category": category, "lines": []}
                    chunks.append(current)
                style = block.style.name if block.style is not None else ""
                bullet = "List" in style or block._p.pPr is not None and block._p.pPr.numPr is not None
                if bold and len(text) < 80:
                    current["lines"].append(f"\n## {text}")
                else:
                    current["lines"].append(("- " if bullet else "") + text)
            else:
                if current is not None:
                    current["lines"].append(table_text(block))

    out = []
    for c in chunks:
        body = "\n".join(c["lines"]).strip()
        key = c["title"].lower()
        if key in seen_titles and _similar(seen_titles[key], body):
            continue  # duplicate section in the source KB
        seen_titles[key] = body
        cid = slug(c["title"])
        n = 2
        while any(o["id"] == cid for o in out):
            cid = f"{slug(c['title'])}-{n}"
            n += 1
        out.append({"id": cid, "title": c["title"], "source": c["source"], "category": c["category"],
                    "text": body, "words": len(body.split())})
    dest = ROOT / "data" / "kb" / "kb_chunks.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for o in out:
        print(f"{o['words']:5d}  {o['id']:45s} {o['source']}")
    print(f"{len(out)} chunks -> {dest}")


def _similar(a: str, b: str) -> bool:
    wa, wb = set(a.split()), set(b.split())
    return len(wa & wb) / max(1, len(wa | wb)) > 0.85


if __name__ == "__main__":
    main()
