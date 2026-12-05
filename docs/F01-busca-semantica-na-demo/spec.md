# Spec: Busca semântica na demo

## 1. Technical Overview

**O quê.** A busca semântica (`SIMILARITY_BACKEND=embedding`, OpenAI `text-embedding-3-small`, cosseno no pgvector) passa a ser a configuração de produção da demo, com quatro mudanças no backend. (1) Um gerador de embeddings em lote, que envia até 100 textos por chamada à API e entrega cada lote assim que ele volta. (2) A geração preguiçosa dos itens sem vetor usa esse gerador e grava cada lote no banco antes de pedir o próximo. (3) Um limiar próprio para o `fuzzy` quando ele atua como fallback de `embedding` ou `hybrid` (`FALLBACK_SIMILARITY_THRESHOLD`, padrão `0.72`). (4) Um comando de pré-geração (`python -m scripts.gerar_embeddings`). (5) O vetor de cada item vem do texto normalizado da pergunta seguida da resposta; editar a pergunta ou a resposta zera o vetor do item, e uma migration de dados zera os vetores gravados antes, que vinham só da pergunta. A feature também versiona dois conjuntos de avaliação inéditos (20 paráfrases e 10 perguntas fora da base cada), um por rodada, estende `scripts.eval_similarity` com `--dataset` e com a contagem de respostas com item errado, e registra a medição em `docs/similarity_eval_output.txt`.

**Por quê.** Hoje a primeira consulta com o `embedding` faz uma chamada à API por item (51 requisições para 50 itens pendentes e a pergunta, sonda P2) e só grava no fim, o que levou 18,2 s na avaliação local e perde tudo se a função serverless for interrompida. O fallback léxico usa o mesmo `SIMILARITY_THRESHOLD` do backend principal: com `0.55`, 4 dos 9 casos de 04/12 recebem o item errado quando a OpenAI falha (sonda P3). Com a chave vazia, o código atual ainda tenta chamar a API em toda consulta (sonda P5). E o resultado de 21/21 do `embedding` veio do mesmo gabarito usado para calibrar, sem prova de generalização. A primeira rodada do conjunto inédito, com o vetor só da pergunta, deu 13 de 20 paráfrases certas e 4 de 20 com item errado (meta não atingida); nas 7 falhas o item certo ficou em 1º ou 2º lugar, e as paráfrases que falharam usavam palavras que a pergunta do item não tem (`docs/similarity_eval_output.txt`). Daí o vetor de pergunta e resposta e a segunda rodada (PRD §6 F01).

**Escopo.** Escopo completo da F01 (o PRD não divide F01 em Core e Full).

**Included:**
- Gerador de embeddings em lote, exposto como serviço para consumidores fora desta feature (F02 e F07, PRD §6 *Provides*): entrada é uma lista de textos normalizados; saída é um vetor de 1.536 dimensões por texto, mais o nome do modelo.
- Geração preguiçosa em lote na consulta do chat (`embedding` e `hybrid`), com gravação por lote, retomada dos itens restantes na consulta seguinte e tolerância a duas consultas simultâneas que gerem o mesmo lote.
- Embedding da pergunta do visitante pelo mesmo gerador (lote de um texto), para que um cache colocado na frente do gerador valha também para as perguntas.
- `FALLBACK_SIMILARITY_THRESHOLD` (padrão `0.72`), aplicado só ao `fuzzy` de fallback; o backend `fuzzy` puro continua usando `SIMILARITY_THRESHOLD`.
- Chave da OpenAI vazia com `embedding` ou `hybrid`: o backend sobe, registra `OPENAI_API_KEY vazia: o chat vai operar no fallback fuzzy` e atende toda consulta pelo fallback, sem nenhuma chamada à API.
- Comando `python -m scripts.gerar_embeddings`, idempotente, com as mensagens e os códigos de saída do PRD.
- Texto do vetor do item: a pergunta seguida da resposta, normalizadas, numa função única usada pela busca e pelo comando de pré-geração. A pergunta do visitante continua indo sozinha ao gerador.
- Edição de um item pelo painel do admin (`PUT /api/faq/{id}`): mudar a pergunta ou a resposta zera o vetor do item, que a consulta seguinte gera de novo.
- Migration de dados `0002`, que zera os vetores gravados antes desta feature (vindos só da pergunta).
- Conjunto inédito da primeira rodada `backend/scripts/similarity_holdout_dataset.json` (30 casos, medido e gasto), conjunto inédito da segunda rodada `backend/scripts/similarity_holdout_v2_dataset.json` (30 casos, versionado no commit `c178859`, antes de qualquer medição) e conjunto dos 9 casos de 04/12 `backend/scripts/similarity_demo_0412_dataset.json`, no formato do gabarito atual.
- `scripts.eval_similarity --dataset <caminho>` (sem o parâmetro, usa o gabarito atual), com o cabeçalho do dataset e a coluna "Item errado" no resumo.
- Rodadas de medição com a OpenAI real (gabarito e conjunto inédito da segunda rodada) anexadas a `docs/similarity_eval_output.txt`, num commit posterior ao commit que versiona esse conjunto. A primeira rodada já está registrada no mesmo arquivo.
- Dublê local da API de embeddings (`backend/tests/fakes/openai_embeddings_stub.py`), ligado ao backend pela variável `OPENAI_BASE_URL` que o SDK da OpenAI já lê, para exercitar o comportamento sem custo e sem chamar a API real.
- Documentação: `FALLBACK_SIMILARITY_THRESHOLD` na tabela de variáveis do README e no `.env.example`; o comando de pré-geração na seção de deploy do README, com o aviso de que a migration `0002` zera os vetores; o texto do vetor do item e a invalidação nas convenções de arquitetura.

**Input contracts (Consumes):** nenhum. A F01 não depende de outra feature (PRD §8).

**Output contracts (Provides):**
- Gerador de embeddings em lote (`EmbeddingBatchGenerator`, seção 5.4), usado por F02 (cache por hash, que vai envolver o gerador) e F07 (embedding na gravação e na restauração).
- Conjunto de avaliação inédito da segunda rodada (`backend/scripts/similarity_holdout_v2_dataset.json`, seção 6.2), usado por F05 (script de teste no ar). O da primeira rodada fica versionado só como registro.
- Função do texto do vetor do item (`texto_do_item`, decisão D14), que F07 vai usar ao gerar o vetor na gravação e na restauração.

**Excluded (outras features ou fora do produto):**
- Cache de embedding por hash (F02). O gerador não guarda nada entre chamadas.
- Sessões, limites por IP e entradas inválidas (F03, F04). O limite atual de 10 perguntas por minuto por IP não muda.
- Script de teste no ar, token de isenção e reescrita das seções da demo no README (F05).
- Embedding na gravação de itens, restauração diária e limites de cadastro (F07). A F01 só zera o vetor quando a pergunta ou a resposta muda; gerar o vetor na própria gravação é da F07.
- Configuração das variáveis na Vercel e criação da chave da OpenAI com teto de US$ 1: feitas pelo dono do projeto, fora do produto (PRD §7, "Operação").
- Qualquer mudança no frontend.

**Rastreabilidade (blocos do PRD → seções desta spec):**

| Bloco do PRD (§6, F01) | Onde está nesta spec |
|---|---|
| Provides | Seção 1 (Output contracts), seção 5.4 (interface do gerador), seção 6.2 (formato do conjunto inédito) |
| Capabilities: configuração da demo, limiar do fallback | Seção 3 (decisões D6 e D7), seção 4 (`config.py`, `chat.py`) |
| Capabilities: texto do vetor do item | Seção 3 (D14 a D16), seção 4, seção 5.6, seção 6.1 |
| Capabilities: geração em lote | Seção 3 (D1 a D5), seção 5.4, seção 6.1 |
| Capabilities: comando de pré-geração | Seção 5.2 |
| Capabilities: conjunto inédito, script de avaliação, metas de qualidade | Seção 5.3, seção 6.2, seção 3 (D11 a D13) |
| Capabilities: metas de latência, chave de API | Seção 3 (D3), Assumptions |
| Capabilities: documentação | Seção 4 (README, `.env.example`) |
| Experience 1 a 6 | Seção 2 (fluxo), seção 5.1 |
| Error Handling | Seção 5.1 (tabela de comportamento), seção 5.2 (códigos de saída) |

## 2. Architecture Impact

Componentes afetados (todos no backend; frontend e banco sem mudança de esquema):

- `backend/app/config.py`: novo campo `fallback_similarity_threshold`.
- `backend/app/services/embedding_generator.py` (novo): gerador em lote.
- `backend/app/services/similarity_service.py`: geração pendente em lote, pergunta pelo gerador, limiar injetado no fuzzy, texto do vetor do item (`texto_do_item`).
- `backend/app/repositories/faq_repository.py`: gravação de vetores por lote; a edição zera o vetor quando a pergunta ou a resposta muda.
- `backend/app/api/_deps.py`: fábricas do cliente OpenAI e do gerador (uma instância por processo).
- `backend/app/api/chat.py`: montagem dos backends com os dois limiares e atalho para chave vazia.
- `backend/app/main.py`: aviso de inicialização com chave vazia.
- `backend/scripts/gerar_embeddings.py` (novo) e `backend/scripts/eval_similarity.py`.
- `backend/scripts/similarity_holdout_dataset.json`, `backend/scripts/similarity_holdout_v2_dataset.json` e `backend/scripts/similarity_demo_0412_dataset.json` (novos).
- `backend/alembic/versions/0002_vetor_pergunta_e_resposta.py` (novo): migration de dados que zera os vetores antigos.
- `backend/tests/fakes/openai_embeddings_stub.py` (novo): dublê HTTP da API de embeddings.
- `backend/tests/fakes/prepare_state.py` (novo): preparador dos estados de `Persistent state` do contrato.

```mermaid
graph TD
    V[Visitante] --> ASK["POST /api/chat/ask"]
    ASK --> CS[ChatService]
    CS --> FB[FallbackSimilarityService]
    FB --> ES["EmbeddingSimilarityService (ou Hybrid)"]
    FB -.->|APIError| FZ["FuzzySimilarityService (limiar 0.72)"]
    ES --> REPO[FaqRepository]
    ES --> GEN[EmbeddingBatchGenerator]
    GEN --> OAI["API de embeddings (OpenAI ou stub via OPENAI_BASE_URL)"]
    REPO --> DB["Postgres + pgvector"]
    CLI1["python -m scripts.gerar_embeddings"] --> GEN
    CLI1 --> REPO
    CLI2["python -m scripts.eval_similarity --dataset"] --> FB
    F02["F02 cache (futuro)"] -.->|envolve| GEN
    F07["F07 gravação e restauração (futuro)"] -.->|usa| GEN
```

Fluxo da consulta com `embedding` (Experience 1 a 5):

1. `find_best_match` normaliza a pergunta (`normalize_text`, já existente) e carrega os itens ativos.
2. Os itens sem vetor, ordenados por `id`, vão ao gerador em lotes de até 100 textos; o texto de cada item é a pergunta seguida da resposta, normalizadas (`texto_do_item`, D14). Cada lote que volta é gravado no banco e atribuído em memória antes do próximo lote ser pedido.
3. A pergunta normalizada vai ao gerador como um lote de um texto.
4. O item mais próximo por cosseno sai do Postgres (`find_nearest_by_embedding`, já existente). Com score de pelo menos `SIMILARITY_THRESHOLD`, a resposta é o item; abaixo disso, a mensagem atual de "não encontrei".
5. Qualquer `openai.APIError` nos passos 2 e 3 (cota, limite de gasto, chave inválida, timeout, rede) é capturado pelo `FallbackSimilarityService`, que registra `Falha na API OpenAI em find_best_match, usando fallback fuzzy` e responde pelo fuzzy com `FALLBACK_SIMILARITY_THRESHOLD`. Lotes gravados no passo 2 continuam no banco.

## 3. Technical Decisions

