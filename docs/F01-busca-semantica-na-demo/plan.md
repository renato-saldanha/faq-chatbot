# Implementation Plan: Busca semântica na demo

**Prerequisites:**
- Python 3.11 com as dependências de `backend/requirements.txt` (nenhuma dependência nova; o SDK `openai==1.58.1` já lê `OPENAI_BASE_URL` e já tem `chat.completions`).
- PostgreSQL 16 com pgvector, migrado (`alembic upgrade head`) e com o seed de 50 itens e 250 paráfrases, para rodar o backend e os comandos localmente (serviço `postgres` do Docker Compose).
- Variáveis: `SIMILARITY_BACKEND`, `SIMILARITY_THRESHOLD`, `FALLBACK_SIMILARITY_THRESHOLD` (padrão `0.72`), `DIRECT_ANSWER_THRESHOLD` (nova, padrão `0.70`), `VERIFICATION_MODEL` (nova, padrão `gpt-4.1-mini`), `OPENAI_API_KEY`, `OPENAI_MODEL`; `OPENAI_BASE_URL` apontando para o dublê local sempre que a API real não deve ser chamada.
- Para a Stage 9: uma chave da OpenAI fornecida pelo dono do projeto, com acesso ao modelo de embeddings e ao modelo da confirmação (a medição é paga), e a stack local com o seed.
- Cada conjunto inédito entra num commit anterior a qualquer medição dele. Os da primeira e da segunda rodadas já foram medidos e gastos; o da terceira rodada é escrito e revisado por agentes de contexto novo na Stage 7, e só a Stage 9 o mede. Quem implementa as Stages 5 e 6 não lê as perguntas dele.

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

**10. Conjunto de avaliação inédito** - Primeira rodada, já medida e gasta: escrever e versionar as 20 paráfrases e as 10 perguntas fora da base seguindo as regras de quantidade, categoria e originalidade, sem rodá-las contra a busca semântica antes do commit. Ver spec, decisão D13 e seção 6.2.

**11. Comando de pré-geração** - Criar o comando que gera, pelo gerador em lote, os vetores de todos os itens ativos que ainda não têm, com as mensagens e os códigos de saída do PRD. Ver spec, decisão D9 e seção 5.2.

**12. Script de avaliação com dataset escolhido** - Acrescentar ao script de avaliação a escolha do arquivo de casos, o cabeçalho que identifica o dataset e a contagem de respostas com item errado por tipo. Ver spec, decisões D11 e D12 e seção 5.3.

**13. Documentação** - Registrar a variável nova na tabela do README e no `.env.example`, documentar o comando de pré-geração junto de migrations e seed na seção de deploy e atualizar as convenções de arquitetura sobre a gravação de vetores. Ver spec, seção 4 (Documentação e configuração).

### Stage 4: Vetor de pergunta e resposta

**14. Texto do vetor do item** - Criar a função única que monta o texto do vetor de um item (a pergunta seguida da resposta, normalizadas) e usá-la na geração pendente da busca e no comando de pré-geração; a pergunta do visitante continua indo sozinha ao gerador. Ver spec, decisão D14.

**15. Invalidação na edição** - Fazer a edição de um item zerar o vetor também quando a resposta muda, como já acontece com a pergunta, sem tocar no vetor quando só a categoria ou o estado ativo mudam. Ver spec, decisão D15.

**16. Migration dos vetores antigos** - Criar a migration de dados que zera os vetores já gravados, que vieram só da pergunta, na subida e na descida. Ver spec, decisão D16 e seção 6.1.

**17. Preparador de estado e conjunto da segunda rodada** - Gravar no estado com vetores o vetor do texto novo, acrescentar o estado do banco na revisão anterior com vetores e cobrir o arquivo da segunda rodada (já versionado) pelas regras de quantidade, categoria e originalidade, inclusive contra a primeira rodada. Ver spec, decisão D13 e seções 4 e 6.2.

**18. Documentação** - Descrever nas convenções de arquitetura o texto do vetor do item e a invalidação, e avisar na seção de deploy do README que a migration zera os vetores e que a pré-geração roda depois dela. Ver spec, seção 4.

### Stage 5: Paráfrases por item

**19. Tabela das paráfrases** - Criar o modelo e a migration de esquema da tabela de paráfrases, ligada ao item com exclusão em cascata, sem relação no ORM. Ver spec, decisão D17 e seção 6.1.

**20. Paráfrases no seed** - Versionar no seed as 5 paráfrases de cada um dos 50 itens e fazer o seed criá-las numa base vazia e acrescentá-las, numa base já populada, aos itens iguais aos do seed que ainda não têm nenhuma. Ver spec, decisões D18 e D19 e seção 5.9.

**21. Repositório das paráfrases** - Acrescentar ao repositório de FAQ a listagem das paráfrases sem vetor, a contagem das que têm vetor e a gravação por lote, e fazer a edição apagar as paráfrases do item quando a pergunta ou a resposta muda. Ver spec, decisão D21 e seções 5.6 e 5.7.

