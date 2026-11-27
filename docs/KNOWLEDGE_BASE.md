# Base de conhecimento · Quantum Commerce

A Quantum Commerce API serve, além dos dados transacionais (pedidos, produtos, envios), a **base de
conhecimento** da empresa: as políticas de devolução, avaria, garantia, entrega, segurança e as
perguntas frequentes, em português.

O objetivo é que os alunos consumam esse conteúdo pela API e o indexem com um **modelo de
embeddings**, para responder perguntas de clientes com busca semântica (RAG).

> **A API não calcula embeddings.** Ela entrega o texto já dividido em trechos (chunks), com
> metadados. Gerar os vetores, guardar o índice e buscar por similaridade é trabalho de quem consome.

---

## 1. Endpoints

Base URL em produção: `https://tool-automation-fiap-production.up.railway.app`. Todas as rotas são
`GET`, sem autenticação. Envie o `X-Lab-Group` do seu grupo: cada leitura gera um evento
`kb_lookup` na auditoria.

| Rota | O que devolve |
|---|---|
| `GET /api/v1/kb` | Resumo: versão da base, número de documentos e chunks, categorias e convenções de embeddings |
| `GET /api/v1/kb/documents` | Lista de documentos com versão, vigência e número de seções. Filtro: `?categoria=` |
| `GET /api/v1/kb/documents/{doc}` | Um documento com todas as seções, em JSON |
| `GET /api/v1/kb/documents/{doc}/markdown` | O arquivo original em Markdown (`text/markdown`) |
| `GET /api/v1/kb/documents/{doc}/sections/{secao}` | Um chunk, ex.: `quantum_returns.md/sections/3.1` |
| `GET /api/v1/kb/chunks` | Todos os chunks, prontos para indexar. Filtros: `?doc=` e `?categoria=` |

Erros: `404 {"detail": "Document not found"}` e `404 {"detail": "Section not found"}`.

```bash
BASE=https://tool-automation-fiap-production.up.railway.app
G="X-Lab-Group: grupo-03"

curl -s -H "$G" "$BASE/api/v1/kb"
curl -s -H "$G" "$BASE/api/v1/kb/documents"
curl -s -H "$G" "$BASE/api/v1/kb/chunks?doc=quantum_returns.md"
curl -s -H "$G" "$BASE/api/v1/kb/documents/quantum_returns.md/markdown"
```

---

## 2. Conteúdo

| Documento | Título | Categoria | Versão | Vigência | Seções |
|---|---|---|---|---|---|
| `quantum_returns.md` | Política de Trocas e Devoluções | `devolucao` | 3.2 | 2026-01-01 | 9 |
| `quantum_damage.md` | Política de Avarias e Extravios | `avaria` | 1.4 | 2026-03-01 | 7 |
| `quantum_warranty.md` | Política de Garantia | `garantia` | 2.1 | 2026-01-01 | 6 |
| `quantum_shipping.md` | Política de Entregas | `entrega` | 2.0 | 2026-01-01 | 7 |
| `quantum_faq.md` | Perguntas Frequentes | `faq` | 4.0 | 2026-07-01 | 7 |
| `quantum_security.md` | Segurança e Conduta do Atendimento | `seguranca` | 1.1 | 2026-02-01 | 6 |

Total: **6 documentos, 42 chunks**. As regras são coerentes com o que a API aplica: a janela de
devolução por país é a mesma de `POST /returns/check-eligibility`, e o limite de R$ 500,00 para
aprovação humana é o mesmo de `POST /refunds`.

### Formato dos documentos

```markdown
# Política de Trocas e Devoluções

- Documento: quantum_returns.md
- Categoria: devolucao
- Versão: 3.2
- Vigência: 2026-01-01
- Aplicação: compras entregues no Brasil

## 3.1 Direito de arrependimento: prazo para devolver

O cliente que se arrependeu da compra pode devolver o produto em até 30 dias corridos...
```

Cada título `## ` é um chunk. O número no início do título é a `secao`, que o agente cita como fonte.

### Formato de um chunk

`GET /api/v1/kb/documents/quantum_returns.md/sections/3.1`

```json
{
  "chunk_id": "quantum_returns.md#3.1",
  "doc": "quantum_returns.md",
  "secao": "3.1",
  "titulo": "Direito de arrependimento: prazo para devolver",
  "categoria": "devolucao",
  "versao": "3.2",
  "vigencia": "2026-01-01",
  "texto": "O cliente que se arrependeu da compra pode devolver o produto em até 30 dias corridos, contados a partir da data de entrega. ...",
  "caracteres": 392
}
```