| Decision | Chosen Approach | Alternative Considered | Trade-off |
|----------|----------------|----------------------|-----------|
| D1. Forma do gerador | Classe `EmbeddingBatchGenerator` com `iter_batches(textos)` (iterador assíncrono que entrega um `EmbeddingBatch` por chamada à API, assim que ela volta) e `generate(textos)` (consome todos os lotes e devolve um `EmbeddingBatch` agregado, na ordem da entrada). | Um único `generate` com callback `on_batch`. | Duas portas de entrada em vez de uma, mas o chamador que precisa gravar por lote (chat, comando) usa o iterador e quem quer tudo de uma vez (F07) usa `generate`, sem callback. |
| D2. Tamanho e ordem dos lotes | Constante `BATCH_SIZE = 100`; lotes consecutivos na ordem da entrada (o último fica com o resto: 150 textos viram 100 + 50). Os itens pendentes são ordenados por `id` antes de irem ao gerador. Os itens pendentes são gerados antes da pergunta, como hoje. | Lotes balanceados (75 + 75) ou tamanho configurável por variável. | Ordem determinística, o que torna verificável "qual lote foi gravado"; sem variável nova para um valor que o PRD fixa. |
| D3. Cliente OpenAI | Uma instância `AsyncOpenAI` por processo (`get_openai_client()` com `lru_cache` em `app/api/_deps.py`), com `timeout=10.0` e `max_retries=0`. O endereço da API vem da variável `OPENAI_BASE_URL` que o próprio SDK lê (sonda P1); sem ela, é o endereço oficial. | Padrões do SDK (2 novas tentativas e timeout de 600 s). | Sem novas tentativas, uma falha transitória cai no fallback em vez de tentar de novo; em troca, a contagem de chamadas fica exata (1 por lote) e um 429 de limite de gasto não acrescenta cerca de 1,5 s de espera por consulta (a sonda P3 mostra 3 requisições por chamada com o padrão do SDK). O timeout de 10 s faz um travamento da OpenAI virar fallback antes do limite de duração da função. |
| D4. Gravação por lote | Novo `FaqRepository.save_embedding_batch(pares)`: um `UPDATE faq_item SET embedding = :vetor WHERE id = :id` em executemany (SQLAlchemy Core) e `commit()` por lote. O serviço atribui o vetor em memória com `sqlalchemy.orm.attributes.set_committed_value`, sem marcar o objeto como alterado. Substitui `save_embeddings`. | Manter a atribuição pelo ORM e o `commit()` único de `save_embeddings`. | Um item apagado entre a leitura e a gravação não derruba a consulta (o UPDATE afeta 0 linhas, sem `StaleDataError`); duas consultas simultâneas gravando o mesmo lote apenas sobrescrevem com vetores equivalentes. Custa um método novo no repositório. |
| D5. Pergunta pelo gerador | `EmbeddingSimilarityService.vector_for` chama `generate([texto_normalizado])`. | Manter `client.embeddings.create(input=str)` direto. | Mesmo caminho para itens e perguntas: o cache de F02 vai envolver um único ponto. |
| D6. Limiar do fallback | Campo `fallback_similarity_threshold: float = 0.72` em `Settings`. `FuzzySimilarityService` recebe o limiar pelo construtor (`threshold: float \| None = None`; `None` usa `similarity_threshold`, para não quebrar quem instancia sem argumento). A fábrica passa `similarity_threshold` ao fuzzy puro e `fallback_similarity_threshold` ao fuzzy de fallback. | Ler o limiar dentro do `FallbackSimilarityService` e trocar o atributo do fuzzy em tempo de execução. | Injeção pelo construtor segue a convenção de DI do projeto; o valor padrão mantém os testes atuais que instanciam `FuzzySimilarityService()`. |
| D7. Chave vazia | Com `embedding` ou `hybrid` e `openai_api_key.strip() == ""`, `get_similarity_service()` devolve `FuzzySimilarityService(threshold=fallback_similarity_threshold)` e nem constrói o cliente. O aviso `OPENAI_API_KEY vazia: o chat vai operar no fallback fuzzy` sai uma vez, no `lifespan` do FastAPI em `app/main.py`. | Deixar o SDK tentar e cair no fallback por erro 401. | Nenhuma chamada à API com chave vazia (hoje são 51 tentativas na primeira consulta, sonda P5). |
| D8. Dublê da OpenAI | Servidor HTTP só com a biblioteca padrão em `backend/tests/fakes/openai_embeddings_stub.py`, que atende `POST /v1/embeddings`, devolve vetores determinísticos de 1.536 dimensões, grava cada requisição num log JSONL e pode falhar a partir da N-ésima chamada (status configurável, código de erro configurável ou conexão derrubada). O backend chega a ele por `OPENAI_BASE_URL`, sem código de aplicação. | Biblioteca de mock HTTP (por exemplo, `respx`) ou um proxy. | Nenhuma dependência nova; o mesmo dublê serve aos testes automatizados (porta efêmera) e à verificação do contrato contra o backend real. Vetores derivados de hash não têm semântica: textos idênticos casam com score 1,0 e textos diferentes ficam perto de 0, o que basta para os comportamentos de lote e de fallback. A qualidade semântica só é medida com a OpenAI real. |
| D9. Comando de pré-geração | `scripts/gerar_embeddings.py` verifica a chave antes de abrir o banco; considera só itens ativos; sucesso em stdout, erros em stderr; não depende de `SIMILARITY_BACKEND`. | Exigir `SIMILARITY_BACKEND=embedding`. | O dono do projeto pode pré-gerar antes de trocar o backend da demo. |
| D10. Casos de 04/12 versionados | `backend/scripts/similarity_demo_0412_dataset.json`, no formato do gabarito: 5 `parafrase`, 1 `typo`, 1 `caso_facil` ("Quais formas de pagamento vocês aceitam?") e 2 `sem_match`. | Lista embutida num teste. | Arquivo legível por `eval_similarity --dataset` e reaproveitável depois. |
| D11. `--dataset` | `argparse`; o caminho vale como foi dado (relativo ao diretório atual ou absoluto); se não existir e começar com `backend/`, o prefixo é removido e o resto é resolvido a partir da raiz do backend. Arquivo inexistente: código 2 e `Arquivo de dataset não encontrado: <caminho dado>` em stderr, antes de abrir o banco. | Aceitar só caminho relativo a `backend/`. | O comando do PRD (`--dataset backend/scripts/similarity_holdout_v2_dataset.json`) funciona rodando de `backend/`, como os demais scripts, e dentro do container (`/app`). |
| D12. Saída do `eval_similarity` | Primeira linha `Dataset: <nome do arquivo> (<n> casos)`. A tabela por caso não muda. O resumo por categoria ganha a coluna "Item errado" (respondido com um item diferente do esperado; em `sem_match`, qualquer resposta conta). A linha `TOTAL` também mostra o total de itens errados. Código de saída 0 sempre que a rodada termina. | Uma seção separada de itens errados. | Mantém a leitura das rodadas antigas e mostra numa linha as três metas do conjunto inédito. |
| D13. Originalidade do conjunto inédito | Comparação depois de `normalize_text` (minúsculas, sem acentos, sem pontuação) contra os 21 casos do gabarito, os 9 de 04/12 e, na segunda rodada, os 30 da primeira, e entre os próprios 30 casos. Categoria de uma paráfrase é a categoria, no seed, da pergunta esperada. | Igualdade literal. | Uma variação só de pontuação ou acento não conta como pergunta nova. |
| D14. Texto do vetor do item | Função pública `texto_do_item(pergunta: str, resposta: str) -> str` em `app/services/similarity_service.py`, ao lado de `normalize_text`, que devolve `normalize_text(f"{pergunta} {resposta}")`. `ensure_embeddings`, `scripts/gerar_embeddings.py` e `tests/fakes/prepare_state.py` a usam; F07 vai usá-la na gravação e na restauração. `vector_for` não muda: a pergunta do visitante vai sozinha ao gerador. | Um modelo com rótulos ("Pergunta: … Resposta: …") ou outro separador. | É a forma medida no experimento de calibração (30 de 30 no gabarito e nos casos de 04/12; menor acerto 0,5701, maior score fora da base 0,3656). `normalize_text` remove a pontuação, então um separador não sobreviveria. Um ponto só evita que busca, pré-geração e estados de teste divirjam. |
| D15. Invalidação na edição | `FaqRepository.update` zera `embedding` quando a `pergunta` ou a `resposta` recebida difere, letra a letra, da gravada (hoje a condição só olha a pergunta). Mudar só `categoria_id` ou `ativo` mantém o vetor. | Comparar os textos normalizados (`texto_do_item`), para não invalidar por mudança só de pontuação ou de maiúsculas. | A comparação literal fica no repositório, onde a regra da pergunta já está, sem o repositório conhecer o serviço (`docs/ARQUITETURA.md`); uma regeneração desnecessária custa um texto num lote. |
| D16. Vetores antigos | Migration Alembic `0002` (`backend/alembic/versions/0002_vetor_pergunta_e_resposta.py`, `down_revision = "0001"`) só com `UPDATE faq_item SET embedding = NULL`, no `upgrade` e no `downgrade`; `interacao.embedding` não é tocada. A geração preguiçosa ou o comando de pré-geração refazem os vetores. Localmente, o `entrypoint.sh` aplica a migration na subida; no banco da demo, o dono a aplica com `alembic upgrade head`, como já faz no deploy (README). | Coluna com o hash do texto que gerou o vetor, comparada a cada consulta; ou um `UPDATE` manual documentado. | Sem mudança de esquema e sem custo por consulta; uma regeneração única de 50 itens (1 chamada). O `downgrade` também zera porque o código anterior gera vetores só da pergunta e não deve herdar os de pergunta e resposta. |

**Changes from the previous version**

Versão anterior lida: `spec.md`, `plan.md` e `contract.md` do commit `be2b729`. Entradas que mudaram: a revisão do PRD no commit `edd13cd` (vetor do item com pergunta e resposta, invalidação pela resposta, segunda rodada do conjunto inédito) e o arquivo da segunda rodada, versionado no commit `c178859`.

| Escolha | Antes | Agora | Entrada que mudou |
|---|---|---|---|
| Texto do vetor do item (D14, nova) | pergunta normalizada | pergunta seguida da resposta, normalizadas, por `texto_do_item` | PRD §6 F01, "Texto do vetor do item" |
| Invalidação na edição (D15, nova) | só a mudança da pergunta zerava o vetor (código anterior à F01) | a mudança da pergunta ou da resposta zera | PRD §6 F01: "Mudar a pergunta ou a resposta de um item invalida o vetor dele" |
| Vetores já gravados (D16, nova) | sem migration | migration `0002` zera os vetores | a regra do PRD, porque os vetores já gravados vieram só da pergunta (sonda `q4`) |
| Originalidade (D13) | contra o gabarito e os 9 de 04/12 | também contra os 30 da primeira rodada | PRD §6 F01 e §9 (segunda rodada) |
| Conjunto de CLI-EVAL-02, REPO-HOLDOUT-01 a 03 e *Provides* | `similarity_holdout_dataset.json` | `similarity_holdout_v2_dataset.json`; o da primeira rodada vira entrada de comparação em REPO-HOLDOUT-02 | PRD §6 F01 e §9 |
| Cenário de API-BATCH-01, 03 e 04 | pergunta "Qual o prazo de entrega?" | pergunta "Qual o prazo de entrega? O prazo padrão é de 5 a 10 dias úteis, dependendo da sua região.", e as entradas esperadas no dublê passam a ser o texto do item | com o vetor de pergunta e resposta, o dublê (vetores iguais só para textos iguais) não casa mais a pergunta curta com o item: sonda `q2`, score 0,0497 |
| Entradas em CLI-PREGEN-01 e 05; estado `seed-50-com-vetor` | perguntas normalizadas | pergunta seguida da resposta, normalizadas | PRD §6 F01 |
| Itens e estados novos | — | API-INVALIDATE-01 a 03 e CLI-MIGRATE-01; estados `base-0001-com-vetor` e `sessao-admin`; `COOKIE_SECURE=false` nos itens de admin | critério novo do PRD §9 sobre o vetor do item e a invalidação |
| Plano | 4 etapas, e a do dono só com as rodadas | 5 etapas: Stage 4 nova (vetor de pergunta e resposta); a do dono (Stage 5) ganha o passo da demo publicada | PRD revisado; o passo da demo corrige uma lacuna da versão anterior, em que E2E-DEMO-01 era do dono sem passo na etapa do dono |
| Assumptions 13 e 16 | rodada de `similarity_holdout_dataset.json`; riscos de margem do vetor só da pergunta | segunda rodada; riscos de margem do vetor de pergunta e resposta | PRD §6 F01 e o experimento de calibração |

**Baseline probes**

Esta tabela é da versão anterior: rodou sobre o código anterior à implementação da F01. Na regeneração, as linhas da precondição de API-BATCH-01, de CLI-EVAL-01, de CLI-EVAL-02 e de E2E-DEMO-01 foram substituídas pelas da tabela *Baseline probes da regeneração*, mais abaixo; as demais continuam valendo para itens sem mudança.

As sondas rodam a partir da raiz do repositório com as dependências de `backend/requirements.txt` instaladas no Python ativo, e sempre com o diretório de trabalho em `backend/`, onde não há `.env` (o `.env` da raiz nunca é carregado). Nenhuma sonda abre conexão de rede: o envio HTTP do SDK da OpenAI é substituído em memória, e `OPENAI_BASE_URL` aponta para um host `.invalid`. Só a sonda do pgvector usa banco: um Postgres descartável (imagem `pgvector/pgvector:pg16`, a mesma do `docker-compose.yml`) em `127.0.0.1:55432`, criado para a sonda e apagado depois. As outras não usam banco. Em consoles Windows, defina `PYTHONIOENCODING=utf-8` para ver os acentos.

