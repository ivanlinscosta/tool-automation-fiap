"""Knowledge base of Quantum Commerce policies, served read-only by /api/v1/kb.

Each document is a Markdown file named ``quantum_*.md`` in ``docs/``:

    # Title
    - Documento: quantum_returns.md
    - Versão: 3.2
    - Vigência: 2026-01-01
    ...
    ## 3.1 Section title
    Section body.

Every ``## `` heading becomes one chunk. The API never computes embeddings: students fetch
the chunks and index them with their own embedding model.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DOCS_DIR = Path(__file__).resolve().parent / "docs"

KB_VERSION = "2026.09"
KB_LANGUAGE = "pt-BR"

_HEADER_LINE = re.compile(r"^-\s*([^:]+):\s*(.+)$")
_SECTION_NUMBER = re.compile(r"^\d+(?:\.\d+)*$")


@dataclass(frozen=True)
class Section:
    secao: str
    titulo: str
    texto: str


@dataclass(frozen=True)
class Document:
    doc: str
    titulo: str
    categoria: str
    versao: str
    vigencia: str
    aplicacao: str
    markdown: str
    sections: tuple[Section, ...]


def _key(label: str) -> str:
    normalized = unicodedata.normalize("NFKD", label.strip().lower())
    return "".join(ch for ch in normalized if not unicodedata.combining(ch))


def _parse(path: Path) -> Document:
    markdown = path.read_text(encoding="utf-8")
    header, *blocks = re.split(r"^## ", markdown, flags=re.MULTILINE)

    title = ""
    meta: dict[str, str] = {}
    for line in header.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
        elif match := _HEADER_LINE.match(line.strip()):
            meta[_key(match.group(1))] = match.group(2).strip()

    sections: list[Section] = []
    for block in blocks:
        heading, _, body = block.partition("\n")
        number, _, rest = heading.strip().partition(" ")
        if not _SECTION_NUMBER.match(number):
            raise ValueError(f"{path.name}: section heading must start with a number: '## {heading}'")
        text = " ".join(body.split())
        if text:
            sections.append(Section(secao=number, titulo=rest.strip(), texto=text))

    return Document(
        doc=path.name,
        titulo=title,
        categoria=meta.get("categoria", ""),
        versao=meta.get("versao", ""),
        vigencia=meta.get("vigencia", ""),
        aplicacao=meta.get("aplicacao", ""),
        markdown=markdown,
        sections=tuple(sections),
    )


@lru_cache(maxsize=1)
def load_documents() -> tuple[Document, ...]:
    return tuple(_parse(path) for path in sorted(DOCS_DIR.glob("quantum_*.md")))


def get_document(doc: str) -> Document | None:
    return next((d for d in load_documents() if d.doc == doc), None)
