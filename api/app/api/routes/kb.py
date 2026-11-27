from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...kb.loader import KB_LANGUAGE, KB_VERSION, Document, Section, get_document, load_documents
from ...services.audit_service import create_event


router = APIRouter()

EMBEDDING_GUIDE = {
    "modelo_sugerido": "intfloat/multilingual-e5-small",
    "prefixo_passagem": "passage: ",
    "prefixo_consulta": "query: ",
    "normalizar": True,
    "similaridade": "cosseno",
    "calculado_pela_api": False,
}


class KbSection(BaseModel):
    secao: str
    titulo: str
    texto: str


class KbChunk(BaseModel):
    chunk_id: str
    doc: str
    secao: str
    titulo: str
    categoria: str
    versao: str
    vigencia: str
    texto: str
    caracteres: int


class KbDocumentSummary(BaseModel):
    doc: str
    titulo: str
    categoria: str
    versao: str
    vigencia: str
    aplicacao: str
    secoes: int
    links: dict[str, str]


class KbDocument(KbDocumentSummary):
    conteudo: list[KbSection]


class KbInfo(BaseModel):
    nome: str
    versao: str
    idioma: str
    documentos: int
    chunks: int
    categorias: list[str]
    chunking: dict[str, str]
    embeddings: dict[str, str | bool]
    links: dict[str, str]


def _summary(document: Document) -> KbDocumentSummary:
    base = f"/api/v1/kb/documents/{document.doc}"
    return KbDocumentSummary(
        doc=document.doc,
        titulo=document.titulo,
        categoria=document.categoria,
        versao=document.versao,
        vigencia=document.vigencia,
        aplicacao=document.aplicacao,
        secoes=len(document.sections),
        links={"self": base, "markdown": f"{base}/markdown", "chunks": f"/api/v1/kb/chunks?doc={document.doc}"},
    )


def _chunk(document: Document, section: Section) -> KbChunk:
    return KbChunk(
        chunk_id=f"{document.doc}#{section.secao}",
        doc=document.doc,
        secao=section.secao,
        titulo=section.titulo,
        categoria=document.categoria,
        versao=document.versao,
        vigencia=document.vigencia,
        texto=section.texto,
        caracteres=len(section.texto),
    )


def _require_document(doc: str) -> Document:
    document = get_document(doc)
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return document


def _audit(db: Session, lab_group: str, resource_id: str, metadata: dict) -> None:
    _ = create_event(
        db=db,
        event_type="kb_lookup",
        lab_group=lab_group,
        resource_type="kb",
        resource_id=resource_id,
        metadata=metadata,
    )


@router.get(
    "/api/v1/kb",
    response_model=KbInfo,
    tags=["Knowledge Base"],
    operation_id="get_kb_info",
)
async def get_kb_info(
    x_lab_group: str = Header(default="anonymous", alias="X-Lab-Group"),
    db: Session = Depends(get_db),
) -> KbInfo:
    documents = load_documents()
    _audit(db, x_lab_group, "info", {})
    return KbInfo(
        nome="Base de conhecimento Quantum Commerce",
        versao=KB_VERSION,
        idioma=KB_LANGUAGE,
        documentos=len(documents),
        chunks=sum(len(d.sections) for d in documents),
        categorias=sorted({d.categoria for d in documents}),
        chunking={
            "estrategia": "um chunk por seção '## ' de cada documento",
            "id": "<doc>#<secao>, ex.: quantum_returns.md#3.1",
        },
        embeddings=EMBEDDING_GUIDE,
        links={"documentos": "/api/v1/kb/documents", "chunks": "/api/v1/kb/chunks"},
    )


@router.get(
    "/api/v1/kb/documents",
    response_model=list[KbDocumentSummary],
    tags=["Knowledge Base"],
    operation_id="list_kb_documents",
)
async def list_kb_documents(
    categoria: str | None = Query(default=None, description="Filtra por categoria, ex.: devolucao"),
    x_lab_group: str = Header(default="anonymous", alias="X-Lab-Group"),
    db: Session = Depends(get_db),
) -> list[KbDocumentSummary]:
    documents = [d for d in load_documents() if categoria is None or d.categoria == categoria]
    _audit(db, x_lab_group, "documents", {"categoria": categoria, "results": len(documents)})
    return [_summary(d) for d in documents]


@router.get(
    "/api/v1/kb/documents/{doc}",
    response_model=KbDocument,
    tags=["Knowledge Base"],
    operation_id="get_kb_document",
)
async def get_kb_document(
    doc: str = Path(..., description="Nome do arquivo, ex.: quantum_returns.md"),
    x_lab_group: str = Header(default="anonymous", alias="X-Lab-Group"),
    db: Session = Depends(get_db),
) -> KbDocument:
    document = get_document(doc)
    _audit(db, x_lab_group, doc, {"found": document is not None})
    document = _require_document(doc)
    return KbDocument(
        **_summary(document).model_dump(),
        conteudo=[KbSection(secao=s.secao, titulo=s.titulo, texto=s.texto) for s in document.sections],
    )


@router.get(
    "/api/v1/kb/documents/{doc}/markdown",
    response_class=Response,
    tags=["Knowledge Base"],
    operation_id="get_kb_document_markdown",
    responses={200: {"content": {"text/markdown": {}}, "description": "Documento original em Markdown"}},
)
async def get_kb_document_markdown(
    doc: str = Path(..., description="Nome do arquivo, ex.: quantum_returns.md"),
    x_lab_group: str = Header(default="anonymous", alias="X-Lab-Group"),
    db: Session = Depends(get_db),
) -> Response:
    document = get_document(doc)
    _audit(db, x_lab_group, doc, {"found": document is not None, "format": "markdown"})
    document = _require_document(doc)
    return Response(
        content=document.markdown,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'inline; filename="{document.doc}"'},
    )


@router.get(
    "/api/v1/kb/documents/{doc}/sections/{secao}",
    response_model=KbChunk,
    tags=["Knowledge Base"],
    operation_id="get_kb_section",
)
async def get_kb_section(
    doc: str = Path(..., description="Nome do arquivo, ex.: quantum_returns.md"),
    secao: str = Path(..., description="Número da seção, ex.: 3.1"),
    x_lab_group: str = Header(default="anonymous", alias="X-Lab-Group"),
    db: Session = Depends(get_db),
) -> KbChunk:
    document = get_document(doc)
    section = next((s for s in document.sections if s.secao == secao), None) if document else None
    _audit(db, x_lab_group, f"{doc}#{secao}", {"found": section is not None})
    document = _require_document(doc)
    if section is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Section not found")
    return _chunk(document, section)


@router.get(
    "/api/v1/kb/chunks",
    response_model=list[KbChunk],
    tags=["Knowledge Base"],
    operation_id="list_kb_chunks",
)
async def list_kb_chunks(
    doc: str | None = Query(default=None, description="Filtra por documento, ex.: quantum_returns.md"),
    categoria: str | None = Query(default=None, description="Filtra por categoria, ex.: garantia"),
    x_lab_group: str = Header(default="anonymous", alias="X-Lab-Group"),
    db: Session = Depends(get_db),
) -> list[KbChunk]:
    chunks = [
        _chunk(d, s)
        for d in load_documents()
        if (doc is None or d.doc == doc) and (categoria is None or d.categoria == categoria)
        for s in d.sections
    ]
    _audit(db, x_lab_group, "chunks", {"doc": doc, "categoria": categoria, "results": len(chunks)})
    return chunks