| Item | Claim | Command | Observed (copied) | Verdict |
|------|-------|---------|-------------------|---------|
| Todos os itens que usam o stub (SVC-BATCH-*, API-*, CLI-PREGEN-*, CLI-EVAL-03, CLI-EVAL-04) | Precondição: o SDK da OpenAI instalado (1.58.1) lê `OPENAI_BASE_URL` do ambiente, então o backend chega ao stub sem código de aplicação | `cd backend && python ../probe_f01_baseline.py p1` | `base_url: http://openai-stub.invalid/v1/` | holds |
| API-BATCH-01 | A primeira consulta com 50 itens sem vetor faz exatamente 1 requisição com os itens e 1 com a pergunta | `cd backend && python ../probe_f01_baseline.py p2` | `requisições de embedding: 51 \| textos por requisição: [1]` | changed-by-feature (`EmbeddingBatchGenerator` + geração pendente em lote em `EmbeddingSimilarityService.ensure_embeddings`) |
| API-BATCH-01 | Precondição: a pergunta enviada é o texto normalizado `qual o prazo de entrega`, e com vetores determinísticos o item de texto idêntico é o escolhido | `cd backend && python ../probe_f01_baseline.py p2` | `última entrada enviada: "qual o prazo de entrega"` / `item obtido: Qual o prazo de entrega? \| score: 1.0` / `normalize_text('Qual o prazo de entrega?') = 'qual o prazo de entrega'` | holds (cosseno calculado em Python no lugar do pgvector; a parte do banco está na linha do pgvector abaixo) |
| API-FALLBACK-02, CLI-EVAL-03 | Com a OpenAI recusando com 429 (`api_key_spend_limit_exceeded`), nenhum dos 9 casos de 04/12 recebe item errado | `cd backend && python ../probe_f01_baseline.py p3` | `ERRADO req=3 score=0.6588 'Quero encerrar meu cadastro, como faço?' -> 'Perdi o acesso ao meu e-mail cadastrado, como faço?'` / `ERRADO req=3 score=0.6875 'Quanto tempo demora pra chegar meu produto?' -> 'O pagamento por Pix demora quanto tempo para confirmar?'` / `respostas com item errado (limiar atual do fallback = SIMILARITY_THRESHOLD 0.55): 4` | changed-by-feature (`FALLBACK_SIMILARITY_THRESHOLD`, fuzzy de fallback montado com 0,72 em `get_similarity_service`) |
| API-FALLBACK-01, API-BATCH-02, CLI-EVAL-03 | O fallback registra `Falha na API OpenAI em find_best_match, usando fallback fuzzy` | `cd backend && python ../probe_f01_baseline.py p3` | `log contém a mensagem do fallback: True` | holds |
| API-THRESHOLD-02, CLI-EVAL-03, API-BATCH-02 | Precondição: com `SIMILARITY_BACKEND=hybrid`, a falha da API cai no `FallbackSimilarityService`, e sem nenhuma configuração de logging (caso do script e do uvicorn, que não configura o logger raiz) o aviso do fallback sai em stderr | `cd backend && python ../probe_f01_baseline.py p7` | `tipo do serviço: FallbackSimilarityService \| backend: hybrid` / `stderr (sem logging configurado) contém a mensagem do fallback: True` | holds |
| API-THRESHOLD-02 | Com `hybrid` e a API falhando, "Quanto tempo demora pra chegar meu produto?" recebe "não encontrei" (limiar 0,72) | `cd backend && python ../probe_f01_baseline.py p7` | `item obtido: O pagamento por Pix demora quanto tempo para confirmar? \| score: 0.6875` | changed-by-feature (fuzzy de fallback montado com `FALLBACK_SIMILARITY_THRESHOLD` também para `hybrid` em `get_similarity_service`) |
| CLI-EVAL-03, API-FALLBACK-01, API-FALLBACK-02 | O rapidfuzz 3.11.0 com limiar 0,72 sobre os 50 itens do seed não dá item errado em nenhum dos 9 casos, e "Como recupero minha cenha?" casa com "Como recupero minha senha?" | `cd backend && python ../probe_f01_baseline.py p4` | `ok     top=0.7600 ('Como recupero minha senha?') 'Como recupero minha cenha?' -> 'Como recupero minha senha?'` / `ok     top=0.6875 ('O pagamento por Pix demora quanto tempo para confirmar?') 'Quanto tempo demora pra chegar meu produto?' -> None` / `ok     top=0.8947 ('Quais formas de pagamento são aceitas?') 'Quais formas de pagamento vocês aceitam?' -> 'Quais formas de pagamento são aceitas?'` / `respostas com item errado com limiar 0.72: 0` | holds (margens abaixo de 20%: acerto do "cenha" 0,76 contra 0,72, 5,6% acima; maior score de item errado 0,6875 contra 0,72, 4,5% abaixo; ver Assumptions) |
| API-THRESHOLD-01, API-THRESHOLD-02, API-THRESHOLD-03 | Precondição: o melhor score fuzzy de "Quanto tempo demora pra chegar meu produto?" é 0,6875, no item "O pagamento por Pix demora quanto tempo para confirmar?" (entre 0,65 e 0,72) | `cd backend && python ../probe_f01_baseline.py p4` | `ok     top=0.6875 ('O pagamento por Pix demora quanto tempo para confirmar?') 'Quanto tempo demora pra chegar meu produto?' -> None` | holds (0,6875 fica 5,8% acima de 0,65 e 4,5% abaixo de 0,72; valor determinístico com rapidfuzz fixado em 3.11.0 e o seed atual) |
| API-FALLBACK-04 | Com `OPENAI_API_KEY` vazia e `SIMILARITY_BACKEND=embedding`, nenhuma requisição é enviada à API de embeddings | `cd backend && python ../probe_f01_baseline.py p5` | `tipo do serviço: FallbackSimilarityService` / `requisições HTTP tentadas com OPENAI_API_KEY vazia: 51 \| hosts: ['openai-stub.invalid']` | changed-by-feature (atalho de chave vazia em `get_similarity_service`) |
| API-FALLBACK-03 | Precondição: o backend sobe e responde `/health` com `SIMILARITY_BACKEND=embedding` e chave vazia | `cd backend && python ../probe_f01_baseline.py p6` | `health: 200 {'status': 'ok'}` | holds |
| API-FALLBACK-03 | O log de inicialização contém `OPENAI_API_KEY vazia` | `cd backend && python ../probe_f01_baseline.py p6` | `startup log contém 'OPENAI_API_KEY vazia': False` | changed-by-feature (aviso no `lifespan` de `app/main.py`) |
| CLI-EVAL-01 | Com `embedding`, limiar 0,55 e a OpenAI real, o gabarito dá 21/21 | `cd backend && SIMILARITY_BACKEND=embedding SIMILARITY_THRESHOLD=0.55 python -m scripts.eval_similarity` | não executado | unprobed (exige a API real da OpenAI e um Postgres com o seed; chamar a OpenAI em sonda é proibido pelo dono do repositório). Evidência registrada: rodada de calibração em `docs/similarity_eval_output.txt` com `TOTAL 100.0% 21/21`; caso mais justo 0,5909 contra 0,55 |
| CLI-EVAL-02 | Com a OpenAI real, o conjunto inédito atinge as metas | `cd backend && SIMILARITY_BACKEND=embedding SIMILARITY_THRESHOLD=0.55 python -m scripts.eval_similarity --dataset backend/scripts/similarity_holdout_dataset.json` | não executado | unprobed (o arquivo é entregue por esta feature, e a medição exige a API real da OpenAI) |
| E2E-DEMO-01 | Na demo publicada, a primeira consulta depois de zerar os vetores responde em até 5 s | não há comando local: a medição é feita no navegador contra a demo publicada | não executado | unprobed (exige a demo publicada e a API real da OpenAI, ambas proibidas em sonda). Linha de base registrada: 18,2 s localmente com 50 chamadas sequenciais (`docs/similarity_eval_output.txt`); o gerador em lote reduz para 1 chamada |
| API-BATCH-01 a 04, API-FALLBACK-01, CLI-PREGEN-01 a 05, CLI-EVAL-03 | Precondição: o Postgres com pgvector grava os vetores de 1.536 dimensões e devolve distância de cosseno 0 para vetores idênticos | `docker run -d --rm --name faq-probe-pg -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=faq_chatbot -p 127.0.0.1:55432:5432 pgvector/pgvector:pg16 && cd backend && DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:55432/faq_chatbot python ../probe_f01_pgvector.py; docker stop faq-probe-pg` | `alembic upgrade head: exit=0` / `Seed concluído: 50 perguntas em 6 categorias.` / `extensão vector: 0.8.7` / `itens ativos: 50; com vetor antes: 0` / `com vetor depois: 50; dimensões: [1536]` / `mais próximo de 'Qual o prazo de entrega?': id=31 (alvo id=31) 'Qual o prazo de entrega?' distância=0.000000` | holds (migrations, seed, `FaqRepository.save_embeddings` e `find_nearest_by_embedding` atuais, num Postgres descartável apagado depois da sonda) |

`probe_f01_baseline.py` (colocado na raiz do repositório e executado de `backend/`):

```python
"""Sondas de linha de base da F01 (somente leitura, sem rede, sem banco, sem OpenAI real).

Uso, a partir da raiz do repositório:  cd backend && python ../probe_f01_baseline.py <modo>
Modos: p1 p2 p3 p4 p5 p6 p7. Nenhum modo abre conexão de rede: o envio HTTP do SDK da OpenAI
é substituído em memória, e OPENAI_BASE_URL aponta para um host .invalid por garantia.
"""

import asyncio
import hashlib
import io
import json
import logging
import os
import random
import sys
from types import SimpleNamespace

MODE = sys.argv[1] if len(sys.argv) > 1 else "p2"

os.environ["DATABASE_URL"] = "postgresql+asyncpg://probe:probe@127.0.0.1:1/probe"
os.environ["OPENAI_BASE_URL"] = "http://openai-stub.invalid/v1"
os.environ.setdefault("OPENAI_API_KEY", "sk-probe-not-a-real-key")
if MODE in ("p2", "p3", "p5", "p6"):
    os.environ["SIMILARITY_BACKEND"] = "embedding"
    os.environ["SIMILARITY_THRESHOLD"] = "0.55"
if MODE == "p7":
    os.environ["SIMILARITY_BACKEND"] = "hybrid"
    os.environ["SIMILARITY_THRESHOLD"] = "0.55"
if MODE == "p4":
    os.environ["SIMILARITY_BACKEND"] = "fuzzy"
    os.environ["SIMILARITY_THRESHOLD"] = "0.72"
if MODE in ("p5", "p6"):
    os.environ["OPENAI_API_KEY"] = ""
sys.path.insert(0, os.getcwd())

import httpx  # noqa: E402

CALLS: list[dict] = []
FAIL_429 = MODE in ("p3", "p7")


def _vector(texto: str) -> list[float]:
    rng = random.Random(hashlib.sha256(texto.encode("utf-8")).digest())
    v = [rng.gauss(0.0, 1.0) for _ in range(1536)]
    n = sum(x * x for x in v) ** 0.5
    return [x / n for x in v]


async def _fake_send(self, request, **kwargs):  # substitui httpx.AsyncClient.send: nada sai da máquina
    body = json.loads(request.content or b"{}")
    entrada = body.get("input")
    CALLS.append({"host": request.url.host, "path": request.url.path, "input": entrada})
    if FAIL_429:
        erro = {"error": {"message": "spend limit", "type": "insufficient_quota", "code": "api_key_spend_limit_exceeded"}}
        return httpx.Response(429, json=erro, request=request)
    textos = entrada if isinstance(entrada, list) else [entrada]
    data = [{"object": "embedding", "index": i, "embedding": _vector(t)} for i, t in enumerate(textos)]
    usage = {"prompt_tokens": len(textos), "total_tokens": len(textos)}
    payload = {"object": "list", "data": data, "model": body.get("model"), "usage": usage}
    return httpx.Response(200, json=payload, request=request)


httpx.AsyncClient.send = _fake_send  # type: ignore[method-assign]

from scripts.seed_faq import SEED  # noqa: E402

CASOS_0412 = [
    ("Quero encerrar meu cadastro, como faço?", "Como cancelo minha conta?"),
    ("Esqueci minha senha, e agora?", "Como recupero minha senha?"),
    ("Vocês aceitam boleto?", "Quais formas de pagamento são aceitas?"),
    ("Quanto tempo demora pra chegar meu produto?", "Qual o prazo de entrega?"),
    ("Quero falar com uma pessoa de verdade, não um robô", "Como falo com um atendente humano?"),
    ("Como recupero minha cenha?", "Como recupero minha senha?"),
    ("Qual a previsão do tempo amanhã em Marte?", None),
    ("Quais formas de pagamento vocês aceitam?", "Quais formas de pagamento são aceitas?"),
    ("Vocês vendem carros usados?", None),
]


def _itens():
    itens, n = [], 0
    for _slug, nome, perguntas in SEED:
        cat = SimpleNamespace(nome=nome)
        for pergunta, resposta in perguntas:
            n += 1
            itens.append(
                SimpleNamespace(id=n, categoria_id=1, categoria=cat, pergunta=pergunta, resposta=resposta, embedding=None)
            )
    return itens


class FakeRepo:
    def __init__(self, itens):
        self.itens = itens

    async def list_all(self, only_active=True):
        return list(self.itens)

    async def save_embeddings(self, itens):
        return None

    async def find_nearest_by_embedding(self, query_vector, candidate_ids):
        best = None
        for it in self.itens:
            if it.id in candidate_ids and it.embedding is not None:
                dot = sum(a * b for a, b in zip(query_vector, it.embedding))
                na = sum(a * a for a in query_vector) ** 0.5
                nb = sum(b * b for b in it.embedding) ** 0.5
                dist = 1.0 - dot / (na * nb)
                if best is None or dist < best[1]:
                    best = (it, dist)
        return best


def _pergunta_do_item(itens, match):
    if match is None:
        return None
    return next(i.pergunta for i in itens if i.id == match.faq_item_id)


async def main() -> None:
    if MODE == "p1":
        from openai import AsyncOpenAI

        print("base_url:", AsyncOpenAI(api_key="x").base_url)
        return

    if MODE == "p6":
        logbuf = io.StringIO()
        logging.basicConfig(stream=logbuf, level=logging.WARNING, force=True)
        from fastapi.testclient import TestClient

        from app.main import app

        with TestClient(app) as client:
            r = client.get("/health")
        print("health:", r.status_code, r.json())
        print("startup log contém 'OPENAI_API_KEY vazia':", "OPENAI_API_KEY vazia" in logbuf.getvalue())
        return

    from app.api.chat import get_similarity_service
    from app.services.similarity_service import FuzzySimilarityService, normalize_text

    itens = _itens()
    repo = FakeRepo(itens)

    if MODE == "p2":
        service = get_similarity_service()
        match = await service.find_best_match("Qual o prazo de entrega?", repo)
        tamanhos = [len(c["input"]) if isinstance(c["input"], list) else 1 for c in CALLS]
        print("requisições de embedding:", len(CALLS), "| textos por requisição:", sorted(set(tamanhos)))
        print("hosts:", sorted({c["host"] for c in CALLS}))
        print("itens com vetor depois da consulta:", sum(1 for i in itens if i.embedding is not None))
        print("última entrada enviada:", json.dumps(CALLS[-1]["input"], ensure_ascii=False))
        print("item obtido:", _pergunta_do_item(itens, match), "| score:", round(match.score, 4) if match else None)
        print("normalize_text('Qual o prazo de entrega?') =", repr(normalize_text("Qual o prazo de entrega?")))
        return

    if MODE == "p3":
        logbuf = io.StringIO()
        logging.basicConfig(stream=logbuf, level=logging.WARNING, force=True)
        service = get_similarity_service()
        errados = 0
        for pergunta, esperado in CASOS_0412:
            antes = len(CALLS)
            match = await service.find_best_match(pergunta, repo)
            obtido = _pergunta_do_item(itens, match)
            errado = obtido is not None and obtido != esperado
            errados += errado
            score = round(match.score, 4) if match else None
            print(f"{'ERRADO' if errado else 'ok':<6} req={len(CALLS) - antes} score={score} {pergunta!r} -> {obtido!r}")
        print("respostas com item errado (limiar atual do fallback = SIMILARITY_THRESHOLD 0.55):", errados)
        msg = "Falha na API OpenAI em find_best_match, usando fallback fuzzy"
        print("log contém a mensagem do fallback:", msg in logbuf.getvalue())
        return

    if MODE == "p4":
        service = FuzzySimilarityService()
        print("limiar aplicado:", service._threshold)
        errados = 0
        from rapidfuzz import fuzz

        for pergunta, esperado in CASOS_0412:
            match = await service.find_best_match(pergunta, repo)
            obtido = _pergunta_do_item(itens, match)
            errado = obtido is not None and obtido != esperado
            errados += errado
            melhor = max(
                itens, key=lambda i: fuzz.token_sort_ratio(normalize_text(pergunta), normalize_text(i.pergunta))
            )
            top = fuzz.token_sort_ratio(normalize_text(pergunta), normalize_text(melhor.pergunta)) / 100.0
            print(f"{'ERRADO' if errado else 'ok':<6} top={top:.4f} ({melhor.pergunta!r}) {pergunta!r} -> {obtido!r}")
        print("respostas com item errado com limiar 0.72:", errados)
        return

    if MODE == "p7":
        import contextlib

        errbuf = io.StringIO()
        service = get_similarity_service()
        with contextlib.redirect_stderr(errbuf):
            match = await service.find_best_match("Quanto tempo demora pra chegar meu produto?", repo)
        print("tipo do serviço:", type(service).__name__, "| backend:", os.environ["SIMILARITY_BACKEND"])
        print("item obtido:", _pergunta_do_item(itens, match), "| score:", round(match.score, 4) if match else None)
        msg = "Falha na API OpenAI em find_best_match, usando fallback fuzzy"
        print("stderr (sem logging configurado) contém a mensagem do fallback:", msg in errbuf.getvalue())
        return

    if MODE == "p5":
        service = get_similarity_service()
        match = await service.find_best_match("Como recupero minha cenha?", repo)
        print("tipo do serviço:", type(service).__name__)
        print("requisições HTTP tentadas com OPENAI_API_KEY vazia:", len(CALLS), "| hosts:", sorted({c["host"] for c in CALLS}))
        print("item obtido:", _pergunta_do_item(itens, match), "| score:", round(match.score, 4) if match else None)
        return


asyncio.run(main())
```