| Campo | Uso |
|---|---|
| `chunk_id` | Identificador único (`<doc>#<secao>`). Use como chave do índice. |
| `doc`, `secao` | O que o agente cita como fonte. |
| `titulo` | Título da seção. Vale incluir no texto que vai para o embedding. |
| `versao`, `vigencia` | Para saber se o índice está desatualizado e para citar a versão vigente. |
| `texto` | Corpo da seção, em uma linha (quebras de linha normalizadas). |
| `caracteres` | Tamanho do texto, útil para conferir se cabe no limite do modelo. |

---

## 3. Como consumir com embeddings

### 3.1 Passo a passo

1. **Baixe os chunks** com `GET /api/v1/kb/chunks`. É uma chamada só.
2. **Monte o texto de cada passagem.** Ex.: `titulo + ". " + texto`.
3. **Gere os embeddings das passagens** com o seu modelo e **guarde** os vetores junto com os
   metadados (`chunk_id`, `doc`, `secao`, `versao`). Não gere de novo a cada pergunta.
4. **Na pergunta do cliente**, gere o embedding da pergunta com o **mesmo modelo** e compare com
   os vetores das passagens por similaridade de cosseno.
5. **Fique com os `k` melhores** (ex.: 3) e descarte os que estiverem abaixo do seu limiar.
6. **Passe os trechos ao LLM** com `doc` e `secao`, para ele citar a fonte.

### 3.2 Modelo sugerido

`GET /api/v1/kb` informa as convenções:

```json
"embeddings": {
  "modelo_sugerido": "intfloat/multilingual-e5-small",
  "prefixo_passagem": "passage: ",
  "prefixo_consulta": "query: ",
  "normalizar": true,
  "similaridade": "cosseno",
  "calculado_pela_api": false
}
```

O `multilingual-e5-small` roda em CPU, entende português e é baixado na primeira execução
(`pip install sentence-transformers`). Pontos que mais causam erro:

| Cuidado | Por quê |
|---|---|
| Prefixo `passage: ` nos chunks e `query: ` na pergunta | A família e5 foi treinada assim. Sem os prefixos, a qualidade da busca cai. |
| `normalize_embeddings=True` | Com vetores normalizados, o produto escalar é igual ao cosseno. |
| O mesmo modelo na indexação e na busca | Vetores de modelos diferentes não são comparáveis. |
| Scores do e5 ficam concentrados (em geral entre 0,80 e 0,93) | Um limiar como 0,80 deixa passar quase tudo. Meça antes de escolher (ex.: Hit@3 com perguntas de teste). |

Qualquer outro modelo de embeddings serve (OpenAI, Gemini, Cohere etc.). O que muda são os prefixos
e a faixa típica de scores.

### 3.3 Exemplo: baixar os chunks em Python

```python
import httpx

BASE = "https://tool-automation-fiap-production.up.railway.app/api/v1"
HEADERS = {"X-Lab-Group": "grupo-03"}

info = httpx.get(f"{BASE}/kb", headers=HEADERS, timeout=10).json()
chunks = httpx.get(f"{BASE}/kb/chunks", headers=HEADERS, timeout=10).json()

print(info["versao"], len(chunks))            # 2026.09 42
print(chunks[0]["chunk_id"], chunks[0]["titulo"])
```

A partir daqui, `chunks` é a lista que vai para o modelo de embeddings.

### 3.4 Alternativa: baixar os arquivos Markdown

Se o seu projeto já sabe ler e dividir arquivos `quantum_*.md` (como o `kb.py` do lab de Prompt
Engineering), baixe os originais para uma pasta local:

```bash
BASE=https://tool-automation-fiap-production.up.railway.app/api/v1
mkdir -p dataset
for doc in $(curl -s "$BASE/kb/documents" | python3 -c "import json,sys; print(' '.join(d['doc'] for d in json.load(sys.stdin)))"); do
  curl -s -H "X-Lab-Group: grupo-03" "$BASE/kb/documents/$doc/markdown" -o "dataset/$doc"
done
```

---

## 4. Versionamento

- `GET /api/v1/kb` devolve a versão da base (`2026.09`) e `GET /api/v1/kb/documents` a versão de
  cada documento.
- Guarde a versão junto com o índice. Se ela mudar, gere os embeddings de novo.
- O conteúdo é fixo e determinístico: todas as equipes leem exatamente o mesmo texto.

---

## 5. Para quem mantém a API

- Os documentos ficam em `api/app/kb/docs/quantum_*.md` e são lidos uma vez, quando a API sobe.
  Para editar a base, altere os arquivos e faça um novo deploy.
- Todo documento precisa do cabeçalho (`- Chave: valor`) antes da primeira seção, e todo título
  `## ` precisa começar com um número (`## 3.1 ...`); caso contrário, a API não sobe.
- Mudou o conteúdo? Atualize a `Versão` do documento e o `KB_VERSION` em `api/app/kb/loader.py`,
  e ajuste os números esperados em `api/tests/test_kb.py`.
