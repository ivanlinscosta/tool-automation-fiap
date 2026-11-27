# Quantum Commerce API — Documentação técnica

Documentação da **API principal (e-commerce)** da Quantum Commerce: acesso em
produção, convenções, endpoints, contratos de request/response, regras de
negócio e mapa de dados.

Os 12 laboratórios de workflow (`/api/v1/labs/...`) não fazem parte deste
documento. Eles estão em [production-api-guide.md](production-api-guide.md) e
[student-workflow-labs.md](student-workflow-labs.md).

> Fonte: código em `api/app/` (rotas, modelos SQLAlchemy/Pydantic, seed). As
> respostas de exemplo foram geradas executando a API contra um banco recém-semeado.
> O acesso em produção foi verificado com chamadas `GET` em 2026-10-18.

---

## Sumário

1. [Acesso em produção](#1-acesso-em-produção)
2. [Convenções](#2-convenções)
3. [Índice de endpoints](#3-índice-de-endpoints)
4. [Contratos por domínio](#4-contratos-por-domínio)
5. [Regras de negócio](#5-regras-de-negócio)
6. [Mapa de dados](#6-mapa-de-dados)
7. [Fluxos de ponta a ponta](#7-fluxos-de-ponta-a-ponta)
8. [Pontos de atenção](#8-pontos-de-atenção)

---

## 1. Acesso em produção

| Item | Valor |
|---|---|
| **Base URL** | `https://tool-automation-fiap-production.up.railway.app` |
| **Prefixo da API** | `/api/v1` |
| **Swagger UI** | `https://tool-automation-fiap-production.up.railway.app/docs` |
| **ReDoc** | `https://tool-automation-fiap-production.up.railway.app/redoc` |
| **OpenAPI (JSON)** | `https://tool-automation-fiap-production.up.railway.app/openapi.json` |
| **Healthcheck** | `GET /health` (usado pelo Railway) e `GET /api/v1/health` |
| **Versão** | `2.0.0` |
| **Hospedagem** | Railway, build via `Dockerfile` (Python 3.12, Uvicorn) |
| **Banco** | SQLite (`sqlite:///./quantum_commerce.db`) no filesystem do container |
| **Autenticação** | Nenhuma. A API é pública por design (uso em sala de aula). |
| **CORS** | `*` (qualquer origem, sem credenciais) |
| **Formato** | JSON UTF-8. `Content-Type: application/json` em todo `POST`. |

```bash
export BASE=https://tool-automation-fiap-production.up.railway.app

curl -s "$BASE/health"
# {"status":"ok","service":"quantum-commerce-api","version":"2.0.0"}

curl -s "$BASE/api/v1/meta"
```

### 1.1 Headers

| Header | Direção | Obrigatório | Efeito |
|---|---|---|---|
| `X-Lab-Group` | request | não (default `anonymous`) | Identifica a equipe. É gravado em todo registro criado e em todo evento de auditoria. **Também filtra leituras** em aprovações, reembolsos, casos de suporte, interações e eventos ([2.3](#23-escopo-por-x-lab-group)). Não é autenticação. |
| `Idempotency-Key` | request | não | Honrado em `POST /returns`, `/support/cases`, `/approvals`, `/refunds` ([2.4](#24-idempotência)). |
| `X-Request-ID` | request/response | não | Se enviado, é ecoado na resposta; se não, o servidor gera um UUID e devolve no header. Útil para correlacionar logs. |
| `Content-Type` | request | em `POST` | `application/json` |

### 1.2 Configuração em produção

Nenhum valor abaixo é sobrescrito no Railway; valem os defaults de `api/app/config.py`.

| Variável | Valor | Efeito na API principal |
|---|---|---|
| `APP_NAME` | `Quantum Commerce API` | Retornado em `/api/v1/meta` |
| `ENVIRONMENT` | `development` | Só informativo (nenhuma lógica depende dele) |
| `VERSION` | `2.0.0` | Retornado em `/api/v1/meta` |
| `DATABASE_URL` | `sqlite:///./quantum_commerce.db` | Banco local do container |
| `CORS_ORIGINS` | `*` | CORS aberto |
| `LOG_LEVEL` | `INFO` | Log por request: `request_id`, `lab_group`, método, path, status, tempo |
| `REFUND_APPROVAL_THRESHOLD` | `500.0` | Reembolsos acima de R$ 500,00 exigem aprovação aprovada |
| `RETURN_WINDOW_DAYS` | `30` | Declarada, mas **não é lida**: a janela vem da tabela por país em `returns.py` |

A porta é injetada pelo Railway em `PORT` e consumida pelo `CMD` do Dockerfile.

---

## 2. Convenções

### 2.1 Data de referência

O dataset é determinístico e "congelado" em **2026-09-13**. Elegibilidade de
devolução e vigência de promoções usam essa data fixa, não o relógio do
servidor. Registros criados via API (casos, aprovações, reembolsos, interações,
eventos) recebem o horário real (UTC); devoluções criadas recebem
`2026-09-13T00:00:00`.

### 2.2 Erros

Todo erro de negócio usa o formato padrão do FastAPI:

```json
{ "detail": "Order not found" }
```

Erros de validação de schema (`422`) trazem a lista do Pydantic:

```json
{
  "detail": [
    { "type": "missing", "loc": ["body", "reason"], "msg": "Field required", "input": {} }
  ]
}
```

| Código | Quando |
|---|---|
| `200` | Leitura, ou replay idempotente de um `POST` |
| `201` | Recurso criado |
| `400` | Reembolso acima do limite sem aprovação válida |
| `404` | Recurso não encontrado (ou pertence a outro `X-Lab-Group`) |
| `409` | Aprovação já decidida, ou `Idempotency-Key` reusada para outro tipo de recurso |
| `422` | Body/query inválido; `promotions/eligible` sem `customer_id` nem `sku` |
| `429` | Só em `/api/v1/lab/rate-limit` |
| `500` | Só em `/api/v1/lab/error` (ou falha real) |

A API principal **não** aceita `?scenario=` (isso existe só nos labs).

### 2.3 Escopo por `X-Lab-Group`

O header separa os dados de cada equipe, mas não em todos os recursos:

| Recurso | Leitura filtrada pelo header? | Observação |
|---|---|---|
| Customers, products, inventory, orders, shipments, policies, promotions | não | Dados mestres, iguais para todos |
| Returns | **não** | Qualquer grupo lê qualquer devolução |
| Support cases | **sim, estrito** | `GET /support/cases/{id}` e `/customers/{id}/support-cases` só veem casos do próprio grupo |
| Approvals | **sim, estrito** | Idem; também vale para `POST /approvals/{id}/decision` |
| Refunds | **sim, estrito** | Idem; e a aprovação usada no reembolso precisa ser do mesmo grupo |
| Interactions | sim, exceto `anonymous` | `anonymous` vê todas |
| Events | sim, exceto `anonymous` | `anonymous` vê todos |

> **Registros do seed pertencem ao grupo `system`.** Os 20 casos de suporte, 10
> aprovações, 2 reembolsos e 12 interações iniciais têm `lab_group = "system"`.
> Para lê-los em rotas de escopo estrito, envie `X-Lab-Group: system`.
> Verificado em produção: `GET /api/v1/approvals/APR-1002` responde `404` sem o
> header e `200` com `X-Lab-Group: system`.

### 2.4 Idempotência

Rotas: `POST /api/v1/returns`, `/support/cases`, `/approvals`, `/refunds`.

| Situação | Resposta |
|---|---|
| Sem `Idempotency-Key` | Cria sempre um novo recurso (`201`) |
| Chave nova (no grupo) | Cria o recurso (`201`) e guarda `chave → recurso` |
| Mesma chave, mesmo grupo, mesmo tipo de recurso | **`200`** com o recurso criado na primeira vez. O body da nova chamada é ignorado (não é comparado). |
| Mesma chave, mesmo grupo, tipo diferente | **`409`** `Idempotency-Key 'k' was already used for return RET-90016 and cannot be reused for approval` |
| Mesma chave já usada por **outro grupo** | **`500`**, mas o recurso **é criado** (ver [8](#8-pontos-de-atenção)) |

Recomendação: use um UUID por operação de negócio (`uuidgen`).

### 2.5 Auditoria

Quase toda rota grava um evento na tabela `events` (inclusive leituras), com o
`X-Lab-Group` e um `metadata_json`. Consulte em `GET /api/v1/events`. Tipos em
[6.4](#64-domínios-de-valores-enums).

### 2.6 Listagens

A API principal **não pagina**: as listas devolvem um array JSON simples.
Limites: `customers/search` até 100 itens; `customers/{id}/orders` `limit`
1–100 (padrão 20); `interactions` e `events` `limit` 1–500 (padrão 100). As
demais listas devolvem todos os registros que casam com o filtro.

---

## 3. Índice de endpoints

51 operações (50 paths). Todos os paths abaixo são relativos à base URL.

| # | Método | Path | Domínio | Escreve? | Idempotency-Key |
|---|---|---|---|---|---|
| 1 | GET | `/` | Root | | |
| 2 | GET | `/health` | Health | | |
| 3 | GET | `/api/v1/health` | Health | | |
| 4 | GET | `/api/v1/meta` | Meta | | |
| 5 | GET | `/api/v1/customers/search` | Customers | evento | |
| 6 | GET | `/api/v1/customers/{customer_id}` | Customers | evento | |
| 7 | GET | `/api/v1/customers/{customer_id}/context` | Customers | evento | |
| 8 | GET | `/api/v1/customers/{customer_id}/orders` | Customers | evento | |
| 9 | GET | `/api/v1/customers/{customer_id}/recommendation-context` | Customers | evento | |
| 10 | GET | `/api/v1/customers/{customer_id}/returns` | Returns | evento | |
| 11 | GET | `/api/v1/customers/{customer_id}/support-cases` | Support | evento | |
| 12 | GET | `/api/v1/products/search` | Products | evento | |
| 13 | GET | `/api/v1/products/{sku}` | Products | evento | |
| 14 | GET | `/api/v1/catalog/stats` | Products | evento | |
| 15 | GET | `/api/v1/inventory/{sku}` | Inventory | evento | |
| 16 | GET | `/api/v1/inventory/{sku}/availability` | Inventory | evento | |
| 17 | GET | `/api/v1/orders/{order_id}` | Orders | evento | |
| 18 | GET | `/api/v1/orders/{order_id}/shipment` | Orders | evento | |
| 19 | GET | `/api/v1/shipments/{shipment_id}` | Logistics | evento | |
| 20 | GET | `/api/v1/policies` | Policies | evento | |
| 21 | GET | `/api/v1/policies/search` | Policies | evento | |
| 22 | GET | `/api/v1/policies/{policy_id}` | Policies | evento | |
| 23 | POST | `/api/v1/returns/check-eligibility` | Returns | evento | |
| 24 | POST | `/api/v1/returns` | Returns | **sim** | ✅ |
| 25 | GET | `/api/v1/returns/{return_id}` | Returns | | |
| 26 | POST | `/api/v1/support/priority/check` | Support | evento | |
| 27 | POST | `/api/v1/support/cases` | Support | **sim** | ✅ |
| 28 | GET | `/api/v1/support/cases/{case_id}` | Support | | |
| 29 | POST | `/api/v1/approvals` | Approvals | **sim** | ✅ |
| 30 | GET | `/api/v1/approvals/{approval_id}` | Approvals | | |
| 31 | POST | `/api/v1/approvals/{approval_id}/decision` | Approvals | **sim** | |
| 32 | POST | `/api/v1/refunds` | Refunds | **sim** | ✅ |
| 33 | GET | `/api/v1/refunds/{refund_id}` | Refunds | | |
| 34 | GET | `/api/v1/promotions` | Promotions | evento | |
| 35 | GET | `/api/v1/promotions/eligible` | Promotions | evento | |
| 36 | GET | `/api/v1/promotions/{promotion_id}` | Promotions | evento | |
| 37 | POST | `/api/v1/interactions` | Interactions | **sim** | |
| 38 | GET | `/api/v1/interactions` | Interactions | evento | |
| 39 | GET | `/api/v1/interactions/{interaction_id}` | Interactions | | |
| 40 | GET | `/api/v1/events` | Events | | |
| 41 | GET | `/api/v1/lab/slow` | Lab | | |
| 42 | GET | `/api/v1/lab/error` | Lab | evento | |
| 43 | GET | `/api/v1/lab/rate-limit` | Lab | | |
| 44 | GET | `/api/v1/lab/not-found` | Lab | | |
| 45 | POST | `/api/v1/lab/validation` | Lab | | |
| 46 | GET | `/api/v1/kb` | Knowledge Base | evento | |
| 47 | GET | `/api/v1/kb/documents` | Knowledge Base | evento | |
| 48 | GET | `/api/v1/kb/documents/{doc}` | Knowledge Base | evento | |
| 49 | GET | `/api/v1/kb/documents/{doc}/markdown` | Knowledge Base | evento | |
| 50 | GET | `/api/v1/kb/documents/{doc}/sections/{secao}` | Knowledge Base | evento | |
| 51 | GET | `/api/v1/kb/chunks` | Knowledge Base | evento | |

"evento" = grava só o evento de auditoria; "sim" = cria ou altera um registro de negócio.

---

## 4. Contratos por domínio

Convenção das tabelas: **obr.** = obrigatório. Tipos JSON: `string`, `number`,
`integer`, `boolean`, `date` (`YYYY-MM-DD`), `datetime` (ISO 8601, sem fuso
quando vem do banco; com `Z` nos eventos de shipment).

### 4.1 Root, Health e Meta

#### `GET /`
```json
{ "service": "Quantum Commerce API", "version": "2.0.0", "docs": "/docs", "api_base": "/api/v1" }
```

#### `GET /health` · `GET /api/v1/health`
```json
{ "status": "ok", "service": "quantum-commerce-api", "version": "2.0.0" }
```

#### `GET /api/v1/meta`
Metadados do serviço e contagem atual de cada tabela (as contagens mudam
conforme os alunos criam registros).

```json
{
  "service": "Quantum Commerce API",
  "version": "2.0.0",
  "api_base": "/api/v1",
  "docs": "/docs",
  "health": "/api/v1/health",
  "openapi": "/openapi.json",
  "environment": "development",
  "seed_today": "2026-09-13",
  "seeded_entities": {
    "customers": 50, "products": 171, "orders": 91, "shipments": 77,
    "policies": 20, "support_cases": 20, "return_records": 15, "approvals": 12,
    "refunds": 2, "promotions": 6, "interactions": 12, "events": 1586
  },
  "lab_endpoints": ["/api/v1/lab/slow", "/api/v1/lab/error", "/api/v1/lab/rate-limit", "/api/v1/lab/not-found", "/api/v1/lab/validation"],
  "links": {}
}
```
*(valores reais de produção em 2026-10-18)*

---

### 4.2 Customers

#### Objeto `Customer`

| Campo | Tipo | Exemplo |
|---|---|---|
| `id` | string | `CUS-1001` |
| `name` | string | `Marina Oliveira` |
| `email` | string | `marina.oliveira@example.com` |
| `country` | string | `BR` |
| `city` | string | `São Paulo` |
| `segment` | string | `premium` \| `standard` \| `budget` |
| `loyalty_tier` | string | `platinum` \| `gold` \| `silver` \| `bronze` \| `none` |
| `customer_since` | date | `2021-03-12` |
| `lifetime_value` | number | `18450.9` |
| `preferred_channel` | string | `chat` \| `email` \| `whatsapp` \| `phone` \| `web` |

`total_orders` existe no banco mas não é exposto neste objeto (aparece em `/context`).

#### `GET /api/v1/customers/search`

| Query | Tipo | Obr. | Regra |
|---|---|---|---|
| `name` | string | não | contém, sem diferenciar maiúsculas |
| `email` | string | não | contém, sem diferenciar maiúsculas |

Retorna `Customer[]`, ordenado por nome, no máximo 100. Sem filtros, retorna os
primeiros 100 por nome (ou seja, todos os 50). Nunca retorna 404 (lista vazia).

```bash
curl -s "$BASE/api/v1/customers/search?name=Marina"
```
```json
[{"id":"CUS-1001","name":"Marina Oliveira","email":"marina.oliveira@example.com","country":"BR","city":"São Paulo","segment":"premium","loyalty_tier":"gold","customer_since":"2021-03-12","lifetime_value":18450.9,"preferred_channel":"whatsapp"}]
```

#### `GET /api/v1/customers/{customer_id}`
Retorna `Customer`. `404 {"detail":"Customer not found"}`.

#### `GET /api/v1/customers/{customer_id}/context`
Resumo operacional para agentes de atendimento.

| Campo | Tipo | Cálculo |
|---|---|---|
| `customer_id` | string | |
| `segment` | string | |
| `loyalty_tier` | string | |
| `total_orders` | integer | valor gravado no cadastro (histórico, não a contagem de `orders`) |
| `open_orders` | integer | pedidos com status `pending`, `confirmed`, `awaiting_pickup`, `shipped`, `in_transit` |
| `open_support_cases` | integer | casos `open`, `in_progress`, `waiting_customer` (de **todos** os grupos) |
| `returns_last_12_months` | integer | devoluções com `created_at` nos últimos 365 dias **pelo relógio real** |
| `lifetime_value` | number | |

```json
{"customer_id":"CUS-1001","segment":"premium","loyalty_tier":"gold","total_orders":47,"open_orders":2,"open_support_cases":1,"returns_last_12_months":2,"lifetime_value":18450.9}
```

#### `GET /api/v1/customers/{customer_id}/orders`

| Query | Tipo | Obr. | Default |
|---|---|---|---|
| `status` | string | não | — (igualdade exata, ver enum de pedidos) |
| `limit` | integer 1–100 | não | `20` |

Retorna `Order[]` (ver [4.5](#45-orders-e-logistics)), mais recentes primeiro. `404` se o cliente não existe.

#### `GET /api/v1/customers/{customer_id}/recommendation-context`

| Campo | Tipo | Cálculo |
|---|---|---|
| `customer_id` | string | |
| `recent_categories` | string[] | até 3 categorias mais compradas |
| `recent_products` | string[] | até 5 SKUs dos pedidos mais recentes |
| `preferred_brands` | string[] | até 3 marcas mais compradas |
| `average_order_value` | number | média de `orders.total` |
| `price_sensitivity` | string | `low` (> 1000), `medium` (> 300), `high` (≤ 300) |

```json
{"customer_id":"CUS-1001","recent_categories":["electronics","fashion","home"],"recent_products":["QTM-SNR-01070","QTM-HRC-01134","QTM-SNR-01067","QTM-LMP-01051","QTM-COF-01102"],"preferred_brands":["QuantumHome","QuantumTech","QuantumWear"],"average_order_value":3665.358,"price_sensitivity":"low"}
```

---

### 4.3 Products e Catalog

#### Objeto `Product`

| Campo | Tipo | Exemplo |
|---|---|---|
| `sku` | string | `QTM-NBK-00123` |
| `name` | string | `Notebook QuantumBook Pro 14` |
| `category` | string | ver enum |
| `subcategory` | string | `notebooks` |
| `brand` | string | `QuantumTech` |
| `price` | number | `7499.9` |
| `currency` | string | `BRL` |
| `active` | boolean | `true` |
| `rating` | number | `4.7` |

#### `GET /api/v1/products/search`

| Query | Tipo | Regra |
|---|---|---|
| `q` | string | contém no `name`, sem diferenciar maiúsculas |
| `category` | string | igualdade exata (ex.: `electronics`) |
| `brand` | string | igualdade exata (ex.: `QuantumTech`) |
| `min_price` | number | `price >= min_price` |
| `max_price` | number | `price <= max_price` |

Todos opcionais e combináveis (AND). Retorna `Product[]` ordenado por SKU, sem limite.

```bash
curl -s "$BASE/api/v1/products/search?category=electronics&brand=QuantumTech&max_price=1000"
```

#### `GET /api/v1/products/{sku}`
Retorna `Product`. `404 {"detail":"Product not found"}`.

#### `GET /api/v1/catalog/stats`
```json
{"total_skus":171,"active_skus":170,"categories":9,"countries":6}
```
`countries` = países distintos com estoque.

---

### 4.4 Inventory

#### `GET /api/v1/inventory/{sku}`
Estoque agregado por armazém (ordenado por `warehouse_id`).

| Campo | Tipo |
|---|---|
| `sku` | string |
| `total_available` | integer (soma de `available`) |
| `warehouses[]` | `{ warehouse_id, city, available, reserved }` |

```json
{"sku":"QTM-NBK-00123","total_available":37,"warehouses":[{"warehouse_id":"BR-RJ-01","city":"Rio de Janeiro","available":16,"reserved":2},{"warehouse_id":"BR-SP-01","city":"São Paulo","available":21,"reserved":4}]}
```

Erros: `404 Product not found`; `404 Inventory not found` (produto sem estoque cadastrado, ex.: `QTM-NBK-00150`).

#### `GET /api/v1/inventory/{sku}/availability`

| Query | Tipo | Obr. |
|---|---|---|
| `postal_code` | string | **sim** |

| Campo | Tipo |
|---|---|
| `sku` | string |
| `available` | boolean (`quantity > 0`) |
| `quantity` | integer (disponível **só no armazém atendido**) |
| `estimated_delivery_days` | integer |

Regra de roteamento pelo primeiro dígito do CEP em [5.5](#55-disponibilidade-por-cep).

```bash
curl -s "$BASE/api/v1/inventory/QTM-NBK-00123/availability?postal_code=01310-100"
# {"sku":"QTM-NBK-00123","available":true,"quantity":21,"estimated_delivery_days":2}
```

---

### 4.5 Orders e Logistics

#### Objeto `Order`

| Campo | Tipo |
|---|---|
| `id` | string (`ORD-2026-10001`) |
| `customer_id` | string |
| `status` | string (ver enum) |
| `created_at` | datetime |
| `total` | number |
| `currency` | string (`BRL`) |
| `items[]` | `{ sku, name, quantity, unit_price }` |

#### `GET /api/v1/orders/{order_id}`
```json
{"id":"ORD-2026-10001","customer_id":"CUS-1001","status":"in_transit","created_at":"2026-09-02T13:42:00","total":7899.8,"currency":"BRL","items":[{"sku":"QTM-NBK-00123","name":"Notebook QuantumBook Pro 14","quantity":1,"unit_price":7499.9},{"sku":"QTM-ACC-00017","name":"Mouse Quantum Air","quantity":1,"unit_price":399.9}]}
```
`404 Order not found`.

#### Objeto `Shipment`

| Campo | Tipo |
|---|---|
| `order_id` | string |
| `shipment_id` | string (`SHP-87421`) |
| `carrier` | string (`Quantum Logistics`, `Expresso Norte`) |
| `status` | string (ver enum) |
| `tracking_code` | string (`QTM982734BR`) |
| `estimated_delivery` | date |
| `last_update` | datetime |
| `events[]` | `{ timestamp, location, status, description }` em ordem cronológica |

#### `GET /api/v1/orders/{order_id}/shipment`
```json
{"order_id":"ORD-2026-10001","shipment_id":"SHP-87421","carrier":"Quantum Logistics","status":"in_transit","tracking_code":"QTM982734BR","estimated_delivery":"2026-09-14","last_update":"2026-09-12T22:15:00","events":[{"timestamp":"2026-09-02T13:42:00Z","location":"Centro de distribuição","status":"order_placed","description":"Pedido recebido e confirmado"},{"timestamp":"2026-09-03T13:42:00Z","location":"Centro de distribuição","status":"picked_up","description":"Coletado pela transportadora"},{"timestamp":"2026-09-05T13:42:00Z","location":"Hub de São Paulo","status":"in_transit","description":"Em trânsito para unidade de destino"}]}
```
Erros: `404 Order not found`; `404 Shipment not found` (os 14 pedidos `pending`/`confirmed` não têm envio, ex.: `ORD-2026-10031`).

#### `GET /api/v1/shipments/{shipment_id}`
Mesmo objeto `Shipment`. `404 Shipment not found`.

---

### 4.6 Policies

#### Objeto `Policy`

| Campo | Tipo |
|---|---|
| `id` | string (`POL-RETURN-001`) |
| `category` | string (ver enum) |
| `title` | string |
| `country` | string |
| `content` | string (texto da política) |
| `effective_from` | date (`2026-01-01` em todas) |

#### `GET /api/v1/policies`
Query opcionais `category` e `country` (igualdade exata). Retorna `Policy[]` ordenado por `id`.

#### `GET /api/v1/policies/search`
Query **obrigatória** `q`: busca em `title` e `content` (contém, sem diferenciar maiúsculas). Bom para RAG/tool calling.

```bash
curl -s "$BASE/api/v1/policies/search?q=reembolso"
```

#### `GET /api/v1/policies/{policy_id}`
```json
{"id":"POL-RETURN-001","category":"returns","title":"Política de devolução padrão","country":"BR","content":"Produtos podem ser devolvidos em até 30 dias corridos após a entrega, sem custo para o cliente. O item deve estar sem uso, com embalagem original e protocolo de devolução gerado.","effective_from":"2026-01-01"}
```
`404 Policy not found`.

---

### 4.7 Returns

#### `POST /api/v1/returns/check-eligibility`

**Request**

| Campo | Tipo | Obr. |
|---|---|---|
| `order_id` | string | sim |
| `sku` | string | sim |

**Response** (sempre `200`, mesmo para pedido inexistente)

| Campo | Tipo | Observação |
|---|---|---|
| `eligible` | boolean | |
| `reason` | string | `within_return_window`, `outside_return_window`, `order_not_delivered`, `product_not_in_order`, `order_not_found` |
| `days_since_delivery` | integer \| null | dias entre a entrega e 2026-09-13 |
| `return_window_days` | integer | janela do país do cliente (`0` se pedido não existe) |
| `policy_id` | string \| null | `POL-RETURN-001` quando elegível |

```bash
curl -s -X POST "$BASE/api/v1/returns/check-eligibility" \
  -H "Content-Type: application/json" \
  -d '{"order_id":"ORD-2026-10005","sku":"QTM-AUD-01023"}'
# {"eligible":true,"reason":"within_return_window","days_since_delivery":12,"return_window_days":30,"policy_id":"POL-RETURN-001"}
```

Regra completa em [5.1](#51-elegibilidade-de-devolução).

#### `POST /api/v1/returns` — aceita `Idempotency-Key`

**Request**

| Campo | Tipo | Obr. |
|---|---|---|
| `customer_id` | string | sim |
| `order_id` | string | sim (precisa existir) |
| `sku` | string | sim |
| `reason` | string | sim |

**Response `201`** (ou `200` em replay)
```json
{"return_id":"RET-90016","status":"requested","protocol":"QRET-2026-90016"}
```
Erros: `404 Order not found`; `409` conflito de chave.

> Não revalida elegibilidade, nem confere se o cliente é dono do pedido ou se o SKU está no pedido. Chame `check-eligibility` antes.

#### `GET /api/v1/returns/{return_id}`
```json
{"return_id":"RET-90001","protocol":"QRET-2026-90001","customer_id":"CUS-1001","order_id":"ORD-2026-10005","sku":"QTM-AUD-01023","reason":"Produto incompatível com minha necessidade","status":"requested","lab_group":"system","created_at":"2026-09-03T14:00:00"}
```
`404 Return not found`. Não filtra por grupo.

#### `GET /api/v1/customers/{customer_id}/returns`
Array do mesmo objeto, mais recentes primeiro. Cliente inexistente retorna `[]` (não 404).

---

### 4.8 Support

#### `POST /api/v1/support/priority/check`

**Request**

| Campo | Tipo | Obr. | Valores |
|---|---|---|---|
| `category` | string | sim | livre (só entra no texto do `rationale`) |
| `impact` | string | sim | `high`, `medium`, `low` (case-insensitive) |
| `urgency` | string | sim | `high`, `medium`, `low` (case-insensitive) |

**Response `200`**
```json
{"priority":"P1","sla_hours":2,"rationale":"Category 'delivery' was classified as P1 because impact is high and urgency is high, resulting in an SLA of 2 hours."}
```
Matriz em [5.2](#52-matriz-de-prioridade-de-suporte).

#### `POST /api/v1/support/cases` — aceita `Idempotency-Key`

**Request**

| Campo | Tipo | Obr. |
|---|---|---|
| `customer_id` | string | sim |
| `category` | string | sim |
| `summary` | string | sim |
| `description` | string | sim |

**Response `201`** (ou `200` em replay)
```json
{"case_id":"CASE-2026-10021","status":"open","protocol":"QCS-10021"}
```
O caso nasce com `status = open` e **sempre `priority = P3`** (o cálculo usa impacto e urgência fixos em `medium`). Para uma prioridade diferente, use `/support/priority/check` e registre a decisão no seu fluxo.

#### `GET /api/v1/support/cases/{case_id}` — escopo estrito por grupo

| Campo | Tipo |
|---|---|
| `case_id`, `protocol`, `customer_id`, `category`, `summary`, `description` | string |
| `status` | string (ver enum) |
| `priority` | `P1`–`P4` |
| `lab_group` | string |
| `created_at` | datetime |
| `updated_at` | datetime \| null |

`404 Support case not found` (também quando o caso é de outro grupo).

#### `GET /api/v1/customers/{customer_id}/support-cases`
Array de casos do cliente **no grupo do header**, mais recentes primeiro.

```bash
curl -s -H "X-Lab-Group: system" "$BASE/api/v1/customers/CUS-1001/support-cases"
```

---

### 4.9 Approvals (human-in-the-loop)

#### `POST /api/v1/approvals` — aceita `Idempotency-Key`

**Request**

| Campo | Tipo | Obr. | Default |
|---|---|---|---|
| `type` | string | sim | — (`refund`, `return_override`, `fraud_review`, `goodwill`…; não validado) |
| `reference_id` | string | sim | — (normalmente o `order_id`) |
| `reason` | string | sim | — |
| `requested_by` | string | não | `ai-agent` |
| `amount` | number | não | `0` |

**Response `201`** (ou `200` em replay)
```json
{"approval_id":"APR-1011","status":"pending"}
```

#### `GET /api/v1/approvals/{approval_id}` — escopo estrito por grupo

| Campo | Tipo |
|---|---|
| `approval_id`, `type`, `reference_id`, `requested_by`, `reason` | string |
| `amount` | number |
| `status` | `pending` \| `approved` \| `rejected` |
| `decision` | string \| null |
| `comment` | string \| null |
| `decided_by` | string \| null (`supervisor.ops@quantum.example` quando decidido) |
| `lab_group` | string |
| `created_at` | datetime |
| `decided_at` | datetime \| null |

#### `POST /api/v1/approvals/{approval_id}/decision` — escopo estrito por grupo

**Request**

| Campo | Tipo | Obr. | Default |
|---|---|---|---|
| `decision` | string | sim | — (`approved` ou `rejected`) |
| `comment` | string | não | `""` |

**Response `200`**: objeto completo da aprovação, já decidida.
```json
{"approval_id":"APR-1011","type":"refund","reference_id":"ORD-2026-10001","requested_by":"ai-agent","amount":7499.9,"reason":"Valor alto","status":"approved","decision":"approved","comment":"ok","decided_by":"supervisor.ops@quantum.example","lab_group":"grupo-alfa","created_at":"2026-10-18T13:38:25.956463","decided_at":"2026-10-18T13:38:25.959427"}
```
Erros: `404 Approval not found`; `409 Approval already decided` (status ≠ `pending`).

---

### 4.10 Refunds

#### `POST /api/v1/refunds` — aceita `Idempotency-Key`

**Request**

| Campo | Tipo | Obr. |
|---|---|---|
| `order_id` | string | sim |
| `amount` | number | sim |
| `reason` | string | sim |
| `approval_id` | string \| null | **sim se `amount > 500`** |

**Response `201`** (ou `200` em replay)
```json
{"refund_id":"REF-10007","status":"processing","amount":7499.9}
```

Erros: `400 {"detail":"Refunds above R$500.00 require an approved approval"}` quando
`amount > 500` e `approval_id` está ausente, não existe **no mesmo grupo** ou não
está `approved`. `409` conflito de chave.

#### `GET /api/v1/refunds/{refund_id}` — escopo estrito por grupo
```json
{"refund_id":"REF-10007","order_id":"ORD-2026-10001","amount":7499.9,"reason":"Atraso","approval_id":"APR-1011","status":"processing","lab_group":"grupo-alfa","created_at":"2026-10-18T13:38:25.964662"}
```
`404 Refund not found`.

---

### 4.11 Promotions

#### Objeto `Promotion`

| Campo | Tipo |
|---|---|
| `promotion_id` | string (`PROMO-100`) |
| `name`, `description` | string |
| `discount_pct` | number |
| `category` | string \| null (regra de categoria) |
| `brand` | string \| null (regra de marca) |
| `country` | string \| null (regra de país) |
| `min_price` | number \| null (preço mínimo do produto) |
| `active` | boolean |
| `starts_at`, `ends_at` | date |

#### `GET /api/v1/promotions`
Promoções ativas e vigentes em 2026-09-13, ordenadas por `discount_pct` desc. Query opcional `country`.

#### `GET /api/v1/promotions/eligible`

| Query | Tipo | Obr. |
|---|---|---|
| `customer_id` | string | pelo menos um dos dois |
| `sku` | string | pelo menos um dos dois |

Retorna uma linha **por promoção vigente**, indicando se se aplica:

| Campo | Tipo |
|---|---|
| `promotion_id`, `name` | string |
| `discount_pct` | number |
| `eligible` | boolean |
| `reason` | `eligible`, `category_mismatch`, `brand_mismatch`, `country_mismatch`, `below_min_price`, `sku_required_for_product_rules`, `customer_required_for_country_rules` |

```bash
curl -s "$BASE/api/v1/promotions/eligible?customer_id=CUS-1001&sku=QTM-NBK-00123"
```
```json
[{"promotion_id":"PROMO-101","name":"Quantum Fashion Friday","discount_pct":20.0,"eligible":false,"reason":"category_mismatch"},
 {"promotion_id":"PROMO-104","name":"Beauty Essentials","discount_pct":18.0,"eligible":false,"reason":"category_mismatch"},
 {"promotion_id":"PROMO-102","name":"Home & Office Days","discount_pct":15.0,"eligible":false,"reason":"category_mismatch"},
 {"promotion_id":"PROMO-103","name":"QuantumFit Summer","discount_pct":12.0,"eligible":false,"reason":"category_mismatch"},
 {"promotion_id":"PROMO-100","name":"Quantum Premium Week","discount_pct":10.0,"eligible":true,"reason":"eligible"},
 {"promotion_id":"PROMO-105","name":"QuantumTech Brand Week","discount_pct":8.0,"eligible":true,"reason":"eligible"}]
```
Erros: `422` sem nenhum parâmetro; `404 Customer not found`; `404 Product not found`.

#### `GET /api/v1/promotions/{promotion_id}`
Retorna `Promotion` (inclusive fora de vigência). `404 Promotion not found`.

---

### 4.12 Interactions

Registro de conversas feitas por agentes (memória de atendimento).

#### `POST /api/v1/interactions`

| Campo | Tipo | Obr. | Default |
|---|---|---|---|
| `customer_id` | string | sim | |
| `channel` | string | sim | (`chat`, `email`, `whatsapp`, `phone`, `web`) |
| `message` | string | sim | mensagem do cliente |
| `response` | string | sim | resposta dada |
| `source` | string | não | `ai-agent` |

**Response `201`**
```json
{"interaction_id":"INT-10013","created_at":"2026-10-18T13:38:25.981032"}
```
Não aceita `Idempotency-Key`: cada chamada cria um registro.

#### `GET /api/v1/interactions`
Query: `customer_id` (opcional), `limit` 1–500 (padrão 100). Array de:

| Campo | Tipo |
|---|---|
| `interaction_id`, `customer_id`, `channel`, `message`, `response`, `source`, `lab_group` | string |
| `created_at` | datetime |

#### `GET /api/v1/interactions/{interaction_id}`
Mesmo objeto. `404 Interaction not found` (também se for de outro grupo e o header não for `anonymous`).

---

### 4.13 Events (auditoria)

#### `GET /api/v1/events`

| Query | Tipo | Regra |
|---|---|---|
| `customer_id` | string | igualdade |
| `order_id` | string | busca `"order_id": "<valor>"` dentro de `metadata_json` |
| `type` | string | igualdade em `event_type` |
| `source` | string | busca `"source": "<valor>"` dentro de `metadata_json` |
| `limit` | integer 1–500 | padrão 100 |

Mais recentes primeiro. Com `X-Lab-Group` diferente de `anonymous`, só eventos daquele grupo.

```json
[{"event_id":"EV-9ED86511DC08","event_type":"interaction_created","lab_group":"grupo-alfa","customer_id":"CUS-1001","timestamp":"2026-10-18T13:38:25.981883","resource_type":"interaction","resource_id":"INT-10013","metadata_json":"{\"channel\": \"chat\", \"source\": \"ai-agent\"}"}]
```
`metadata_json` é uma **string** com JSON serializado: faça `JSON.parse`.

---

### 4.14 Lab (simulação de falhas)

| Endpoint | Comportamento |
|---|---|
| `GET /api/v1/lab/slow?seconds=N` | Espera N segundos (1–15, padrão 5) e responde `{"message":"Response after N seconds","seconds":N}` |
| `GET /api/v1/lab/error` | Sempre `500 {"detail":"Simulated internal server error"}` (grava evento `lab_error_triggered`) |
| `GET /api/v1/lab/rate-limit` | 3 requisições por 60 s por `X-Lab-Group`; a 4ª responde `429 {"detail":"Too many requests","retry_after_seconds":10}` com header `Retry-After: 10`. Sucesso: `{"message":"Request accepted","lab_group":"...","requests_in_window":N}` |
| `GET /api/v1/lab/not-found` | Sempre `404 {"detail":"Resource not found (simulated)"}` |
| `POST /api/v1/lab/validation` | Body `{"email": EmailStr, "amount": number >= 0}`. Válido: `{"message":"Validation passed","email":"...","amount":...}`. Inválido: `422` com a lista do Pydantic |

### 4.15 Knowledge Base

Políticas da Quantum em português, divididas em trechos (chunks) para busca semântica. A API
**não calcula embeddings**: entrega o texto e os metadados. Guia completo, com exemplos de
consumo, em [KNOWLEDGE_BASE.md](KNOWLEDGE_BASE.md).

O conteúdo vem de arquivos `api/app/kb/docs/quantum_*.md` (6 documentos, 42 chunks), lidos na
subida da aplicação. Não está no banco e não é filtrado por `X-Lab-Group`.

| Endpoint | Resposta |
|---|---|
| `GET /api/v1/kb` | `{nome, versao, idioma, documentos, chunks, categorias[], chunking, embeddings, links}` |
| `GET /api/v1/kb/documents` | `KbDocumentSummary[]`: `{doc, titulo, categoria, versao, vigencia, aplicacao, secoes, links}`. Query opcional `categoria` |
| `GET /api/v1/kb/documents/{doc}` | `KbDocumentSummary` + `conteudo[]` (`{secao, titulo, texto}`) |
| `GET /api/v1/kb/documents/{doc}/markdown` | Arquivo original, `text/markdown; charset=utf-8` |
| `GET /api/v1/kb/documents/{doc}/sections/{secao}` | `KbChunk` |
| `GET /api/v1/kb/chunks` | `KbChunk[]`. Query opcionais `doc` e `categoria` |

Objeto `KbChunk`:

| Campo | Tipo | Exemplo |
|---|---|---|
| `chunk_id` | string | `quantum_returns.md#3.1` |
| `doc` | string | `quantum_returns.md` |
| `secao` | string | `3.1` |
| `titulo` | string | `Direito de arrependimento: prazo para devolver` |
| `categoria` | string | `devolucao`, `avaria`, `garantia`, `entrega`, `faq`, `seguranca` |
| `versao` | string | `3.2` |
| `vigencia` | date | `2026-01-01` |
| `texto` | string | corpo da seção, sem quebras de linha |
| `caracteres` | integer | `392` |

Erros: `404 Document not found`; `404 Section not found`.

---

## 5. Regras de negócio

### 5.1 Elegibilidade de devolução

Avaliada nesta ordem, com "hoje" = **2026-09-13**:

1. Pedido não existe → `order_not_found` (`return_window_days = 0`)
2. Janela = tabela por país do cliente (padrão 30):

   | País | BR | MX | AR | CO | CL | PT | US |
   |---|---|---|---|---|---|---|---|
   | Dias | 30 | 30 | 10 | 15 | 30 | 14 | 30 |

3. Sem evento `delivered` no shipment (ou sem shipment) → `order_not_delivered`
4. SKU não está nos itens do pedido → `product_not_in_order`
5. `dias = 2026-09-13 − data do evento delivered`
   - `dias <= 0` → `order_not_delivered`
   - `dias > janela` → `outside_return_window`
   - senão → **elegível**, `within_return_window`, `policy_id = POL-RETURN-001`

### 5.2 Matriz de prioridade de suporte

| impacto \ urgência | high | medium | low |
|---|---|---|---|
| **high** | P1 · 2 h | P2 · 4 h | P3 · 8 h |
| **medium** | P2 · 4 h | P3 · 8 h | P4 · 24 h |
| **low** | P3 · 8 h | P4 · 24 h | P4 · 24 h |

Qualquer valor fora de `high`/`medium`/`low` cai em P4 · 24 h.

### 5.3 Reembolso e aprovação

- `amount <= 500.00` → reembolso criado direto (`processing`).
- `amount > 500.00` → exige `approval_id` de uma aprovação com `status = approved`
  **no mesmo `X-Lab-Group`**. Senão, `400`.
- Não há verificação de que o pedido existe, de que o valor cabe no total do
  pedido, de que a aprovação se refere ao mesmo pedido, nem de reuso da mesma
  aprovação em vários reembolsos.

### 5.4 Elegibilidade de promoção

Considera só promoções `active = true` e vigentes em 2026-09-13. Para cada uma,
a primeira regra que falhar define o `reason`:

1. Sem `sku`, e a promoção tem regra de produto (`category`, `brand` ou `min_price`) → `sku_required_for_product_rules`
2. `category` da promoção ≠ categoria do produto → `category_mismatch`
3. `brand` da promoção ≠ marca do produto → `brand_mismatch`
4. Sem `customer_id`, e a promoção tem `country` → `customer_required_for_country_rules`
5. `country` da promoção ≠ país do cliente → `country_mismatch`
6. `price` do produto < `min_price` → `below_min_price`
7. Senão → `eligible`

Como as 6 promoções do seed têm `country = BR`, informar só o `sku` sempre
resulta em `customer_required_for_country_rules`. Envie os dois parâmetros.

### 5.5 Disponibilidade por CEP

| 1º dígito do CEP | Armazém | Prazo (dias) |
|---|---|---|
| `0` | `BR-SP-01` | 2 |
| `2` | `BR-RJ-01` | 3 |
| `3` | `BR-MG-01` | 4 |
| `9` | `BR-RS-01` | 5 |
| outro dígito | `BR-SP-01` | 3 |
| não começa com dígito / vazio | `BR-SP-01` | 12 |

`quantity` considera só o estoque do armazém escolhido.

### 5.6 Geração de identificadores

Novos IDs usam `max(número existente) + 1`:

| Recurso | Formato | Próximo após o seed |
|---|---|---|
| Return | `RET-{n}` / protocolo `QRET-2026-{n}` | `RET-90016` |
| Support case | `CASE-2026-{n}` / protocolo `QCS-{n}` | `CASE-2026-10021` |
| Approval | `APR-{n}` | `APR-1011` |
| Refund | `REF-{n}` | `REF-10007` |
| Interaction | `INT-{n}` | `INT-10013` |
| Event | `EV-{12 hex}` (seed: `EV-SEED-0001`…) | aleatório |

Os números são globais (compartilhados entre grupos), então o próximo ID em
produção depende do que as outras equipes já criaram. Sempre leia o ID da resposta.

---

## 6. Mapa de dados

### 6.1 Diagrama entidade-relacionamento

As relações são **lógicas**: não há foreign keys no banco, a integridade é
garantida pelo seed e pelas rotas.

```mermaid
erDiagram
    CUSTOMERS ||--o{ ORDERS : "customer_id"
    CUSTOMERS ||--o{ SUPPORT_CASES : "customer_id"
    CUSTOMERS ||--o{ RETURNS : "customer_id"
    CUSTOMERS ||--o{ INTERACTIONS : "customer_id"
    CUSTOMERS ||--o{ EVENTS : "customer_id (opcional)"
    ORDERS ||--|{ ORDER_ITEMS : "order_id"
    ORDERS ||--o| SHIPMENTS : "order_id (único)"
    ORDERS ||--o{ RETURNS : "order_id"
    ORDERS ||--o{ REFUNDS : "order_id"
    ORDERS ||--o{ APPROVALS : "reference_id"
    PRODUCTS ||--o{ ORDER_ITEMS : "sku"
    PRODUCTS ||--o{ INVENTORY_ITEMS : "sku"
    PRODUCTS ||--o{ RETURNS : "sku"
    APPROVALS ||--o{ REFUNDS : "approval_id"
    POLICIES }o--o{ CUSTOMERS : "country"
    PROMOTIONS }o--o{ PRODUCTS : "category / brand / min_price"
    PROMOTIONS }o--o{ CUSTOMERS : "country"
    IDEMPOTENCY_KEYS }o--|| RETURNS : "resource_id"
    IDEMPOTENCY_KEYS }o--|| SUPPORT_CASES : "resource_id"
    IDEMPOTENCY_KEYS }o--|| APPROVALS : "resource_id"
    IDEMPOTENCY_KEYS }o--|| REFUNDS : "resource_id"
```

### 6.2 Tabelas

Legenda: **PK** chave primária · **UQ** único · **IX** indexado · **N** aceita nulo.

#### `customers` — 50 registros
| Coluna | Tipo | Restrição | Exposto como |
|---|---|---|---|
| `id` | String | PK | `id` |
| `name` | String | | `name` |
| `email` | String | UQ, IX | `email` |
| `country` | String | IX | `country` |
| `city` | String | | `city` |
| `segment` | String | IX | `segment` |
| `loyalty_tier` | String | IX | `loyalty_tier` |
| `customer_since` | Date | | `customer_since` |
| `lifetime_value` | Float | | `lifetime_value` |
| `preferred_channel` | String | | `preferred_channel` |
| `total_orders` | Integer | default 0 | só em `/context` |

#### `products` — 171 registros
| Coluna | Tipo | Restrição |
|---|---|---|
| `sku` | String | PK |
| `name` | String | |
| `category` | String | IX |
| `subcategory` | String | |
| `brand` | String | IX |
| `price` | Float | |
| `currency` | String | default `BRL` |
| `active` | Boolean | default true |
| `rating` | Float | |

#### `inventory_items` — 344 registros
| Coluna | Tipo | Restrição |
|---|---|---|
| `id` | Integer | PK autoincrement (não exposto) |
| `sku` | String | IX → `products.sku` |
| `warehouse_id` | String | IX |
| `city` | String | |
| `country` | String | IX |
| `available` | Integer | default 0 |
| `reserved` | Integer | default 0 |

#### `orders` — 91 registros
| Coluna | Tipo | Restrição |
|---|---|---|
| `id` | String | PK |
| `customer_id` | String | IX → `customers.id` |
| `status` | String | IX |
| `created_at` | DateTime | |
| `total` | Float | |
| `currency` | String | default `BRL` |

#### `order_items` — 181 registros
| Coluna | Tipo | Restrição |
|---|---|---|
| `id` | Integer | PK autoincrement (não exposto) |
| `order_id` | String | IX → `orders.id` |
| `sku` | String | → `products.sku` |
| `name` | String | nome do produto no momento da compra |
| `quantity` | Integer | default 1 |
| `unit_price` | Float | preço no momento da compra |

#### `shipments` — 77 registros
| Coluna | Tipo | Restrição |
|---|---|---|
| `shipment_id` | String | PK |
| `order_id` | String | UQ, IX → `orders.id` (1:1) |
| `carrier` | String | |
| `status` | String | IX |
| `tracking_code` | String | |
| `estimated_delivery` | Date | |
| `last_update` | DateTime | |
| `events` | JSON | lista `{timestamp, location, status, description}` |

#### `policies` — 20 registros
| Coluna | Tipo | Restrição |
|---|---|---|
| `id` | String | PK |
| `category` | String | IX |
| `title` | String | |
| `country` | String | IX |
| `content` | String | |
| `effective_from` | Date | |

#### `support_cases` — 20 registros (seed, grupo `system`)
| Coluna | Tipo | Restrição |
|---|---|---|
| `case_id` | String | PK |
| `protocol` | String | UQ |
| `customer_id` | String | IX → `customers.id` |
| `category` | String | IX |
| `summary` | String | |
| `description` | String | |
| `status` | String | IX, default `open` |
| `priority` | String | IX, default `P3` |
| `lab_group` | String | IX |
| `created_at` | DateTime | |
| `updated_at` | DateTime | N (nunca atualizado pela API) |

#### `returns` — 15 registros (seed, grupo `system`)
| Coluna | Tipo | Restrição |
|---|---|---|
| `return_id` | String | PK |
| `protocol` | String | UQ |
| `customer_id` | String | IX → `customers.id` |
| `order_id` | String | IX → `orders.id` |
| `sku` | String | → `products.sku` |
| `reason` | String | |
| `status` | String | IX, default `requested` |
| `lab_group` | String | IX |
| `created_at` | DateTime | |

#### `approvals` — 10 registros (seed, grupo `system`)
| Coluna | Tipo | Restrição |
|---|---|---|
| `approval_id` | String | PK |
| `type` | String | IX |
| `reference_id` | String | IX → normalmente `orders.id` |
| `requested_by` | String | default `ai-agent` |
| `amount` | Float | default 0 |
| `reason` | String | |
| `status` | String | IX, default `pending` |
| `decision` | String | N |
| `comment` | String | N |
| `decided_by` | String | N |
| `lab_group` | String | IX |
| `created_at` | DateTime | |
| `decided_at` | DateTime | N |

#### `refunds` — 2 registros (seed, grupo `system`)
| Coluna | Tipo | Restrição |
|---|---|---|
| `refund_id` | String | PK |
| `order_id` | String | IX → `orders.id` |
| `amount` | Float | |
| `reason` | String | |
| `approval_id` | String | N, IX → `approvals.approval_id` |
| `status` | String | IX, default `processing` |
| `lab_group` | String | IX |
| `created_at` | DateTime | |

#### `promotions` — 6 registros
| Coluna | Tipo | Restrição |
|---|---|---|
| `promotion_id` | String | PK |
| `name` | String | |
| `description` | String | |
| `discount_pct` | Float | |
| `category` | String | N, IX |
| `brand` | String | N, IX |
| `country` | String | N, IX |
| `min_price` | Float | N |
| `active` | Boolean | default true |
| `starts_at` | Date | |
| `ends_at` | Date | |

#### `interactions` — 12 registros (seed, grupo `system`)
| Coluna | Tipo | Restrição |
|---|---|---|
| `interaction_id` | String | PK |
| `customer_id` | String | IX → `customers.id` |
| `channel` | String | IX |
| `message` | Text | |
| `response` | Text | |
| `source` | String | |
| `lab_group` | String | IX |
| `created_at` | DateTime | |

#### `events` — 5 registros no seed (cresce a cada chamada)
| Coluna | Tipo | Restrição |
|---|---|---|
| `event_id` | String | PK |
| `event_type` | String | IX |
| `lab_group` | String | IX |
| `customer_id` | String | N, IX |
| `timestamp` | DateTime | |
| `resource_type` | String | |
| `resource_id` | String | IX |
| `metadata_json` | Text | JSON serializado |

#### `idempotency_keys` — interna, não exposta
| Coluna | Tipo | Restrição |
|---|---|---|
| `key` | String | PK (global, não por grupo) |
| `resource_type` | String | `return`, `support_case`, `approval`, `refund` |
| `resource_id` | String | ID do recurso criado |
| `lab_group` | String | IX |
| `created_at` | DateTime | |

### 6.3 Volumes e IDs de referência (seed)

| Entidade | Qtde | Faixa de IDs | IDs úteis para teste |
|---|---|---|---|
| Customers | 50 | `CUS-1001` … `CUS-1050` | `CUS-1001` Marina Oliveira (BR, premium, gold) |
| Products | 171 (170 ativos) | `QTM-XXX-NNNNN` | `QTM-NBK-00123` notebook R$ 7.499,90 · `QTM-ACC-00017` mouse R$ 399,90 · `QTM-BAG-01081` inativo · `QTM-NBK-00150` sem estoque |
| Inventory | 344 linhas | 10 armazéns | |
| Orders | 91 | `ORD-2026-10001` … `ORD-2026-10111` (com lacunas) | `ORD-2026-10001` em trânsito · `ORD-2026-10005` entregue (devolução elegível) · `ORD-2026-10031` sem shipment |
| Order items | 181 | — | |
| Shipments | 77 | `SHP-87421`, `SHP-900NN`… | `SHP-87421` (pedido 10001) · `SHP-90051` lost · `SHP-90045` delayed |
| Policies | 20 | `POL-{CAT}-NNN` | `POL-RETURN-001` |
| Support cases | 20 | `CASE-2026-1001`…`1009`, `CASE-2026-10010`…`10020` | `CASE-2026-1001` (grupo `system`) |
| Returns | 15 | `RET-90001` … `RET-90015` | `RET-90001` |
| Approvals | 10 (5 approved, 5 pending) | `APR-1001` … `APR-1010` | `APR-1002` approved (grupo `system`) · `APR-1001` pending |
| Refunds | 2 | `REF-10005`, `REF-10006` | |
| Promotions | 6 | `PROMO-100` … `PROMO-105` | |
| Interactions | 12 | `INT-10001` … `INT-10012` | |

**Armazéns**

| `warehouse_id` | Cidade | País |
|---|---|---|
| `BR-SP-01` | São Paulo | BR |
| `BR-RJ-01` | Rio de Janeiro | BR |
| `BR-MG-01` | Belo Horizonte | BR |
| `BR-RS-01` | Porto Alegre | BR |
| `BR-BA-01` | Salvador | BR |
| `MX-MEX-01` | Cidade do México | MX |
| `AR-BUE-01` | Buenos Aires | AR |
| `CO-BOG-01` | Bogotá | CO |
| `CL-SCL-01` | Santiago | CL |
| `PT-LIS-01` | Lisboa | PT |

**Promoções (todas BR)**

| ID | Nome | % | Regra | Vigência |
|---|---|---|---|---|
| `PROMO-100` | Quantum Premium Week | 10 | electronics, preço ≥ 500 | 01/09 – 30/09 |
| `PROMO-101` | Quantum Fashion Friday | 20 | fashion | 10/09 – 05/10 |
| `PROMO-102` | Home & Office Days | 15 | home-office, preço ≥ 200 | 05/09 – 20/09 |
| `PROMO-103` | QuantumFit Summer | 12 | sports | 01/09 – 01/10 |
| `PROMO-104` | Beauty Essentials | 18 | beauty, preço ≥ 50 | 08/09 – 28/09 |
| `PROMO-105` | QuantumTech Brand Week | 8 | marca QuantumTech, preço ≥ 100 | 12/09 – 12/10 |

**Aprovações do seed (grupo `system`)**

| ID | Tipo | Referência | Valor | Status |
|---|---|---|---|---|
| `APR-1001` | refund | ORD-2026-10001 | 7499.90 | pending |
| `APR-1002` | refund | ORD-2026-10001 | 7499.90 | approved |
| `APR-1003` | goodwill | ORD-2026-10005 | 6434.77 | approved |
| `APR-1004` | fraud_review | ORD-2026-10093 | 2206.50 | approved |
| `APR-1005` | refund | ORD-2026-10087 | 1475.79 | pending |
| `APR-1006` | return_override | ORD-2026-10100 | 2652.04 | pending |
| `APR-1007` | return_override | ORD-2026-10073 | 5929.63 | approved |
| `APR-1008` | fraud_review | ORD-2026-10099 | 5873.08 | approved |
| `APR-1009` | refund | ORD-2026-10030 | 2804.07 | pending |
| `APR-1010` | return_override | ORD-2026-10014 | 4262.03 | pending |

### 6.4 Domínios de valores (enums)

Nenhum enum é validado pela API: são os valores presentes no seed e usados pelas regras.

| Campo | Valores (contagem no seed) |
|---|---|
| `customers.country` | BR (35), MX (5), AR (3), CO (3), PT (2), CL (1), US (1) |
| `customers.segment` | standard (21), budget (16), premium (13) |
| `customers.loyalty_tier` | bronze (14), none (13), gold (12), silver (9), platinum (2) |
| `customers.preferred_channel` | chat, email, whatsapp, phone, web |
| `products.category` | electronics (45), fashion (30), home (21), home-office (17), beauty (16), pet (11), sports (11), toys (11), auto (9) |
| `products.brand` | QuantumTech, QuantumWear, QuantumHome, QuantumWork, QuantumBeauty, QuantumFit, QuantumKids, QuantumPet, QuantumAuto, QuantumSound, QuantumPlay, QuantumVision |
| `orders.status` | delivered (39), in_transit (17), confirmed (8), shipped (7), pending (6), cancelled (5), delayed (5), awaiting_pickup (3), lost (1) |
| `shipments.status` | delivered, in_transit, shipped, cancelled, delayed, awaiting_pickup, lost |
| `shipments.events[].status` | order_placed, picked_up, in_transit, delivered, … |
| `shipments.carrier` | Quantum Logistics (67), Expresso Norte (10) |
| `policies.category` | returns (7), shipping (3), cancellation, fraud, price_match, refund, warranty (2 cada) |
| `support_cases.category` | return, account, other, warranty, refund, delivery, fraud, payment |
| `support_cases.status` | open, closed, in_progress, resolved, waiting_customer |
| `support_cases.priority` | P1, P2, P3, P4 |
| `returns.status` | requested, approved, received, awaiting_item, refunded, rejected |
| `approvals.type` | refund, return_override, fraud_review, goodwill |
| `approvals.status` | pending, approved, rejected |
| `refunds.status` | processing |
| `interactions.channel` | chat, email, web, whatsapp, phone |
| `interactions.source` | ai-agent, dify-agent, n8n-workflow, human-agent |
| `events.event_type` | order_lookup, inventory_lookup, customer_lookup, product_lookup, return_created, return_eligibility_checked, support_case_created, refund_requested, refund_created, approval_requested, approval_decision, interaction_created, policy_searched, kb_lookup, priority_checked, promotion_checked, shipment_lookup, lab_error_triggered |

### 6.5 De/para endpoint → tabelas

| Endpoint | Lê | Escreve |
|---|---|---|
| `customers/{id}` · `search` | customers | events |
| `customers/{id}/context` | customers, orders, support_cases, returns | events |
| `customers/{id}/orders` | customers, orders, order_items | events |
| `customers/{id}/recommendation-context` | customers, orders, order_items, products | events |
| `products/*` · `catalog/stats` | products (+ inventory_items em stats) | events |
| `inventory/*` | products, inventory_items | events |
| `orders/{id}` | orders, order_items | events |
| `orders/{id}/shipment` · `shipments/{id}` | orders, shipments | events |
| `policies/*` | policies | events |
| `kb/*` | arquivos `api/app/kb/docs/quantum_*.md` | events |
| `returns/check-eligibility` | orders, shipments, customers, order_items | events |
| `POST returns` | idempotency_keys, orders, returns | returns, idempotency_keys, events |
| `support/priority/check` | — | events |
| `POST support/cases` | idempotency_keys, support_cases | support_cases, idempotency_keys, events |
| `POST approvals` · `decision` | idempotency_keys, approvals | approvals, idempotency_keys, events |
| `POST refunds` | idempotency_keys, approvals, refunds | refunds, idempotency_keys, events |
| `promotions/*` | promotions, customers, products | events |
| `interactions` | interactions | interactions, events |
| `events` | events | — |

---

## 7. Fluxos de ponta a ponta

### 7.1 Reembolso de alto valor com aprovação humana

```bash
G="X-Lab-Group: grupo-alfa"

# 1. contexto do pedido
curl -s -H "$G" "$BASE/api/v1/orders/ORD-2026-10001"

# 2. pedir aprovação
curl -s -X POST "$BASE/api/v1/approvals" -H "$G" -H "Content-Type: application/json" \
  -H "Idempotency-Key: $(uuidgen)" \
  -d '{"type":"refund","reference_id":"ORD-2026-10001","amount":7499.90,"reason":"Atraso crítico"}'
# -> {"approval_id":"APR-XXXX","status":"pending"}

# 3. supervisor decide (mesmo X-Lab-Group)
curl -s -X POST "$BASE/api/v1/approvals/APR-XXXX/decision" -H "$G" -H "Content-Type: application/json" \
  -d '{"decision":"approved","comment":"Cliente gold, atraso confirmado"}'

# 4. executar o reembolso
curl -s -X POST "$BASE/api/v1/refunds" -H "$G" -H "Content-Type: application/json" \
  -H "Idempotency-Key: $(uuidgen)" \
  -d '{"order_id":"ORD-2026-10001","amount":7499.90,"reason":"Atraso crítico","approval_id":"APR-XXXX"}'
# -> 201 {"refund_id":"REF-XXXX","status":"processing","amount":7499.9}
```

### 7.2 Devolução

```bash
# 1. elegível?
curl -s -X POST "$BASE/api/v1/returns/check-eligibility" -H "$G" -H "Content-Type: application/json" \
  -d '{"order_id":"ORD-2026-10005","sku":"QTM-AUD-01023"}'

# 2. se eligible=true, abrir
curl -s -X POST "$BASE/api/v1/returns" -H "$G" -H "Content-Type: application/json" \
  -H "Idempotency-Key: $(uuidgen)" \
  -d '{"customer_id":"CUS-1001","order_id":"ORD-2026-10005","sku":"QTM-AUD-01023","reason":"Defeito"}'

# 3. registrar a conversa
curl -s -X POST "$BASE/api/v1/interactions" -H "$G" -H "Content-Type: application/json" \
  -d '{"customer_id":"CUS-1001","channel":"whatsapp","message":"Quero devolver o fone","response":"Protocolo QRET-2026-XXXXX gerado","source":"n8n-workflow"}'
```

### 7.3 Atendimento "onde está meu pedido?"

`customers/search?email=` → `customers/{id}/context` → `customers/{id}/orders?status=in_transit`
→ `orders/{id}/shipment` → (se `delayed`/`lost`) `support/priority/check` + `POST support/cases`
→ `POST interactions`.

---

## 8. Pontos de atenção

Comportamentos verificados no código que afetam quem consome a API:

| # | Ponto | Impacto | Contorno |
|---|---|---|---|
| 1 | Seed de aprovações, reembolsos, casos e interações está no grupo `system` | Exemplos com `APR-1002` respondem `404` (GET) ou `400` (refund) para qualquer outro grupo | Use `X-Lab-Group: system` para ler o seed, ou crie aprovações no seu grupo |
| 2 | `Idempotency-Key` tem PK global, mas a busca é por grupo | Mesma chave usada por dois grupos: o segundo recebe **500**, mas o recurso **é criado** (testado localmente) | Gere chaves com UUID; nunca chaves "bonitas" como `teste-1` |
| 3 | Replay idempotente não compara o body | Mesma chave com payload diferente devolve o recurso antigo (200), sem erro | Uma chave por operação de negócio |
| 4 | `POST /support/cases` sempre grava `priority = P3` | A prioridade calculada pelo cliente não é persistida | Use `/support/priority/check` e guarde a prioridade no seu fluxo |
| 5 | `decision` aceita qualquer texto | `{"decision":"talvez"}` vira `status = "talvez"` e a aprovação fica travada (não é mais `pending`) | Envie só `approved` ou `rejected` |
| 6 | Reembolso não valida pedido, valor nem vínculo com a aprovação | Uma aprovação pode liberar vários reembolsos, de qualquer pedido | Valide no workflow |
| 7 | `POST /returns` não verifica elegibilidade nem posse do pedido | Devolução fora da janela é aceita | Chame `check-eligibility` antes |
| 8 | `context.returns_last_12_months` usa o relógio real; o resto usa 2026-09-13 | O número tende a cair com o tempo, conforme os registros do seed envelhecem | — |
| 9 | `context.open_support_cases` conta todos os grupos; `/support-cases` mostra só o seu | Os números podem divergir | — |
| 10 | IDs sequenciais `max+1` sem lock | Criações simultâneas podem colidir (erro 500 por PK duplicada) | Retry com backoff |
| 11 | Rate limit do lab fica em memória | Zera a cada deploy/restart | — |
| 12 | Banco SQLite no container | A persistência entre deploys depende de volume no Railway (não verificado). Sem volume, todo redeploy volta ao seed | Não dependa de registros criados em aulas anteriores |
| 13 | `ENVIRONMENT=development` em produção | Só informativo | — |
| 14 | `RETURN_WINDOW_DAYS` não é usada | Alterar a variável não muda a janela | A janela vem da tabela por país |