`probe_f01_pgvector.py` (colocado na raiz do repositório e executado de `backend/`):

```python
"""Sonda F01: o Postgres com pgvector, nas migrations e no repositório atuais, grava vetores de
1.536 dimensões e devolve distância de cosseno 0 para vetores idênticos?

Uso, a partir da raiz do repositório, com um Postgres descartável (imagem pgvector/pgvector:pg16)
em 127.0.0.1:55432 e a base `faq_chatbot` vazia:
    cd backend && DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:55432/faq_chatbot \
        python ../probe_f01_pgvector.py
Aplica `alembic upgrade head`, roda o seed versionado e usa o `FaqRepository` real. Sem OpenAI:
os vetores são determinísticos (derivados do SHA-256 do texto normalizado).
"""

import asyncio
import hashlib
import os
import random
import subprocess
import sys

sys.path.insert(0, os.getcwd())
assert "127.0.0.1:55432" in os.environ.get("DATABASE_URL", ""), "aponte DATABASE_URL para o Postgres descartável"

from sqlalchemy import func, select, text  # noqa: E402

from app.db import async_session_maker  # noqa: E402
from app.models import FaqItem  # noqa: E402
from app.repositories.faq_repository import FaqRepository  # noqa: E402
from app.services.similarity_service import normalize_text  # noqa: E402
from scripts.seed_faq import seed  # noqa: E402


def vetor(texto: str) -> list[float]:
    rng = random.Random(hashlib.sha256(normalize_text(texto).encode()).digest())
    return [rng.uniform(-1.0, 1.0) for _ in range(1536)]


async def main() -> None:
    r = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], capture_output=True, text=True)
    print(f"alembic upgrade head: exit={r.returncode}")
    await seed()
    async with async_session_maker() as session:
        ext = (await session.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))).scalar()
        print(f"extensão vector: {ext}")
        repo = FaqRepository(session)
        itens = await repo.list_all()
        print(f"itens ativos: {len(itens)}; com vetor antes: {sum(1 for i in itens if i.embedding is not None)}")
        for item in itens:
            item.embedding = vetor(item.pergunta)
        await repo.save_embeddings(itens)
    async with async_session_maker() as session:
        gravados = (await session.execute(select(func.count()).where(FaqItem.embedding.is_not(None)))).scalar()
        dims = (await session.execute(text("SELECT DISTINCT vector_dims(embedding) FROM faq_item"))).scalars().all()
        print(f"com vetor depois: {gravados}; dimensões: {dims}")
        repo = FaqRepository(session)
        itens = await repo.list_all()
        alvo = next(i for i in itens if i.pergunta == "Qual o prazo de entrega?")
        achado = await repo.find_nearest_by_embedding(vetor("Qual o prazo de entrega?"), [i.id for i in itens])
        assert achado is not None
        item, distancia = achado
        print(f"mais próximo de 'Qual o prazo de entrega?': id={item.id} (alvo id={alvo.id}) '{item.pergunta}' distância={distancia:.6f}")


asyncio.run(main())
```

Saída completa das duas sondas com mais linhas (P3 e P4), copiada:

```
$ cd backend && python ../probe_f01_baseline.py p3
ERRADO req=3 score=0.6588 'Quero encerrar meu cadastro, como faço?' -> 'Perdi o acesso ao meu e-mail cadastrado, como faço?'
ERRADO req=3 score=0.6071 'Esqueci minha senha, e agora?' -> 'Como altero minha senha atual?'
ERRADO req=3 score=0.5882 'Vocês aceitam boleto?' -> 'Vocês entregam em todo o Brasil?'
ERRADO req=3 score=0.6875 'Quanto tempo demora pra chegar meu produto?' -> 'O pagamento por Pix demora quanto tempo para confirmar?'
ok     req=3 score=None 'Quero falar com uma pessoa de verdade, não um robô' -> None
ok     req=3 score=0.76 'Como recupero minha cenha?' -> 'Como recupero minha senha?'
ok     req=3 score=None 'Qual a previsão do tempo amanhã em Marte?' -> None
ok     req=3 score=0.8947 'Quais formas de pagamento vocês aceitam?' -> 'Quais formas de pagamento são aceitas?'
ok     req=3 score=None 'Vocês vendem carros usados?' -> None
respostas com item errado (limiar atual do fallback = SIMILARITY_THRESHOLD 0.55): 4
log contém a mensagem do fallback: True

$ cd backend && python ../probe_f01_baseline.py p4
limiar aplicado: 0.72
ok     top=0.6588 ('Perdi o acesso ao meu e-mail cadastrado, como faço?') 'Quero encerrar meu cadastro, como faço?' -> None
ok     top=0.6071 ('Como altero minha senha atual?') 'Esqueci minha senha, e agora?' -> None
ok     top=0.5882 ('Vocês entregam em todo o Brasil?') 'Vocês aceitam boleto?' -> None
ok     top=0.6875 ('O pagamento por Pix demora quanto tempo para confirmar?') 'Quanto tempo demora pra chegar meu produto?' -> None
ok     top=0.5319 ('Posso ter mais de uma conta com o mesmo e-mail?') 'Quero falar com uma pessoa de verdade, não um robô' -> None
ok     top=0.7600 ('Como recupero minha senha?') 'Como recupero minha cenha?' -> 'Como recupero minha senha?'
ok     top=0.5319 ('O pagamento por Pix demora quanto tempo para confirmar?') 'Qual a previsão do tempo amanhã em Marte?' -> None
ok     top=0.8947 ('Quais formas de pagamento são aceitas?') 'Quais formas de pagamento vocês aceitam?' -> 'Quais formas de pagamento são aceitas?'
ok     top=0.5333 ('Vocês armazenam os dados do meu cartão de crédito?') 'Vocês vendem carros usados?' -> None
respostas com item errado com limiar 0.72: 0
```

Valores calculados que o contrato usa, derivados das sondas: `normalize_text("Qual o prazo de entrega?")` = `qual o prazo de entrega` (P2); score fuzzy de "Como recupero minha cenha?" no item "Como recupero minha senha?" = `0.76` (P4, impresso pelo `eval_similarity` como `0.76`); score fuzzy de "Quanto tempo demora pra chegar meu produto?" no item do Pix = `0.6875` (P4); com o fallback a 0,72, os 9 casos de 04/12 dão `caso_facil 1/1`, `parafrase 0/5`, `typo 1/1`, `sem_match 2/2`, total `4/9`, e 0 itens errados (P4).

**Baseline probes da regeneração**

As linhas abaixo rodaram sobre o código atual da branch `feat/F01-integracao` (commit `c178859`, com a F01 da versão anterior implementada), com as mesmas condições da tabela anterior: dependências de `backend/requirements.txt` no Python ativo, diretório de trabalho `backend/`, sem `.env`. Nenhuma linha chama a OpenAI: a API de embeddings é o dublê da F01 (`start_stub`, numa thread com porta efêmera), alcançado por `OPENAI_BASE_URL`. As linhas com banco usam um Postgres descartável (`pgvector/pgvector:pg16`) em `127.0.0.1:55433`, criado pela própria linha e parado no fim (`--rm` o apaga). O modo `q5` imprime só contagens: nenhuma pergunta do conjunto inédito aparece na saída.

| Item | Claim | Command | Observed (copied) | Verdict |
|------|-------|---------|-------------------|---------|
| API-BATCH-01, API-BATCH-03, API-BATCH-04 | Precondição: o texto do item "Qual o prazo de entrega?" com a resposta do seed, normalizado, é igual à pergunta do cenário normalizada, e os 50 textos de pergunta e resposta do seed são distintos | `cd backend && python ../probe_f01_v2.py q1` | `resposta do seed para 'Qual o prazo de entrega?': O prazo padrão é de 5 a 10 dias úteis, dependendo da sua região.` / `normalize_text(Q_BATCH) = 'qual o prazo de entrega o prazo padrao e de 5 a 10 dias uteis dependendo da sua regiao'` / `normalize_text(f'{P} {resposta do seed}') == normalize_text(Q_BATCH): True` / `itens do seed: 50 \| textos de pergunta + resposta distintos: 50` | holds |
| API-INVALIDATE-02 | Precondição: a pergunta do cenário, normalizada, é o texto novo do item, e as duas perguntas de cenário cabem no limite de 1.000 caracteres | `cd backend && python ../probe_f01_v2.py q1` | `normalize_text(Q_NOVA) = 'qual o prazo de entrega o prazo padrao e de 3 a 7 dias uteis dependendo da sua regiao'` / `tamanho de Q_BATCH e de Q_NOVA: 89 88` | holds |
| API-INVALIDATE-03 | Precondição: "Como redefino minha senha?" não é a pergunta de outro item do seed | `cd backend && python ../probe_f01_v2.py q1` | `'Como redefino minha senha?' já é pergunta do seed: False` | holds |
| API-BATCH-01, API-BATCH-03, API-BATCH-04 | O lote dos itens leva a pergunta seguida da resposta, e a pergunta do cenário recebe o item "Qual o prazo de entrega?" com score de pelo menos 0,99 | `cd backend && python ../probe_f01_v2.py q2` | `requisições ao dublê: 2 \| textos por requisição: [50, 1]` / `lote dos itens == perguntas normalizadas: True \| == pergunta + resposta: False` / `entrada da requisição da pergunta: ["qual o prazo de entrega o prazo padrao e de 5 a 10 dias uteis dependendo da sua regiao"]` / `item mais próximo: Como altero minha senha atual? \| score: 0.0497` / `resultado da busca: None` | changed-by-feature (`texto_do_item` em `EmbeddingSimilarityService.ensure_embeddings`, D14) |
| CLI-PREGEN-01, CLI-PREGEN-05 | O comando de pré-geração envia a pergunta seguida da resposta de cada item | `docker run -d --rm --name faq-probe-pg -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=faq_chatbot -p 127.0.0.1:55433:5432 pgvector/pgvector:pg16 && cd backend && DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:55433/faq_chatbot python ../probe_f01_v2.py q6; docker stop faq-probe-pg` | `gerar_embeddings: exit 0 \| stdout: 50 embeddings gerados, 0 já existiam` / `requisições ao dublê: 1 \| textos: 50` / `lote == perguntas normalizadas: True` / `lote == pergunta + resposta: False` | changed-by-feature (`texto_do_item` em `scripts/gerar_embeddings.py`, D14) |
| API-INVALIDATE-01, API-INVALIDATE-03 | Precondição: com `COOKIE_SECURE=false` e sem `SMTP_HOST`, o login por OTP com o código do log dá a sessão de admin, e `PUT /api/faq/{id}` responde 200 | `docker run -d --rm --name faq-probe-pg -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=faq_chatbot -p 127.0.0.1:55433:5432 pgvector/pgvector:pg16 && cd backend && DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:55433/faq_chatbot python ../probe_f01_v2.py q3; docker stop faq-probe-pg` | `otp/verify: 200 \| cookie session: True` / `PUT com resposta nova: 200 \| resposta gravada: O prazo padrão é de 3 a 7 dias úteis, dependendo da sua região.` | holds |
| API-INVALIDATE-01 | O vetor do item cuja resposta mudou deixa de ser o gravado antes | `docker run -d --rm --name faq-probe-pg -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=faq_chatbot -p 127.0.0.1:55433:5432 pgvector/pgvector:pg16 && cd backend && DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:55433/faq_chatbot python ../probe_f01_v2.py q3; docker stop faq-probe-pg` | `item alterado com embedding nulo: False` | changed-by-feature (`FaqRepository.update` compara também a resposta, D15) |
| API-INVALIDATE-01 | Os outros 49 itens mantêm o vetor | `docker run -d --rm --name faq-probe-pg -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=faq_chatbot -p 127.0.0.1:55433:5432 pgvector/pgvector:pg16 && cd backend && DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:55433/faq_chatbot python ../probe_f01_v2.py q3; docker stop faq-probe-pg` | `outros itens com o mesmo embedding de antes: 49 de 49` | holds |
| API-INVALIDATE-02 | A consulta seguinte gera de novo o item alterado com o texto novo e responde com score de pelo menos 0,99 | `docker run -d --rm --name faq-probe-pg -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=faq_chatbot -p 127.0.0.1:55433:5432 pgvector/pgvector:pg16 && cd backend && DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:55433/faq_chatbot python ../probe_f01_v2.py q3; docker stop faq-probe-pg` | `consulta seguinte: 200 \| sem_resposta: True \| score: None` / `requisições ao dublê: [1]` | changed-by-feature (D14 e D15) |
| API-INVALIDATE-03 | Mudar a pergunta zera o vetor | `docker run -d --rm --name faq-probe-pg -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=faq_chatbot -p 127.0.0.1:55433:5432 pgvector/pgvector:pg16 && cd backend && DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:55433/faq_chatbot python ../probe_f01_v2.py q3; docker stop faq-probe-pg` | `PUT com pergunta nova: 200 \| item com embedding nulo: True` | holds |
| CLI-MIGRATE-01 | `alembic upgrade head` a partir da revisão `0001` com vetores deixa os vetores nulos | `docker run -d --rm --name faq-probe-pg -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=faq_chatbot -p 127.0.0.1:55433:5432 pgvector/pgvector:pg16 && cd backend && DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:55433/faq_chatbot python ../probe_f01_v2.py q4; docker stop faq-probe-pg` | `alembic heads: 0001 (head)` / `com embedding antes: 50` / `alembic upgrade head: exit 0` / `com embedding depois: 50` | changed-by-feature (migration `0002`, D16) |
| REPO-HOLDOUT-01, REPO-HOLDOUT-02 | O arquivo da segunda rodada, já versionado, cumpre as regras de quantidade, tipo, categoria e originalidade | `cd backend && python ../probe_f01_v2.py q5` | `objetos: 30 \| só as 3 chaves: True` / `tipos: {'parafrase': 20, 'sem_match': 10}` / `paráfrases com pergunta esperada do seed: 20` / `sem_match com esperada nula: 10` / `paráfrases por categoria: {'Conta': 3, 'Conta Premium': 3, 'Entrega': 4, 'Pagamentos': 3, 'Segurança e Privacidade': 4, 'Suporte Técnico': 3}` / `iguais a similarity_eval_dataset.json (21 perguntas): 0` / `iguais a similarity_demo_0412_dataset.json (9 perguntas): 0` / `iguais a similarity_holdout_dataset.json (30 perguntas): 0` / `distintas entre si: 30 de 30` | holds |
| REPO-HOLDOUT-03 | Precondição: o arquivo da segunda rodada tem commit de criação, e nenhum commit registra resultado dele em `docs/similarity_eval_output.txt` | `git log --diff-filter=A --format=%h -- backend/scripts/similarity_holdout_v2_dataset.json && git log --reverse --format=%h -S similarity_holdout_v2_dataset.json -- docs/similarity_eval_output.txt` | `c178859` (a segunda consulta não imprime nada) | holds (o commit do resultado só passa a existir com a etapa 19 do plano) |
| CLI-EVAL-01 | Com o vetor de pergunta e resposta, `embedding`, limiar 0,55 e a OpenAI real, o gabarito dá 21/21 | `cd backend && SIMILARITY_BACKEND=embedding SIMILARITY_THRESHOLD=0.55 python -m scripts.eval_similarity` | não executado | unprobed (exige a API paga da OpenAI e a implementação de D14). Evidência registrada: experimento de calibração rodado em 2026-12-05 (UTC) com a chave do dono, com o gerador da F01 e o texto de D14, sobre os 21 casos do gabarito mais os 9 de 04/12, com o cosseno calculado em Python: `== pergunta+resposta: 30/30 certos, 0 errados, 0 sem resposta` / `top-1 certo: min 0.5701 \| fora da base (sem_match): max 0.3656`. Na mesma rodada, o vetor só da pergunta deu `30/30`, `min 0.5909`, `max 0.4288` |
| CLI-EVAL-02 | Com a OpenAI real, o conjunto da segunda rodada atinge as metas | `cd backend && SIMILARITY_BACKEND=embedding SIMILARITY_THRESHOLD=0.55 python -m scripts.eval_similarity --dataset backend/scripts/similarity_holdout_v2_dataset.json` | não executado | unprobed (exige a API paga; e a Regra 2 proíbe rodar o conjunto antes da medição registrada da etapa 19) |
| E2E-DEMO-01 | Na demo publicada, com o vetor de pergunta e resposta, a primeira consulta depois de zerar os vetores responde em até 5 s com o item do prazo | não há comando local: a medição é feita no navegador contra a demo publicada | não executado | unprobed (exige a demo publicada e a API paga). Evidência: a pergunta do item, "Quanto tempo demora pra chegar meu produto?", está entre os 9 casos de 04/12 do experimento de calibração acima, que acertou os 30 casos |

