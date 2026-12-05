# Implementation Plan: Busca semântica na demo

**Prerequisites:**
- Python 3.11 com as dependências de `backend/requirements.txt` (nenhuma dependência nova; o SDK `openai==1.58.1` já lê `OPENAI_BASE_URL`).
- PostgreSQL 16 com pgvector, migrado (`alembic upgrade head`) e com o seed de 50 itens, para rodar o backend e os comandos localmente (serviço `postgres` do Docker Compose).
- Variáveis: `SIMILARITY_BACKEND`, `SIMILARITY_THRESHOLD`, `FALLBACK_SIMILARITY_THRESHOLD` (nova, padrão `0.72`), `OPENAI_API_KEY`, `OPENAI_MODEL`; `OPENAI_BASE_URL` apontando para o dublê local sempre que a API real não deve ser chamada.
- Para a Stage 4: uma chave da OpenAI fornecida pelo dono do projeto (a medição é paga, abaixo de US$ 0,001 por rodada) e a stack local com o seed.
- O conjunto inédito precisa entrar num commit anterior a qualquer medição dele: a Stage 3 versiona o arquivo sem rodá-lo, e só a Stage 4 mede.

### Stage 1: Configuração, cliente e gerador em lote

**1. Limiar do fallback na configuração** - Acrescentar o limiar próprio do fuzzy de fallback às configurações do backend, com o padrão definido no PRD. Ver spec, decisão D6 e seção 4.

**2. Cliente OpenAI e fábrica do gerador** - Criar nas dependências compartilhadas da API a fábrica do cliente OpenAI (uma instância por processo, com timeout curto e sem novas tentativas) e a fábrica do gerador em lote, que F02 e F07 vão reaproveitar. Ver spec, decisão D3 e seção 5.4.

**3. Gerador de embeddings em lote** - Implementar o serviço que recebe textos normalizados, envia lotes consecutivos de até 100 textos por chamada e entrega cada lote assim que ele volta, com uma forma agregada para quem quer tudo de uma vez. Ver spec, decisões D1 e D2 e seção 5.4.

**4. Gravação de vetores por lote** - Substituir a gravação única de vetores no repositório de FAQ por uma gravação por lote que atualiza por identificador e confirma a transação a cada lote, sem falhar quando um item sumiu no meio. Ver spec, decisão D4 e seção 6.1.

### Stage 2: Busca semântica e fallback

**5. Geração pendente em lote na busca** - Fazer a busca semântica (e a híbrida, que reaproveita o mesmo passo) gerar os itens sem vetor pelo gerador, em ordem de identificador, gravando e atribuindo cada lote antes do próximo, e gerar o vetor da pergunta pelo mesmo gerador. Ver spec, seção 2 (fluxo) e decisões D2, D4 e D5.

**6. Limiares e montagem dos backends** - Passar o limiar ao serviço léxico pelo construtor e ajustar a montagem dos backends para que o fuzzy puro use o limiar principal, o fuzzy de fallback use o limiar novo e a chave vazia leve direto ao fallback, sem cliente OpenAI. Ver spec, decisões D6 e D7 e a tabela de comportamento da seção 5.1.

**7. Aviso de inicialização com chave vazia** - Registrar na subida do backend o aviso do PRD quando a busca configurada depende da OpenAI e a chave está vazia. Ver spec, decisão D7.

**8. Dublê local da API de embeddings** - Criar o servidor local que imita o endpoint de embeddings, com vetores determinísticos, log de requisições e falhas programáveis, para exercitar o comportamento sem custo e sem chamar a API real. Ver spec, decisão D8 e seção 5.5.

### Stage 3: Conjuntos de avaliação, comandos e documentação

**9. Casos de 04/12 versionados** - Versionar os 9 casos do teste de 04/12 no formato do gabarito atual. Ver spec, decisão D10 e seção 6.2.

**10. Conjunto de avaliação inédito** - Escrever e versionar as 20 paráfrases e as 10 perguntas fora da base seguindo as regras de quantidade, categoria e originalidade, sem rodá-las contra a busca semântica antes do commit. Ver spec, decisão D13 e seção 6.2.

**11. Comando de pré-geração** - Criar o comando que gera, pelo gerador em lote, os vetores de todos os itens ativos que ainda não têm, com as mensagens e os códigos de saída do PRD. Ver spec, decisão D9 e seção 5.2.

**12. Script de avaliação com dataset escolhido** - Acrescentar ao script de avaliação a escolha do arquivo de casos, o cabeçalho que identifica o dataset e a contagem de respostas com item errado por tipo. Ver spec, decisões D11 e D12 e seção 5.3.

**13. Documentação** - Registrar a variável nova na tabela do README e no `.env.example`, documentar o comando de pré-geração junto de migrations e seed na seção de deploy e atualizar as convenções de arquitetura sobre a gravação de vetores. Ver spec, seção 4 (Documentação e configuração).

### Stage 4: Medição e registro (owner)

**14. Rodadas com a OpenAI real** - Com a chave fornecida pelo dono do projeto e a stack local com o seed, rodar o gabarito atual e o conjunto inédito com a busca semântica e anexar a saída bruta das duas rodadas ao arquivo de saídas da avaliação, num commit posterior ao do conjunto inédito. Se uma meta não for atingida, diagnosticar e documentar cada falha sem ajustar limiar, seed ou parâmetro. Ver spec, Assumptions 13 e 14.