**22. Geração pendente com paráfrases** - Fazer a geração pendente da busca semântica e o comando de pré-geração enviarem, depois dos itens, as paráfrases sem vetor nos mesmos lotes, gravando cada parte na sua tabela; a busca híbrida continua gerando só os itens. Ver spec, decisão D20 e seção 5.2.

**23. Busca pelo maior cosseno** - Fazer a busca semântica escolher o item pela menor distância entre a pergunta e os vetores do item e das paráfrases dele, num único cálculo no Postgres. Ver spec, decisão D22 e seção 6.1.

**24. Preparador de estado com paráfrases** - Incluir as paráfrases e seus vetores do dublê nos estados do seed e acrescentar os estados de base vazia e de base populada sem paráfrases. Ver spec, decisão D29.

### Stage 6: Confirmação na faixa intermediária

**25. Configuração da confirmação** - Acrescentar às configurações do backend o limiar da resposta direta e o modelo da confirmação, com os padrões do PRD. Ver spec, decisão D25.

**26. Componente de confirmação** - Criar o componente único que pergunta ao modelo de linguagem se a resposta do item cobre a pergunta, com timeout curto, sem novas tentativas, só `SIM` contando como confirmação e falha registrada pelo tipo e pelo status, sem a mensagem da API. Ver spec, decisão D24 e seção 5.8.

**27. Camada de confirmação na busca** - Envolver a busca semântica e a híbrida numa camada que responde direto a partir do limiar da resposta direta e, na faixa intermediária, só com a confirmação, dentro do fallback léxico; ajustar a montagem dos backends. Ver spec, decisão D23 e a tabela de comportamento da seção 5.1.

**28. Dublê da confirmação** - Acrescentar ao dublê local o endpoint de confirmação, com resposta, falha e espera programáveis, os cossenos programados para os cenários da faixa e a separação das linhas do log por endpoint. Ver spec, decisão D26 e seção 5.5.

### Stage 7: Conjuntos e documentação

**29. Conjunto de calibração** - Versionar o conjunto de calibração do experimento e cobri-lo pelas regras de formato e de originalidade. Ver spec, decisão D27 e seção 6.2.

**30. Conjunto inédito da terceira rodada** - Pedir a um agente de contexto novo, sem acesso às paráfrases, à calibração nem às rodadas anteriores, que escreva o conjunto; pedir a um segundo agente de contexto novo que confira cada rótulo e devolver os reprovados ao primeiro até a aprovação dos 30; versionar o conjunto e o registro da revisão juntos, sem ler as perguntas, e cobrir o arquivo pelas regras de D13 com testes que mostram só contagens. Ver spec, decisões D13 e D28 e seção 6.2.

**31. Documentação** - Registrar as duas variáveis novas na tabela do README e no `.env.example`, descrever na seção de deploy a ordem das migrations, do seed (que completa as paráfrases) e da pré-geração, e atualizar as convenções de arquitetura sobre as paráfrases e a confirmação. Ver spec, seção 4 (Documentação e configuração).

### Stage 8: Posição do item certo na avaliação

**32. Ranking nos serviços de similaridade** - Acrescentar a todos os serviços de busca um ranking dos itens ativos de maior score, sem limiar, com a camada de confirmação repassando ao primário sem consultar o modelo e o fallback léxico respondendo pelo ranking do fuzzy quando a OpenAI falha; a busca do chat não muda. É zona vermelha (busca e fallback). Ver spec, decisão D30 e seção 2.

**33. Ranking do embedding no repositório** - Acrescentar ao repositório de FAQ a consulta que devolve os itens de menor distância, cada um pela menor distância entre o vetor dele e os das paráfrases, sem tocar na consulta do chat. Ver spec, decisão D31 e seção 6.1.

**34. Posição e Hit@k na avaliação** - Fazer o script de avaliação pedir o ranking de cada caso depois da resposta, mostrar a posição do item esperado e imprimir o Hit@1 e o Hit@5 no fim; versionar os dois arquivos de casos dos itens de posição e descrever a saída nova no README e o ranking nas convenções de arquitetura. Ver spec, decisões D32 e D33 e seções 4, 5.3 e 6.2.

### Stage 9: Medição e demo publicada (owner)

**35. Rodadas com a OpenAI real** - Com a chave fornecida pelo dono do projeto e a stack local com o seed, rodar o gabarito atual e o conjunto da terceira rodada com a busca semântica e a confirmação, e anexar a saída bruta das duas rodadas ao arquivo de saídas da avaliação, num commit posterior ao do conjunto da terceira rodada; a saída já traz a posição do item certo e o Hit@k de cada rodada. Se uma meta não for atingida, diagnosticar e documentar cada falha sem ajustar limiar, seed, prompt ou parâmetro. Ver spec, Assumptions 13, 14 e 33.

**36. Demo publicada** - Só com as metas da etapa 35 atingidas: aplicar as migrations no banco da demo, rodar o seed para completar as paráfrases e conferir no próprio banco que os vetores ficaram nulos e que as paráfrases existem, configurar as variáveis da busca semântica no projeto do backend na Vercel, publicar e medir no navegador a primeira consulta depois de zerar os vetores. Ver spec, Assumptions 14, 17, 18, 22 e 32.