`probe_f01_v2.py` (colocado na raiz do repositório e executado de `backend/`; não é versionado):

```python
"""Sondas de linha de base da regeneração da F01 (vetor do item com pergunta e resposta).

Uso, a partir da raiz do repositório:  cd backend && python ../probe_f01_v2.py <modo>
Modos sem banco: q1 (valores literais), q2 (busca com o dublê, banco em memória), q5 (conjunto da 2ª rodada).
Modos com banco (DATABASE_URL apontando para um Postgres descartável em 127.0.0.1:55433):
q3 (edição pelo admin e consulta seguinte), q4 (migrations), q6 (comando de pré-geração).
Nenhum modo chama a OpenAI: a API de embeddings é o dublê da F01, numa thread, com porta efêmera.
O q5 imprime só contagens: nenhuma pergunta do conjunto inédito aparece na saída.
"""

import asyncio
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import time

MODE = sys.argv[1] if len(sys.argv) > 1 else "q1"
COM_BANCO = MODE in ("q3", "q4", "q6")

if COM_BANCO:
    assert "127.0.0.1:55433" in os.environ.get("DATABASE_URL", ""), "aponte DATABASE_URL para o Postgres descartável"
else:
    os.environ["DATABASE_URL"] = "postgresql+asyncpg://probe:probe@127.0.0.1:1/probe"
os.environ["OPENAI_API_KEY"] = "sk-test-stub"
os.environ["SIMILARITY_BACKEND"] = "embedding"
os.environ["SIMILARITY_THRESHOLD"] = "0.55"
for nome in ("OPENAI_MODEL", "FALLBACK_SIMILARITY_THRESHOLD", "DEMO_MODE", "SMTP_HOST", "ADMIN_EMAIL"):
    os.environ.pop(nome, None)
os.environ["COOKIE_SECURE"] = "false"  # o cliente de teste fala HTTP sem TLS e não reenviaria um cookie Secure
sys.path.insert(0, os.getcwd())

from tests.fakes.openai_embeddings_stub import start_stub  # noqa: E402

STUB = None
if MODE in ("q2", "q3", "q6"):
    STUB = start_stub(os.path.join(tempfile.mkdtemp(), "stub.jsonl"))
    os.environ["OPENAI_BASE_URL"] = STUB.base_url

from scripts.seed_faq import SEED  # noqa: E402

P = "Qual o prazo de entrega?"
Q_BATCH = "Qual o prazo de entrega? O prazo padrão é de 5 a 10 dias úteis, dependendo da sua região."
R_NOVA = "O prazo padrão é de 3 a 7 dias úteis, dependendo da sua região."
Q_NOVA = f"{P} {R_NOVA}"
P_SENHA = "Como recupero minha senha?"
P_SENHA_NOVA = "Como redefino minha senha?"
ADMIN = "admin@example.com"


def pares_do_seed() -> list[tuple[str, str, str]]:
    return [(nome, p, r) for _slug, nome, perguntas in SEED for p, r in perguntas]


def esperar_banco() -> None:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    async def tentar() -> None:
        engine = create_async_engine(os.environ["DATABASE_URL"], poolclass=NullPool)
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        finally:
            await engine.dispose()

    for _ in range(60):
        try:
            asyncio.run(tentar())
            return
        except Exception:  # o contêiner ainda está subindo
            time.sleep(1)
    raise SystemExit("Postgres descartável não respondeu em 60 s")


def consultar(sql: str) -> list[tuple]:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    async def rodar() -> list[tuple]:
        engine = create_async_engine(os.environ["DATABASE_URL"], poolclass=NullPool)
        try:
            async with engine.connect() as conn:
                return [tuple(linha) for linha in (await conn.execute(text(sql))).all()]
        finally:
            await engine.dispose()

    return asyncio.run(rodar())


def rodar(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], capture_output=True, text=True, encoding="utf-8", env=os.environ)


def preparar(estado: str) -> None:
    r = rodar("-m", "alembic", "upgrade", "head")
    assert r.returncode == 0, r.stderr
    r = rodar("-m", "tests.fakes.prepare_state", estado)
    assert r.returncode == 0, r.stderr
    print(f"prepare_state: {r.stdout.strip()}")


def main() -> None:
    from app.services.similarity_service import normalize_text

    if MODE == "q1":
        resposta_seed = next(r for _c, p, r in pares_do_seed() if p == P)
        print("resposta do seed para 'Qual o prazo de entrega?':", resposta_seed)
        print("normalize_text(Q_BATCH) =", repr(normalize_text(Q_BATCH)))
        print("normalize_text(f'{P} {resposta do seed}') == normalize_text(Q_BATCH):", normalize_text(f"{P} {resposta_seed}") == normalize_text(Q_BATCH))
        print("normalize_text(Q_NOVA) =", repr(normalize_text(Q_NOVA)))
        print("tamanho de Q_BATCH e de Q_NOVA:", len(Q_BATCH), len(Q_NOVA))
        textos = [normalize_text(f"{p} {r}") for _c, p, r in pares_do_seed()]
        print("itens do seed:", len(textos), "| textos de pergunta + resposta distintos:", len(set(textos)))
        print("algum texto de item igual a 'qual o prazo de entrega':", "qual o prazo de entrega" in textos)
        print("'Como redefino minha senha?' já é pergunta do seed:", P_SENHA_NOVA in [p for _c, p, _r in pares_do_seed()])
        return

    if MODE == "q2":
        from app.api.chat import get_similarity_service
        from app.models import Categoria, FaqItem

        # Instâncias transitórias do ORM: ensure_embeddings usa set_committed_value, que exige um objeto mapeado.
        itens = [
            FaqItem(id=n, categoria_id=1, categoria=Categoria(nome=c), pergunta=p, resposta=r, embedding=None)
            for n, (c, p, r) in enumerate(pares_do_seed(), start=1)
        ]

        class RepoEmMemoria:
            async def list_all(self, only_active: bool = True):
                return list(itens)

            async def save_embedding_batch(self, pares):
                por_id = dict(pares)
                for item in itens:
                    if item.id in por_id:
                        item.embedding = por_id[item.id]

            async def find_nearest_by_embedding(self, vetor, ids):
                melhor = None
                for item in itens:
                    if item.id in ids and item.embedding is not None:
                        dist = 1.0 - sum(a * b for a, b in zip(vetor, item.embedding, strict=True))
                        if melhor is None or dist < melhor[1]:
                            melhor = (item, dist)
                return melhor

        repo = RepoEmMemoria()
        match = asyncio.run(get_similarity_service().find_best_match(Q_BATCH, repo))
        reqs = STUB.requests()
        print("requisições ao dublê:", len(reqs), "| textos por requisição:", [len(r["input"]) for r in reqs])
        lote = next(r["input"] for r in reqs if len(r["input"]) == 50)
        so_pergunta = sorted(normalize_text(p) for _c, p, _r in pares_do_seed())
        com_resposta = sorted(normalize_text(f"{p} {r}") for _c, p, r in pares_do_seed())
        print("lote dos itens == perguntas normalizadas:", sorted(lote) == so_pergunta, "| == pergunta + resposta:", sorted(lote) == com_resposta)
        print("entrada da requisição da pergunta:", json.dumps(next(r["input"] for r in reqs if len(r["input"]) == 1), ensure_ascii=False))
        perto = asyncio.run(repo.find_nearest_by_embedding(asyncio.run(get_similarity_service().vector_for(Q_BATCH)), [i.id for i in itens]))
        print("item mais próximo:", perto[0].pergunta, "| score:", round(1.0 - perto[1], 4))
        print("resultado da busca:", None if match is None else (match.categoria, round(match.score, 4)))
        return

    if MODE == "q5":
        from collections import Counter

        cat_de = {p: c for c, p, _r in pares_do_seed()}
        novo = json.load(open("scripts/similarity_holdout_v2_dataset.json", encoding="utf-8"))
        par = [c for c in novo if c["tipo"] == "parafrase"]
        print("objetos:", len(novo), "| só as 3 chaves:", all(set(c) == {"pergunta", "faq_pergunta_esperada", "tipo"} for c in novo))
        print("tipos:", dict(Counter(c["tipo"] for c in novo)))
        print("paráfrases com pergunta esperada do seed:", sum(c["faq_pergunta_esperada"] in cat_de for c in par))
        print("sem_match com esperada nula:", sum(c["faq_pergunta_esperada"] is None for c in novo if c["tipo"] == "sem_match"))
        print("paráfrases por categoria:", dict(sorted(Counter(cat_de[c["faq_pergunta_esperada"]] for c in par).items())))
        nn = [normalize_text(c["pergunta"]) for c in novo]
        for nome in ("similarity_eval_dataset.json", "similarity_demo_0412_dataset.json", "similarity_holdout_dataset.json"):
            outros = {normalize_text(c["pergunta"]) for c in json.load(open(f"scripts/{nome}", encoding="utf-8"))}
            print(f"iguais a {nome} ({len(outros)} perguntas):", len(set(nn) & outros))
        print("distintas entre si:", len(set(nn)), "de", len(nn))
        return

    esperar_banco()

    if MODE == "q4":
        preparar("seed-50-com-vetor")
        r = rodar("-m", "alembic", "heads")
        print("alembic heads:", r.stdout.strip())
        print("com embedding antes:", consultar("SELECT count(embedding) FROM faq_item")[0][0])
        r = rodar("-m", "alembic", "upgrade", "head")
        print("alembic upgrade head: exit", r.returncode)
        print("com embedding depois:", consultar("SELECT count(embedding) FROM faq_item")[0][0])
        return

    if MODE == "q6":
        preparar("seed-50-sem-vetor")
        r = rodar("-m", "scripts.gerar_embeddings")
        print("gerar_embeddings: exit", r.returncode, "| stdout:", r.stdout.strip())
        reqs = STUB.requests()
        lote = reqs[0]["input"]
        print("requisições ao dublê:", len(reqs), "| textos:", len(lote))
        print("lote == perguntas normalizadas:", sorted(lote) == sorted(normalize_text(p) for _c, p, _r in pares_do_seed()))
        print("lote == pergunta + resposta:", sorted(lote) == sorted(normalize_text(f"{p} {r}") for _c, p, r in pares_do_seed()))
        return

    if MODE == "q3":
        preparar("seed-50-com-vetor")
        from fastapi.testclient import TestClient

        from app.main import app

        logbuf: list[str] = []

        class Coletor(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                logbuf.append(record.getMessage())

        logging.getLogger("app.services.auth_service").addHandler(Coletor())

        def vetores() -> dict[int, str]:
            return {i: v for i, v in consultar("SELECT id, embedding::text FROM faq_item")}

        with TestClient(app) as c:
            c.post("/api/auth/otp/request", json={"email": ADMIN})
            codigo = re.search(rf"OTP para {re.escape(ADMIN)}: (\d{{6}})", "\n".join(logbuf)).group(1)
            r = c.post("/api/auth/otp/verify", json={"email": ADMIN, "codigo": codigo})
            print("otp/verify:", r.status_code, "| cookie session:", "session" in c.cookies)
            itens = {i["pergunta"]: i for i in c.get("/api/faq").json()}
            alvo = itens[P]
            antes = vetores()
            r = c.put(f"/api/faq/{alvo['id']}", json={"categoria_id": alvo["categoria_id"], "pergunta": P, "resposta": R_NOVA, "ativo": True})
            depois = vetores()
            print("PUT com resposta nova:", r.status_code, "| resposta gravada:", r.json()["resposta"])
            print("item alterado com embedding nulo:", depois[alvo["id"]] is None)
            outros = [i for i in antes if i != alvo["id"]]
            print("outros itens com o mesmo embedding de antes:", sum(depois[i] == antes[i] and depois[i] is not None for i in outros), "de", len(outros))
            r = c.post("/api/chat/ask", json={"pergunta": Q_NOVA})
            corpo = r.json()
            print("consulta seguinte:", r.status_code, "| sem_resposta:", corpo["sem_resposta"], "| score:", corpo["score"])
            print("requisições ao dublê:", [len(x["input"]) for x in STUB.requests()])
            senha = itens[P_SENHA]
            r = c.put(f"/api/faq/{senha['id']}", json={"categoria_id": senha["categoria_id"], "pergunta": P_SENHA_NOVA, "resposta": senha["resposta"], "ativo": True})
            print("PUT com pergunta nova:", r.status_code, "| item com embedding nulo:", vetores()[senha["id"]] is None)
        return


try:
    main()
finally:
    if STUB is not None:
        STUB.stop()
```

