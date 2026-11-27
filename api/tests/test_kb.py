from fastapi.testclient import TestClient


HEADERS = {"X-Lab-Group": "test-kb-01"}


def test_kb_info_describes_corpus_and_embedding_conventions(client: TestClient) -> None:
    response = client.get("/api/v1/kb", headers=HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["idioma"] == "pt-BR"
    assert body["documentos"] == 6
    assert body["chunks"] == 42
    assert body["categorias"] == ["avaria", "devolucao", "entrega", "faq", "garantia", "seguranca"]
    assert body["embeddings"]["modelo_sugerido"] == "intfloat/multilingual-e5-small"
    assert body["embeddings"]["prefixo_passagem"] == "passage: "
    assert body["embeddings"]["prefixo_consulta"] == "query: "
    assert body["embeddings"]["calculado_pela_api"] is False


def test_list_documents_and_filter_by_category(client: TestClient) -> None:
    all_docs = client.get("/api/v1/kb/documents", headers=HEADERS).json()
    returns = client.get("/api/v1/kb/documents?categoria=devolucao", headers=HEADERS).json()

    assert [d["doc"] for d in all_docs] == [
        "quantum_damage.md",
        "quantum_faq.md",
        "quantum_returns.md",
        "quantum_security.md",
        "quantum_shipping.md",
        "quantum_warranty.md",
    ]
    assert returns == [
        {
            "doc": "quantum_returns.md",
            "titulo": "Política de Trocas e Devoluções",
            "categoria": "devolucao",
            "versao": "3.2",
            "vigencia": "2026-01-01",
            "aplicacao": "compras entregues no Brasil",
            "secoes": 9,
            "links": {
                "self": "/api/v1/kb/documents/quantum_returns.md",
                "markdown": "/api/v1/kb/documents/quantum_returns.md/markdown",
                "chunks": "/api/v1/kb/chunks?doc=quantum_returns.md",
            },
        }
    ]


def test_get_document_returns_sections_in_order(client: TestClient) -> None:
    response = client.get("/api/v1/kb/documents/quantum_returns.md", headers=HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert [s["secao"] for s in body["conteudo"]] == ["1.1", "2.1", "3.1", "3.2", "3.3", "4.1", "5.1", "5.2", "6.1"]
    assert body["conteudo"][2]["titulo"] == "Direito de arrependimento: prazo para devolver"
    assert "30 dias corridos" in body["conteudo"][2]["texto"]


def test_markdown_endpoint_serves_original_file(client: TestClient) -> None:
    response = client.get("/api/v1/kb/documents/quantum_warranty.md/markdown", headers=HEADERS)

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/markdown; charset=utf-8"
    assert response.text.startswith("# Política de Garantia\n")
    assert "## 2.1 Defeito nos primeiros 30 dias após a entrega" in response.text


def test_chunks_carry_metadata_for_indexing(client: TestClient) -> None:
    chunks = client.get("/api/v1/kb/chunks", headers=HEADERS).json()
    warranty = client.get("/api/v1/kb/chunks?categoria=garantia", headers=HEADERS).json()
    one_doc = client.get("/api/v1/kb/chunks?doc=quantum_faq.md", headers=HEADERS).json()

    assert len(chunks) == 42
    assert len({c["chunk_id"] for c in chunks}) == 42
    assert all(c["texto"] and c["caracteres"] == len(c["texto"]) for c in chunks)
    assert all("\n" not in c["texto"] for c in chunks)
    assert {c["doc"] for c in warranty} == {"quantum_warranty.md"}
    assert len(one_doc) == 7

    chunk = next(c for c in chunks if c["chunk_id"] == "quantum_returns.md#3.1")
    assert set(chunk) == {"chunk_id", "doc", "secao", "titulo", "categoria", "versao", "vigencia", "texto", "caracteres"}
    assert chunk["versao"] == "3.2"
    assert chunk["vigencia"] == "2026-01-01"


def test_get_section_and_not_found_errors(client: TestClient) -> None:
    section = client.get("/api/v1/kb/documents/quantum_damage.md/sections/2.1", headers=HEADERS)
    missing_doc = client.get("/api/v1/kb/documents/quantum_payments.md", headers=HEADERS)
    missing_md = client.get("/api/v1/kb/documents/quantum_payments.md/markdown", headers=HEADERS)
    missing_section = client.get("/api/v1/kb/documents/quantum_damage.md/sections/9.9", headers=HEADERS)

    assert section.status_code == 200
    assert section.json()["chunk_id"] == "quantum_damage.md#2.1"
    assert section.json()["titulo"] == "Produto entregue quebrado ou avariado"
    assert missing_doc.status_code == 404
    assert missing_doc.json() == {"detail": "Document not found"}
    assert missing_md.status_code == 404
    assert missing_section.status_code == 404
    assert missing_section.json() == {"detail": "Section not found"}


def test_kb_reads_are_audited_with_lab_group(client: TestClient) -> None:
    client.get("/api/v1/kb/chunks?doc=quantum_faq.md", headers=HEADERS)
    events = client.get("/api/v1/events?event_type=kb_lookup", headers=HEADERS).json()

    assert any(e["resource_id"] == "chunks" and e["lab_group"] == "test-kb-01" for e in events)


def test_meta_reports_knowledge_base(client: TestClient) -> None:
    body = client.get("/api/v1/meta", headers=HEADERS).json()

    assert body["knowledge_base"] == {
        "version": "2026.09",
        "documents": 6,
        "chunks": 42,
        "endpoint": "/api/v1/kb",
    }