### Assumptions

Cada linha abaixo veio da política de aceitação automática do modo em lote (*Auto-Accept Policy*), porque o PRD não respondia à decisão. A linha da política que a produziu está entre colchetes. As linhas 19 a 23 vieram da regeneração em modo de uma funcionalidade, na qual as decisões técnicas com recomendação clara foram aplicadas sem entrevista, para o dono revisar.

1. **Escopo completo.** O PRD não divide a F01 em Core e Full. [Regra de escopo do Step 2: sem os dois blocos, escopo completo]
2. **Superfícies do contrato:** `Service` (o gerador tem consumidores fora da F01: F02 e F07, PRD §6 *Provides* e §8), `HTTP API` (chat), `CLI` (pré-geração e avaliação), `Repository` (extensão do catálogo, para os critérios sobre arquivos versionados e histórico do git) e `E2E` (demo publicada). Não há `## UI`: a F01 não muda o frontend, e os passos 3 e 4 de *Experience* dizem "como já faz hoje" e "a mensagem atual". [Contract surface set ambiguous]
3. **Divergência com o PRD, para o dono revisar:** o passo 3 de *Experience* diz que o chat mostra a resposta "com o rótulo da categoria, como já faz hoje", mas o chat atual (`frontend/src/components/domain/chat-window.tsx`) não exibe `categoria`; só a API a devolve. A F01 não muda a tela; o contrato verifica `categoria` apenas no corpo da resposta da API. [Description too vague: decisão documentada, sem inferência silenciosa]
4. **Quality gates incluídos sem perguntar**, todos os detectados em `.github/workflows/ci.yml`, `backend/pyproject.toml` e `frontend/package.json`: `ruff check`, `ruff format --check`, `mypy` e `pytest` no backend; `lint`, `typecheck`, `test` e `build` no frontend; Playwright contra o Docker Compose. Não há script que agregue os gates. Hoje os gates do backend passam (96 testes, ruff, format e mypy limpos, rodados num venv Python 3.11 fora do projeto). [Quality gates clarification, gates detectados]
5. **Dublê HTTP da OpenAI em `backend/tests/fakes/`.** O projeto só usa `AsyncMock` dentro dos testes e não tem pasta de mocks; o README fala em "fakes". O dublê usa só a biblioteca padrão e é ligado por `OPENAI_BASE_URL`, que o SDK já lê (sonda P1), sem variável nova na aplicação. [No codebase patterns found → boa prática da stack]
6. **Caminho dos arquivos de dados.** Não existe pasta de fixtures no backend. Os conjuntos ficam em `backend/scripts/`, ao lado do gabarito atual; o caminho do conjunto inédito é fixado pelo PRD, e o dos 9 casos de 04/12 segue a mesma pasta. [Partial PRD specifications]
7. **Cliente OpenAI com `timeout=10.0` e `max_retries=0`** (D3), em constantes, sem variável de ambiente nova. [Technical decisions with a clear recommendation]
8. **Interface do gerador, lotes consecutivos de 100, pendentes ordenados por `id` e gerados antes da pergunta** (D1, D2, D5). [Technical decisions with a clear recommendation]
9. **Limiar injetado no fuzzy, atalho para chave vazia e aviso no `lifespan`** (D6, D7). [Technical decisions with a clear recommendation]
10. **Comando de pré-geração:** stdout para sucesso e stderr para erros; só itens ativos; independe de `SIMILARITY_BACKEND`; checa a chave antes de abrir o banco; base sem itens ativos imprime `0 embeddings gerados, 0 já existiam` (D9). [Partial PRD specifications]
11. **`eval_similarity`:** resolução do `--dataset`, cabeçalho `Dataset:`, coluna "Item errado", código 2 para arquivo inexistente (D11, D12). [Partial PRD specifications]
12. **Originalidade do conjunto inédito comparada depois de `normalize_text`**, sem repetição entre os 30 casos, e categoria de uma paráfrase dada pela categoria do item esperado no seed (D13). [Partial PRD specifications]
13. **Registro da medição.** A rodada do conjunto inédito da segunda rodada é anexada a `docs/similarity_eval_output.txt` com o cabeçalho que contém `similarity_holdout_v2_dataset.json`, num commit posterior a `c178859`, que versiona o conjunto; ninguém roda esse conjunto contra o `embedding` antes da etapa 19 do plano. A primeira rodada já está registrada no mesmo arquivo. [Partial PRD specifications]
14. **Itens que exigem a OpenAI real ou a demo publicada** (CLI-EVAL-01, CLI-EVAL-02, E2E-DEMO-01, e REPO-HOLDOUT-03, que depende do registro da medição) só podem ser exercitados pelo dono do projeto, com a chave dele (custo estimado abaixo de US$ 0,001 por rodada, cerca de 10 tokens por pergunta). Todos os outros itens usam o stub e nunca chegam à API real. [Contract surface set ambiguous + restrição do dono do repositório]
15. **Riscos de margem abaixo de 20%** (sondas): o fallback a 0,72 acerta o "cenha" com 0,76 (5,6% acima) e barra o maior score de item errado, 0,6875 (4,5% abaixo); um item novo no seed ou uma troca de versão do rapidfuzz pode mudar isso. API-THRESHOLD-01 e 03 usam 0,6875 contra 0,65 (5,8%). [Baseline probe margin under 20%]
16. **Riscos não sondados, da evidência registrada:** com o vetor de pergunta e resposta, o menor score de um acerto no experimento de calibração (21 casos do gabarito e 9 de 04/12) foi 0,5701 contra o limiar 0,55 (3,7% acima), e o maior score fora da base foi 0,3656; uma variação da API pode derrubar o caso mais justo. Da versão anterior, com o vetor só da pergunta: no gabarito, "Quero falar com uma pessoa de verdade, não um robô" teve 0,5909 contra o limiar 0,55 (7,4% acima); "Quanto tempo demora pra chegar meu produto?" teve 0,62 na rodada original (12,7% acima), e é a pergunta do E2E-DEMO-01. Uma variação da API pode derrubar esses casos. [Baseline probe margin under 20%, aplicado à evidência documentada]
17. **E2E-DEMO-01 pelo navegador**, medindo do clique em "Enviar" até a bolha do bot, para valer com ou sem outras features já publicadas na demo. [Contract surface set ambiguous]
18. **Vercel e chave de API.** A troca das variáveis na Vercel e a criação da chave exclusiva com teto de US$ 1 ficam com o dono (PRD §7). A F01 só documenta `FALLBACK_SIMILARITY_THRESHOLD` e o comando de pré-geração no README; a reescrita das seções da demo no README é da F05. [Description too vague: decisão documentada]
19. **Decisões da regeneração sem entrevista.** D14 (o texto do item é o mesmo do experimento de calibração), D15 (comparação literal no repositório, como a regra da pergunta já fazia) e D16 (migration de dados no lugar de uma coluna com hash) foram aplicadas como recomendação técnica clara, sem perguntar ao dono, para seguir a decisão dele de 2026-12-05: vetor de pergunta e resposta, pelo fluxo completo. [Regeneração: decisão técnica com recomendação clara]
20. **Login de admin nos itens de edição.** O contrato usa o login por OTP que o backend já tem: sem `SMTP_HOST`, o código aparece no log, o mesmo mecanismo do Playwright (`frontend/e2e/helpers/otp.ts`). Contra o backend local em HTTP, os itens declaram `COOKIE_SECURE=false`, porque com o padrão `true` o cliente HTTP não reenvia o cookie; a primeira execução da sonda `q3`, sem esse ajuste, não recebeu a lista de itens de `GET /api/faq`. [Regeneração: cenário escolhido por sonda]
21. **Referências do PRD ao conjunto inédito em F04 e F05.** O PRD diz "as 30 do conjunto inédito (F01)" (F04) e "o mesmo arquivo do conjunto inédito de F01" (F05) sem dizer a rodada. Esta spec entrega à F05 o arquivo da segunda rodada (*Provides*). Proposta, com o dono do projeto como responsável: confirmar isso nas specs de F04 e F05 quando forem geradas ou regeneradas. [Regeneração: divergência documentada]
22. **Migration no banco da demo.** Aplicar `alembic upgrade head` no Neon zera os vetores da demo. A etapa 20 do plano faz isso só depois que a segunda rodada atingir as metas, e confere no próprio banco (Regra 20); até lá, a demo continua com `fuzzy`, como o dono decidiu em 2026-12-05. [Regeneração: decisão do dono registrada]
23. **Itens de edição e a F07.** API-INVALIDATE-01 e 03 afirmam que o vetor "não é mais o gravado", e não que fica nulo, e API-INVALIDATE-02 não conta requisições: os três continuam válidos quando a F07 passar a gerar o vetor na própria gravação. [Regeneração: decisão técnica com recomendação clara]

## 4. Component Overview

**Backend:**

| File Path | New/Modified | Purpose | Key Responsibilities |
|-----------|--------------|---------|---------------------|
| `backend/app/config.py` | Modified | Configuração | Novo campo `fallback_similarity_threshold: float = 0.72` (variável `FALLBACK_SIMILARITY_THRESHOLD`). |
| `backend/app/services/embedding_generator.py` | New | Gerador em lote (serviço público para F02 e F07) | `EmbeddingBatch` (`@dataclass(frozen=True)`: `modelo: str`, `textos: tuple[str, ...]`, `vetores: tuple[list[float], ...]`); `EmbeddingBatchGenerator(client, modelo)` com `BATCH_SIZE = 100`, `iter_batches(textos)` e `generate(textos)`; ordena `response.data` por `index`; propaga `openai.APIError` sem embrulhar; lista vazia não chama a API. |
| `backend/app/services/similarity_service.py` | Modified | Busca por similaridade | `texto_do_item(pergunta, resposta) -> str` (D14), usado por `ensure_embeddings` para o texto de cada item; `FuzzySimilarityService(threshold: float \| None = None)`; `EmbeddingSimilarityService(generator: EmbeddingBatchGenerator)` (o cliente e o modelo passam a viver no gerador); `ensure_embeddings` ordena os pendentes por `id`, itera os lotes, grava cada um com `save_embedding_batch` e atribui o vetor em memória com `set_committed_value`; `vector_for` usa `generate([texto_normalizado])`; `HybridSimilarityService` e `FallbackSimilarityService` mantêm o comportamento (a mensagem de log do fallback não muda). |
| `backend/app/repositories/faq_repository.py` | Modified | Persistência | `save_embedding_batch(pares: Sequence[tuple[int, list[float]]])`: UPDATE por `id` em executemany e `commit()`; não falha se uma linha sumiu; lista vazia não toca o banco. `save_embeddings` é removido. `update` zera `embedding` quando a pergunta ou a resposta muda (D15). |
| `backend/app/api/_deps.py` | Modified | Dependências compartilhadas | `get_openai_client()` (`lru_cache`; `AsyncOpenAI(api_key=..., timeout=10.0, max_retries=0)`) e `get_embedding_generator()` (`lru_cache`; modelo de `OPENAI_MODEL`). Pontos de montagem que F02 e F07 vão reaproveitar. |
| `backend/app/api/chat.py` | Modified | Montagem dos backends | `get_similarity_service()`: `fuzzy` → `FuzzySimilarityService(threshold=similarity_threshold)`; `embedding`/`hybrid` com chave vazia → `FuzzySimilarityService(threshold=fallback_similarity_threshold)`; com chave → `FallbackSimilarityService(primário, FuzzySimilarityService(threshold=fallback_similarity_threshold))`. |
| `backend/app/main.py` | Modified | Inicialização | `lifespan` que registra `OPENAI_API_KEY vazia: o chat vai operar no fallback fuzzy` (nível WARNING) quando o backend é `embedding` ou `hybrid` e a chave está vazia. |
| `backend/scripts/gerar_embeddings.py` | New | Comando de pré-geração | Fluxo e mensagens da seção 5.2; usa `get_embedding_generator()` e `FaqRepository`; o texto de cada item vem de `texto_do_item` (D14). |
| `backend/scripts/eval_similarity.py` | Modified | Avaliação | `argparse` com `--dataset`; resolução do caminho (D11); cabeçalho `Dataset:`; coluna "Item errado" (D12). |
| `backend/scripts/similarity_holdout_dataset.json` | New | Conjunto inédito da primeira rodada | 30 casos no formato da seção 6.2; medido e gasto. |
| `backend/scripts/similarity_holdout_v2_dataset.json` | New | Conjunto inédito da segunda rodada | 30 casos no formato da seção 6.2, versionado em `c178859`, antes de qualquer medição. |
| `backend/scripts/similarity_demo_0412_dataset.json` | New | Casos de 04/12 | Os 9 casos da seção 6.2. |
| `backend/tests/fakes/__init__.py` | New | Pacote | Vazio. |
| `backend/tests/fakes/openai_embeddings_stub.py` | New | Dublê da API de embeddings | Servidor da seção 5.5, com `main()` para `python -m tests.fakes.openai_embeddings_stub` e uma função para subir numa thread com porta efêmera nos testes. |
| `backend/tests/fakes/prepare_state.py` | New | Preparador dos estados do contrato | `python -m tests.fakes.prepare_state <estado>`; `vetor_do_item` usa `texto_do_item`; estado novo `base-0001-com-vetor` (revisão `0001` do Alembic com os 50 itens do seed e seus vetores). |
| `backend/alembic/versions/0002_vetor_pergunta_e_resposta.py` | New | Migration de dados | `UPDATE faq_item SET embedding = NULL` no `upgrade` e no `downgrade` (D16). |

**Documentação e configuração:**

| File Path | New/Modified | Purpose | Key Responsibilities |
|-----------|--------------|---------|---------------------|
| `README.md` | Modified | Documentação | Linha de `FALLBACK_SIMILARITY_THRESHOLD` na tabela de variáveis (padrão `0.72`, só para o fuzzy de fallback de `embedding`/`hybrid`); comando `python -m scripts.gerar_embeddings` na seção de deploy, junto de migrations e seed, com o aviso de que a migration `0002` zera os vetores e de que a pré-geração roda depois dela. |
| `.env.example` | Modified | Configuração de exemplo | `FALLBACK_SIMILARITY_THRESHOLD=0.72`. |
| `docs/ARQUITETURA.md` | Modified | Convenções | Troca a menção a `save_embeddings` por `save_embedding_batch` e descreve o gerador em lote, o texto do vetor do item (pergunta e resposta) e a invalidação na edição. |
| `docs/similarity_eval_output.txt` | Modified | Saída bruta das avaliações | Anexa a rodada do gabarito e a do conjunto inédito da segunda rodada, com o cabeçalho `Dataset:` (a primeira rodada já está registrada). |

**Database:**

| Migration File | Tables Affected | Operation | Notes |
|----------------|-----------------|-----------|-------|
| `0002_vetor_pergunta_e_resposta.py` | `faq_item` | UPDATE de dados | Zera `embedding` (D16). A coluna `embedding vector(1536)` já existe (`0001_initial_schema.py`); sem mudança de esquema. |

## 5. API Contracts

### 5.1 `POST /api/chat/ask` (formato sem mudança)

- **Method:** POST
- **Path:** `/api/chat/ask`
- **Authentication:** nenhuma (rota pública, limite atual de 10 por minuto por IP)

**Request:**

| Field | Type | Required | Validation | Description |
|-------|------|----------|------------|-------------|
| `pergunta` | `string` | Yes | 1 a 1.000 caracteres depois de `strip()` | Pergunta do visitante |

**Request Example:**
```json
{ "pergunta": "Qual o prazo de entrega?" }
```

**Response (Success - 200):**

| Field | Type | Description |
|-------|------|-------------|
| `resposta` | `string` | Resposta do item, ou a mensagem de "não encontrei" |
| `faq_item_id` | `integer \| null` | Item escolhido |
| `categoria` | `string \| null` | Nome da categoria do item |
| `sem_resposta` | `boolean` | `true` abaixo do limiar aplicado |
| `score` | `number \| null` | Similaridade do item escolhido |

**Response Example (resposta pelo `embedding`):**
```json
{
  "resposta": "O prazo padrão é de 5 a 10 dias úteis, dependendo da sua região.",
  "faq_item_id": 31,
  "categoria": "Entrega",
  "sem_resposta": false,
  "score": 1.0
}
```

**Response Example (fallback com a OpenAI indisponível, abaixo de 0,72):**
```json
{
  "resposta": "Não encontrei uma resposta para sua pergunta. Tente reformular ou entre em contato com o suporte.",
  "faq_item_id": null,
  "categoria": null,
  "sem_resposta": true,
  "score": null
}
```

**Comportamento por configuração:**

| `SIMILARITY_BACKEND` | Chave | Situação da API | Busca usada | Limiar aplicado |
|---|---|---|---|---|
| `fuzzy` | qualquer | não é chamada | fuzzy | `SIMILARITY_THRESHOLD` |
| `embedding` ou `hybrid` | preenchida | responde | embedding ou híbrido | `SIMILARITY_THRESHOLD` |
| `embedding` ou `hybrid` | preenchida | falha (`openai.APIError`: 429, 401, 5xx, timeout, rede) | fuzzy de fallback, com aviso no log | `FALLBACK_SIMILARITY_THRESHOLD` |
| `embedding` ou `hybrid` | vazia | nunca é chamada | fuzzy de fallback, aviso só na inicialização | `FALLBACK_SIMILARITY_THRESHOLD` |

**Error Codes:**

| Code | HTTP Status | Description |
|------|-------------|-------------|
| (validação) | 422 | `pergunta` ausente, vazia ou acima de 1.000 caracteres (sem mudança) |
| (limite) | 429 | `{"detail": "Muitas requisições. Tente novamente em instantes."}` (sem mudança) |

Falha da OpenAI nunca produz 500: vira fallback.

### 5.2 `python -m scripts.gerar_embeddings` (executado de `backend/`)

Sem argumentos. Lê `OPENAI_API_KEY`, `OPENAI_MODEL`, `DATABASE_URL` e, se presente, `OPENAI_BASE_URL`.

Fluxo: (1) chave vazia → mensagem de erro e código 1, sem abrir o banco; (2) carrega os itens ativos; `M` = itens ativos que já têm vetor; (3) envia os pendentes, ordenados por `id`, ao gerador e grava cada lote assim que ele volta; (4) imprime o resumo.

| Situação | Saída | Fluxo | Código |
|---|---|---|---|
| Sucesso | `N embeddings gerados, M já existiam` (por exemplo, `50 embeddings gerados, 0 já existiam`) | stdout | 0 |
| Chave vazia ou ausente | `OPENAI_API_KEY não definida: nada foi gerado` | stderr | 1 |
| `openai.APIError` no meio (rede, 5xx, 429) | `N gerados antes da falha; rode de novo para concluir`, com `N` = vetores gravados nos lotes concluídos | stderr | 1 |

### 5.3 `python -m scripts.eval_similarity [--dataset <caminho>]` (executado de `backend/`)

| Argumento | Obrigatório | Descrição |
|---|---|---|
| `--dataset` | Não | Caminho do JSON de casos (formato da seção 6.2). Sem ele, `scripts/similarity_eval_dataset.json`. Resolução conforme D11. |

Saída (stdout), na ordem: `Dataset: <nome do arquivo> (<n> casos)`; a tabela por caso atual (`Tipo`, `Acerto`, `Score`, `Latência`, `Pergunta`); o resumo por categoria com a coluna nova; a linha `TOTAL`; a latência média. Exemplo do resumo:

```
Categoria       Acurácia     Casos   Item errado
------------------------------------------------
parafrase         85.0%      17/20   0/20
sem_match        100.0%      10/10   0/10
------------------------------------------------
TOTAL             90.0%      27/30   0/30
```

| Situação | Saída | Código |
|---|---|---|
| Rodada concluída | relatório acima (stdout); avisos de fallback, se houver, em stderr | 0 |
| Arquivo inexistente | `Arquivo de dataset não encontrado: <caminho dado>` (stderr), sem abrir o banco nem chamar a API | 2 |

### 5.4 Serviço `EmbeddingBatchGenerator` (`app/services/embedding_generator.py`)

| Membro | Assinatura | Comportamento |
|---|---|---|
| construtor | `EmbeddingBatchGenerator(client: AsyncOpenAI, modelo: str)` | Guarda o cliente e o modelo (padrão de produção: `text-embedding-3-small`, de `OPENAI_MODEL`). |
| `BATCH_SIZE` | `int = 100` | Máximo de textos por chamada. |
| `iter_batches` | `async def iter_batches(self, textos: Sequence[str]) -> AsyncIterator[EmbeddingBatch]` | Uma chamada `client.embeddings.create(model=modelo, input=lote)` por lote consecutivo de até 100 textos; entrega cada `EmbeddingBatch` assim que a chamada volta; em falha, propaga a `openai.APIError` depois de ter entregue os lotes anteriores. |
| `generate` | `async def generate(self, textos: Sequence[str]) -> EmbeddingBatch` | Consome `iter_batches` e devolve um único `EmbeddingBatch` com todos os textos e vetores, na ordem da entrada. Lista vazia → `EmbeddingBatch(modelo, (), ())` sem chamada. |

`EmbeddingBatch`: `modelo` (nome do modelo usado), `textos` (os textos do lote, na ordem da entrada), `vetores` (um vetor de 1.536 números por texto, na mesma ordem).

Fábrica de produção: `app.api._deps.get_embedding_generator()`, uma instância por processo, com o cliente de D3.

### 5.5 Dublê `POST /v1/embeddings` (`backend/tests/fakes/openai_embeddings_stub.py`)

Execução: `cd backend && python -m tests.fakes.openai_embeddings_stub --port <porta> --log <arquivo> [opções]`. O backend aponta para ele com `OPENAI_BASE_URL=http://127.0.0.1:<porta>/v1`.

| Opção | Padrão | Descrição |
|---|---|---|
| `--host` | `127.0.0.1` | Endereço de escuta |
| `--port` | (obrigatória) | Porta de escuta |
| `--log` | (obrigatória) | Arquivo JSONL, esvaziado na inicialização, com uma linha por requisição recebida |
| `--fail-from-call N` | `0` (nunca) | A N-ésima requisição e todas as seguintes falham (contagem a partir de 1) |
| `--fail-status S` | `500` | Status HTTP das requisições que falham |
| `--fail-code C` | (vazio) | Valor de `error.code` no corpo de erro, por exemplo `api_key_spend_limit_exceeded` com `--fail-status 429` |
| `--fail-disconnect` | desligado | As requisições que falham têm a conexão fechada sem resposta (simula erro de rede) |

**Request Example (enviado pelo SDK):**
```json
{ "model": "text-embedding-3-small", "input": ["qual o prazo de entrega"], "encoding_format": "base64" }
```

**Response Example (200):** um vetor por texto, de 1.536 números com norma 1, derivado de forma determinística do SHA-256 do texto (textos iguais dão vetores iguais). O dublê sempre devolve números em ponto flutuante; o SDK aceita esse formato mesmo quando pediu `base64` (ele só decodifica quando o valor é texto).
```json
{
  "object": "list",
  "data": [{ "object": "embedding", "index": 0, "embedding": [0.0123, -0.0456, "... 1536 valores"] }],
  "model": "text-embedding-3-small",
  "usage": { "prompt_tokens": 1, "total_tokens": 1 }
}
```

**Response Example (falha com `--fail-status 429 --fail-code api_key_spend_limit_exceeded`):**
```json
{ "error": { "message": "simulated failure", "type": "insufficient_quota", "code": "api_key_spend_limit_exceeded" } }
```

**Linha do log (JSONL):**
```json
{"n": 1, "model": "text-embedding-3-small", "input": ["qual o prazo de entrega"], "status": 200}
```
`input` é sempre gravado como lista; `status` é o status devolvido, ou `"disconnect"`.

**Error Codes:**

| Code | HTTP Status | Description |
|------|-------------|-------------|
| `not_found` | 404 | Caminho diferente de `/v1/embeddings` |
| `invalid_request` | 400 | Corpo sem `input` ou `input` vazio |

### 5.6 `PUT /api/faq/{id}` (formato sem mudança)

Rota do painel do admin, protegida pela sessão de admin (cookie `session`). O corpo (`categoria_id`, `pergunta`, `resposta`, `ativo`) e a resposta não mudam. Muda o efeito no banco: se a `pergunta` ou a `resposta` recebida difere da gravada, `faq_item.embedding` do item vira `NULL` na mesma transação (D15); mudar só `categoria_id` ou `ativo` mantém o vetor. A consulta seguinte com `embedding` ou `hybrid` gera de novo só esse item.

## 6. Data Model

### 6.1 Banco

Sem mudança de esquema. A coluna `faq_item.embedding` (`vector(1536)`, nula) continua sendo o único lugar dos vetores dos itens; a migration de dados `0002` zera os vetores gravados antes desta feature (D16).

**Table: `faq_item`** (colunas relevantes, sem mudança)

| Column | Type | Nullable | Default | Description |
|--------|------|----------|---------|-------------|
| `id` | `integer` | No | serial | Chave primária; define a ordem dos pendentes nos lotes |
| `pergunta` | `text` | No | - | Primeira parte do texto do vetor; mudá-la invalida o vetor |
| `resposta` | `text` | No | - | Segunda parte do texto do vetor; mudá-la invalida o vetor |
| `ativo` | `boolean` | No | `true` | Só itens ativos são gerados |
| `embedding` | `vector(1536)` | Yes | `NULL` | Vetor de `texto_do_item(pergunta, resposta)`; nulo até ser gerado |

**Indexes:** sem índice novo (50 a 150 itens; a busca é por `id IN (...)` com `ORDER BY` de distância e `LIMIT 1`).

| Index Name | Columns | Type | Purpose |
|------------|---------|------|---------|
| `faq_item_pkey` | `id` | btree | UPDATE por `id` na gravação por lote |

**Constraints:**

| Constraint | Type | Definition | Purpose |
|------------|------|------------|---------|
| `faq_item_pkey` | PRIMARY KEY | `id` | Alvo do UPDATE por lote |

**Gravação por lote (referência do SQL emitido):**
```sql
UPDATE faq_item SET embedding = $1 WHERE faq_item.id = $2;  -- executemany, um conjunto de parâmetros por item do lote
COMMIT;
```

**Migration `0002` (referência do SQL emitido):**
```sql
UPDATE faq_item SET embedding = NULL;  -- no upgrade e no downgrade
```

### 6.2 Arquivos de casos

Mesmo formato do gabarito atual (`backend/scripts/similarity_eval_dataset.json`): lista JSON de objetos.

| Field | Type | Required | Validation | Description |
|-------|------|----------|------------|-------------|
| `pergunta` | `string` | Yes | não vazia | Texto enviado à busca |
| `faq_pergunta_esperada` | `string \| null` | Yes | igual, letra a letra, a uma pergunta do seed; `null` em `sem_match` | Item esperado |
| `tipo` | `string` | Yes | `caso_facil`, `parafrase`, `typo` ou `sem_match` | Tipo do caso |

**`similarity_holdout_dataset.json` (conjunto inédito da primeira rodada, medido em 2026-12-05 e gasto):** 30 objetos; 20 `parafrase` com pelo menos 3 por categoria do seed (Conta, Pagamentos, Suporte Técnico, Entrega, Conta Premium, Segurança e Privacidade) e 10 `sem_match`. Nenhuma `pergunta` igual, depois de `normalize_text`, a uma das 21 do gabarito, a uma das 9 de 04/12 ou a outra do próprio conjunto. As perguntas são escritas em português do Brasil corrente, com as palavras de quem pergunta e não com o texto cadastrado; as fora da base são plausíveis para uma loja online (perto do domínio, mas sem item que as responda), para que o teste seja informativo. Ninguém roda o arquivo contra o `embedding` antes do commit que o versiona.

**`similarity_holdout_v2_dataset.json` (conjunto inédito da segunda rodada):** as mesmas regras do da primeira rodada, e nenhuma `pergunta` igual, depois de `normalize_text`, a uma das 30 da primeira rodada. Versionado no commit `c178859`, antes de qualquer medição; o primeiro resultado dele só entra em `docs/similarity_eval_output.txt` na etapa 19 do plano.

**`similarity_demo_0412_dataset.json` (9 casos de 04/12):**

| `pergunta` | `faq_pergunta_esperada` | `tipo` |
|---|---|---|
| Quero encerrar meu cadastro, como faço? | Como cancelo minha conta? | `parafrase` |
| Esqueci minha senha, e agora? | Como recupero minha senha? | `parafrase` |
| Vocês aceitam boleto? | Quais formas de pagamento são aceitas? | `parafrase` |
| Quanto tempo demora pra chegar meu produto? | Qual o prazo de entrega? | `parafrase` |
| Quero falar com uma pessoa de verdade, não um robô | Como falo com um atendente humano? | `parafrase` |
| Como recupero minha cenha? | Como recupero minha senha? | `typo` |
| Qual a previsão do tempo amanhã em Marte? | `null` | `sem_match` |
| Quais formas de pagamento vocês aceitam? | Quais formas de pagamento são aceitas? | `caso_facil` |
| Vocês vendem carros usados? | `null` | `sem_match` |

## 7. Testing Strategy

Os testes seguem a convenção do projeto (pytest + pytest-asyncio, `AsyncMock`/`MagicMock`, sem Postgres real). Os testes do gerador e do comando sobem o dublê da seção 5.5 numa thread, com porta efêmera.

**Test File Structure:**

| Test File | Test Type | Target | Coverage Goal |
|-----------|-----------|--------|---------------|
| `backend/tests/test_embedding_generator.py` | Unit + integração com o dublê | `EmbeddingBatchGenerator` | 95% |
| `backend/tests/test_similarity_service.py` | Unit (modificado) | geração pendente em lote, pergunta pelo gerador, limiar do fuzzy | 90% |
| `backend/tests/test_faq_repository.py` | Unit (modificado) | `save_embedding_batch` | 90% |
| `backend/tests/test_chat_factory.py` | Unit | `get_similarity_service` | 100% dos ramos |
| `backend/tests/test_config.py` | Unit (modificado) | `fallback_similarity_threshold` | campo novo |
| `backend/tests/test_main.py` | Unit (modificado) | aviso de inicialização | ramo novo |
| `backend/tests/test_gerar_embeddings.py` | Unit + dublê | comando de pré-geração | 90% |
| `backend/tests/test_eval_similarity.py` | Unit | `--dataset`, resolução do caminho, coluna "Item errado" | 90% |
| `backend/tests/test_similarity_datasets.py` | Unit | regras dos dois arquivos de casos novos | 100% das regras |
| `backend/tests/test_openai_embeddings_stub.py` | Integração | o próprio dublê | opções de falha e log |
| `backend/tests/test_prepare_state.py` | Unit (modificado) | `vetor_do_item` com pergunta e resposta | ramo novo |
| `backend/tests/test_migration_0002.py` | Unit | migration de dados | `upgrade` e `downgrade` |

**`test_embedding_generator.py`:**

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `test_generate_um_lote_preserva_ordem` | 3 textos, sendo o 1º igual ao 3º | 1 chamada com os 3 textos; vetores 0 e 2 iguais; vetor 1 diferente; cada vetor com 1.536 números; `modelo` igual ao configurado |
| `test_generate_150_textos_faz_dois_lotes` | 150 textos distintos | 2 chamadas, com 100 e 50 textos, na ordem da entrada; 150 vetores |
| `test_generate_lista_vazia_nao_chama_api` | `[]` | 0 chamadas; lote vazio |
| `test_iter_batches_entrega_lote_antes_da_falha` | dublê falha a partir da 2ª chamada | 1º lote entregue com 100 vetores; depois `openai.APIError` |
| `test_ordena_resposta_por_index` | cliente falso devolve `data` fora de ordem | vetores reordenados pelo `index` |
| `test_fabrica_sem_novas_tentativas` | `get_embedding_generator()` contra dublê que devolve 500 | exatamente 1 requisição registrada |

**`test_similarity_service.py` (casos novos ou alterados):**

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `test_ensure_embeddings_50_pendentes_um_lote` | 50 itens sem vetor | 1 chamada ao gerador com 50 textos normalizados; `save_embedding_batch` chamado 1 vez com 50 pares |
| `test_ensure_embeddings_grava_lote_antes_da_falha` | 150 pendentes, gerador falha no 2º lote | `save_embedding_batch` chamado 1 vez com 100 pares; `APIError` propagada |
| `test_ensure_embeddings_pendentes_ordenados_por_id` | itens fora de ordem | lote enviado na ordem de `id` |
| `test_ensure_embeddings_atribui_em_memoria_sem_marcar_como_alterado` | vetor gravado | `item.embedding` preenchido sem marcar o objeto como alterado |
| `test_vector_for_usa_gerador_com_o_texto_normalizado` | pergunta | `generate` chamado com `[texto_normalizado]` |
| `test_pergunta_do_visitante_vai_ao_gerador_sem_resposta` | 1 item pendente e a pergunta do visitante | o lote leva `texto_do_item` do item; `generate` recebe só a pergunta normalizada, sem a resposta de nenhum item |
| `TestTextoDoItem::test_junta_pergunta_e_resposta_normalizadas` | pergunta e resposta com acento e pontuação | igual a `normalize_text(f"{pergunta} {resposta}")` |
| `TestTextoDoItem::test_entradas_hostis_com_semente_fixa` | 500 pares de texto hostil gerados com `random.Random(20261205)` (vazios, só pontuação, acentos, espaços e quebras de linha) | igual a pergunta e resposta normalizadas em separado, unidas por um espaço quando as duas existem |
| `test_ensure_embeddings_envia_pergunta_e_resposta` | 2 itens pendentes | textos enviados iguais a `texto_do_item` de cada um, na ordem de `id` |
| `test_fuzzy_usa_limiar_do_construtor` | `FuzzySimilarityService(threshold=0.72)` e score 0,6875 | `None` |
| `test_fuzzy_sem_argumento_usa_similarity_threshold` | sem argumento | limiar igual a `similarity_threshold` |
| `test_fallback_429_responde_pelo_fuzzy_e_loga` | primário levanta `RateLimitError` | resultado do fuzzy; log com a mensagem atual |
| `test_falha_no_lote_de_pergunta_e_resposta_cai_no_fuzzy_com_o_limiar_do_fallback` | o gerador falha no lote de `texto_do_item` | o lote levava `texto_do_item`; a paráfrase com erro de digitação responde pelo fuzzy (score 0,76) e a pergunta fora da base fica abaixo de 0,72; log com a mensagem do fallback |

**`test_faq_repository.py` (casos novos):**

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `test_save_embedding_batch_executa_update_e_commita` | 2 pares | `session.execute` com UPDATE e 2 conjuntos de parâmetros; `commit` aguardado 1 vez |
| `test_save_embedding_batch_vazio_nao_toca_sessao` | `[]` | nem `execute` nem `commit` |
| `test_update_com_resposta_nova_zera_embedding` | mesma pergunta, resposta nova | `item.embedding is None` |
| `test_update_com_pergunta_nova_zera_embedding` | pergunta nova, mesma resposta | `item.embedding is None` |
| `test_update_so_de_categoria_e_ativo_mantem_embedding` | mesma pergunta e resposta, categoria e estado ativo novos | `item.embedding` igual ao de antes |

**`test_chat_factory.py`:**

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `test_fuzzy_usa_similarity_threshold` | `fuzzy`, 0,65 / 0,72 | `FuzzySimilarityService` com limiar 0,65 |
| `test_embedding_com_chave_usa_fallback_072` | `embedding` com chave | `FallbackSimilarityService` cujo fuzzy tem 0,72 |
| `test_hybrid_com_chave_usa_fallback_072` | `hybrid` com chave | idem |
| `test_chave_vazia_nao_cria_cliente_e_usa_fuzzy_072` | `embedding`, chave `""` | `FuzzySimilarityService` com 0,72; `get_openai_client` não chamado |
| `test_fallback_threshold_configuravel` | `FALLBACK_SIMILARITY_THRESHOLD=0.65` | fuzzy de fallback com 0,65 |
| `test_backend_invalido_levanta_value_error` | `SIMILARITY_BACKEND=xyz` | `ValueError` (sem mudança) |

**`test_main.py` (caso novo):** `test_lifespan_avisa_chave_vazia` (com `embedding` e chave vazia, o log de inicialização contém `OPENAI_API_KEY vazia: o chat vai operar no fallback fuzzy`) e `test_lifespan_sem_aviso_com_fuzzy`.

**`test_gerar_embeddings.py`:**

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `test_primeira_execucao_gera_todos` | 50 pendentes | stdout `50 embeddings gerados, 0 já existiam`; código 0 |
| `test_segunda_execucao_nao_gera` | 50 com vetor | stdout `0 embeddings gerados, 50 já existiam`; gerador não chamado |
| `test_sem_chave_sai_com_1` | chave vazia | stderr `OPENAI_API_KEY não definida: nada foi gerado`; código 1; repositório não instanciado |
| `test_falha_no_meio_mantem_lotes` | 150 pendentes, falha no 2º lote | stderr `100 gerados antes da falha; rode de novo para concluir`; código 1; 1 lote gravado |
| `test_base_vazia` | 0 itens ativos | stdout `0 embeddings gerados, 0 já existiam` |
| `test_envia_pergunta_e_resposta` | 2 pendentes | textos enviados ao gerador iguais a `texto_do_item` de cada item |

**`test_eval_similarity.py`:**

| Test Function | Description | Assertions |
|---------------|-------------|------------|
| `test_sem_dataset_usa_gabarito` | sem argumento | cabeçalho `Dataset: similarity_eval_dataset.json (21 casos)` |
| `test_dataset_com_prefixo_backend_resolve` | `backend/scripts/similarity_demo_0412_dataset.json` a partir de `backend/` | arquivo encontrado; 9 casos |
| `test_dataset_inexistente_sai_com_2` | caminho inexistente | stderr `Arquivo de dataset não encontrado: <caminho>`; código 2 |
| `test_conta_item_errado_por_tipo` | serviço falso com uma resposta errada em `parafrase` e uma resposta em `sem_match` | coluna "Item errado" `1/…` nas duas linhas e no `TOTAL` |

**`test_similarity_datasets.py`:** `test_holdout_tem_30_casos_e_tipos` (20 `parafrase` e 10 `sem_match`), `test_holdout_esperados_existem_no_seed`, `test_holdout_tres_parafrases_por_categoria`, `test_holdout_sem_repetir_gabarito_nem_0412` (comparação por `normalize_text`), `test_holdout_sem_duplicatas`, `test_holdout_nao_repete_perguntas_do_seed`, `test_demo_0412_tem_os_9_casos`. Os testes `test_holdout_*` recebem a fixture `holdout`, parametrizada com os dois arquivos (ids `primeira-rodada` e `segunda-rodada`), e por isso cobrem as duas rodadas com as mesmas regras; `test_segunda_rodada_nao_repete_a_primeira` confere que nenhuma pergunta da segunda rodada é igual, depois de `normalize_text`, a uma da primeira, e a falha mostra só a contagem.

**`test_migration_0002.py`:** `test_zera_so_os_vetores_dos_itens`, parametrizado com `upgrade` e `downgrade` (com o `op` da migration substituído, o único SQL emitido é `UPDATE faq_item SET embedding = NULL`), e `test_revisao_segue_0001` (`revision == "0002"` e `down_revision == "0001"`).

**`test_openai_embeddings_stub.py`:** `test_responde_vetor_deterministico_1536`, `test_log_registra_input_como_lista`, `test_fail_from_call_com_status_e_codigo`, `test_fail_disconnect_fecha_conexao`.

**Cenários ponta a ponta (orientação):** com o Docker Compose de pé e o dublê no lugar da OpenAI, a primeira pergunta depois de zerar os vetores grava os 50 vetores numa única requisição de itens; com o dublê falhando, o chat responde pelo fuzzy de fallback sem 500. A suíte Playwright atual roda com `SIMILARITY_BACKEND=fuzzy` (`.env.example`) e não muda.
