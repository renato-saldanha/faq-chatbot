# FAQ Chatbot — Demo pública com busca semântica e uso controlado

## 1. Executive Summary

Este PRD trata da demo pública do FAQ Chatbot, publicada na Vercel (frontend em `faq-chatbot-psi.vercel.app`, backend em `faq-chatbot-api.vercel.app`, banco Neon com pgvector). A demo hoje roda a busca léxica (`fuzzy`) e não reconhece perguntas parafraseadas. No teste de 04/12, acertou 0 de 5 paráfrases, embora o README prometa que o chatbot "entende paráfrases e erros de digitação". Esta versão liga a busca semântica (`embedding`, OpenAI `text-embedding-3-small`) na demo e acrescenta as proteções que uma IA paga exposta ao público exige.

O público é quem avalia o projeto: recrutadores e avaliadores técnicos que abrem o link do README e testam algumas perguntas em poucos minutos. Também é o dono do projeto, que paga a API, mantém a demo no ar e precisa provar que ela funciona. O valor central é que a demo cumpra o que o README promete: responder paráfrases corretamente, nunca responder com o item errado e fazer isso com custo previsível e limitado.

Em alto nível:
- **Busca:** cada pergunta é comparada aos 50 itens da base e às paráfrases cadastradas de cada um, por similaridade de embeddings calculada no Postgres. Quando o score fica numa faixa intermediária, um modelo de linguagem confirma se a resposta do item cobre a pergunta antes de o chat responder. Se a OpenAI falhar na busca, ela cai para a léxica, com um limiar mais rigoroso.
- **Sessões e limites por IP:** cada carregamento da página abre uma sessão. Cada IP tem direito a 2 sessões, com 10 perguntas cada e no máximo 3 por minuto.
- **Entradas inválidas:** entradas abusivas (só emojis, texto sem sentido, repetição) são barradas antes de chegar à OpenAI. Na 3ª, o IP fica bloqueado por 7 dias.
- **Base protegida:** a base de FAQ é restaurada automaticamente uma vez por dia.
- **Prova no ar:** um script com token de isenção testa a demo publicada contra um conjunto de perguntas inédito.

## 2. Problem and Opportunity

### The Problem

**A demo quebra a promessa principal do produto**
- No teste de 04/12 contra a demo publicada, 0 de 5 paráfrases foram resolvidas. Duas receberam a resposta de outro item ("Quero encerrar meu cadastro, como faço?" recebeu, com score 0,659, um item sobre verificação de identidade; "Quanto tempo demora pra chegar meu produto?" recebeu, com score 0,6875, a confirmação do Pix). As outras três caíram em "não encontrei".
- A linha 26 do README promete o contrário ("Entende paráfrases e erros de digitação"). A própria tabela do README mostra o `fuzzy` com 0% de acerto em paráfrases e o `embedding` com 100%.
- Uma resposta errada dada com confiança é pior que "não encontrei": o avaliador sai com a impressão de que o chatbot inventa.

**O resultado de 100% do embedding não tem prova de generalização**
- Os 100% (21/21) saíram depois de calibrar o limiar (de 0,60 para 0,55) e reescrever um item do seed com base nos mesmos 21 casos do gabarito.
- O gabarito tem só 1 pergunta fora da base. O teto de score de cerca de 0,30 para perguntas fora da base veio desse caso e de testes avulsos.
- Não existe um conjunto de perguntas separado, nunca usado na calibração, para confirmar o desempenho.

**Ligar a IA paga sem proteção expõe custo e disponibilidade**
- A primeira consulta gera os embeddings dos 50 itens um por vez e só grava no fim. Na avaliação local, isso levou 18,2 s. Se a função serverless for interrompida no meio, nada é gravado e a próxima consulta recomeça do zero.
- O limiar é um só para todos os backends. Se a OpenAI falhar com `embedding` ligado, o fallback léxico usa 0,55, e esse valor dava resposta errada no `fuzzy`.
- O chat aceita até 1.000 caracteres. No pior caso medido (ideogramas aleatórios), uma pergunta tem 2.325 tokens.
- O limite atual de 10 perguntas por minuto fica na memória de cada instância. Na Vercel, ele não vale entre instâncias.
- O crédito da OpenAI (US$ 5) é compartilhado com outro projeto do dono.

**Qualquer visitante pode desfigurar a demo**
- No modo demonstração, o e-mail e o código de acesso do painel vêm preenchidos, então qualquer pessoa cria, edita e exclui itens de FAQ e cria categorias.
- O cadastro não limita o tamanho da pergunta nem da resposta, e o número de itens não tem teto.
- Com o embedding ligado, cada item novo ou editado vira uma chamada à OpenAI dentro da próxima consulta do chat. Apagar os itens desliga a demo de paráfrases até alguém restaurar a base à mão.

**Débito técnico acumulado**
- O `next` 16.4.3 tinha 7 alertas de segurança moderados em 27/11, corrigidos na 16.4.6.
- O `zod` está no `package.json` sem ser importado e tinha 1 alerta alto.
- O cache de embedding por hash, previsto no plano original, não foi implementado.

### The Opportunity

- **Promessa quebrada → busca semântica confiável na demo.** O embedding liga com limiar próprio para o fallback (0,72, entre o maior score de resposta errada medido, 0,6875, e o menor score de acerto por erro de digitação, 0,76). Os embeddings passam a ser gerados em lote e gravados a cada lote. O diferencial está em medir: o resultado é confirmado num conjunto de 30 perguntas inéditas antes de ir ao README.
- **Calibração viciada → conjunto inédito e teste no ar.** Um conjunto de 20 paráfrases e 10 perguntas fora da base é versionado antes da primeira medição e nunca é usado para ajustar parâmetros. Um script com token de isenção roda esse conjunto contra a demo publicada.
- **Custo exposto → sessões, limites por IP e entradas inválidas barradas antes da API.** O pior caso por IP passa a ser 20 perguntas por ciclo de 7 dias, ou US$ 0,0009 no pior caso de tokens. Lixo, emojis e repetição não geram chamada à OpenAI. A chave da demo tem teto mensal fixo de US$ 1, configurado na OpenAI.
- **Demo desfigurável → restauração diária e limites no cadastro.** Uma rotina agendada devolve a base aos 50 itens e 6 categorias originais todos os dias. O cadastro ganha limites de tamanho e de quantidade.
- **Débito técnico → dependências atualizadas e cache.** O `next` sobe para a 16.4.6 e o `zod` sai. O cache por hash evita chamar a OpenAI para textos já vistos.

## 3. Target Audience

### Primary Users

**Avaliador da demo**
- Recrutador ou gestor que abre o link do README ou do portfólio e testa de 3 a 10 perguntas, quase sempre numa única visita.
- Testa justamente o que o README sugere: paráfrases, erros de digitação e uma pergunta fora da base.
- Não lê a documentação técnica. Julga o projeto pelo que vê na tela em poucos minutos e não volta se a primeira impressão for ruim.

**Avaliador técnico**
- Desenvolvedor ou tech lead que lê o README, o código e as tabelas de avaliação, e pode rodar o projeto localmente com Docker.
- Quer ver decisões justificadas por medição, não por afirmação, e desconfia de 100% de acerto obtido no próprio conjunto de calibração.
- Verifica se a demo publicada se comporta como o README descreve.

**Dono do projeto**
- Mantém a demo no ar, paga a API da OpenAI e quer custo previsível, com teto conhecido.
- Precisa provar, depois de cada deploy, que a demo resolve paráfrases, sem gastar a própria cota de testes nem sujar as métricas.
- Acompanha no painel se há abuso (tentativas inválidas, IPs bloqueados) e quer ser contatado por quem gostou da demo.

### Behavioral Profile

- **Tempo curto:** a interação com a demo dura minutos. O primeiro contato decide a impressão.
- **Formato:** perguntas em português do Brasil, curtas (a média das perguntas de teste é de 9,8 tokens), escritas com as próprias palavras e não com o texto cadastrado.
- **Dispositivos:** acesso por navegador, no desktop ou no celular, sem cadastro nem login no chat.
- **Expectativa de honestidade:** preferem "não encontrei" a uma resposta errada, e esperam que a documentação corresponda ao comportamento real.

## 4. Objectives

### Product Objectives

1. **Resolver** paráfrases na demo publicada, no nível medido no ambiente local.
2. **Eliminar** respostas erradas para perguntas fora da base e durante falhas da OpenAI.
3. **Limitar** o custo da OpenAI na demo a um teto conhecido, por IP e por mês.
4. **Manter** a base de FAQ da demo íntegra sem intervenção manual.
5. **Zerar** os alertas de segurança altos e críticos do frontend.

### Success Metrics

| Objetivo | Métrica | Condição de medição |
|---|---|---|
| Resolver paráfrases | 5 de 5 paráfrases do teste de 04/12 corretas; pelo menos 16 de 20 (80%) paráfrases do conjunto inédito corretas; gabarito original mantido em 21 de 21 | Script de teste no ar (F05), executado contra a demo publicada depois do deploy, com o token de isenção |
| Eliminar respostas erradas | 0 de 10 perguntas fora da base do conjunto inédito recebem resposta; no máximo 1 de 20 paráfrases recebe um item errado; com a OpenAI indisponível, 0 respostas erradas nos 9 casos de 04/12 | Script de teste no ar para os dois primeiros; teste automatizado com falha simulada da OpenAI para o terceiro |
| Limitar o custo | No máximo 20 perguntas respondidas por IP por ciclo de 7 dias; 0 chamadas à OpenAI para entradas inválidas; gasto mensal da chave da demo de até US$ 1 | Testes automatizados de limites e de entradas inválidas; painel de uso da chave na OpenAI, conferido no fim de cada mês |
| Manter a base íntegra | A base volta a 50 itens em 6 categorias em até 24 h depois de qualquer alteração | Logs da rotina agendada na Vercel em 2 dias seguidos, após uma alteração feita de propósito pelo painel |
| Zerar alertas | 0 alertas altos ou críticos no `npm audit` do frontend; CI verde nos 3 jobs | `npm audit` e GitHub Actions na branch da mudança |

## 5. User Stories

### F01. Busca semântica na demo
- Como avaliador da demo, quero perguntar "Vocês aceitam boleto?" e receber a resposta sobre formas de pagamento, para ver que o chatbot entende o sentido, e não só as palavras.
- Como avaliador da demo, quero descrever minha situação numa mensagem longa, como "Meu filho mexeu no celular e agora o app abre e fecha na hora, o que eu faço?", e receber a resposta do item certo.
- Como avaliador da demo, quero receber "não encontrei" para uma pergunta fora da base, como "Vocês vendem carros usados?", em vez da resposta de outro item.
- Como avaliador da demo, quero que a primeira pergunta depois de um deploy seja respondida em poucos segundos, sem erro de tempo esgotado.
- Como dono do projeto, quero que, se a OpenAI falhar, o chat continue respondendo pela busca léxica sem dar respostas erradas, para que a demo não quebre nem engane.
- Como dono do projeto, quero gerar os embeddings da base com um comando antes de abrir a demo, para que nenhum visitante pague o custo da primeira consulta.
- Como avaliador técnico, quero ver o resultado do embedding num conjunto de perguntas que não foi usado na calibração, para confiar que o desempenho generaliza.
- Como dono do projeto, quero ver no relatório da avaliação em que posição do ranking o item certo ficou (Hit@1 e Hit@5), para separar "a busca não achou o item" de "achou, mas o limiar ou a confirmação cortou" antes de mexer em qualquer parâmetro.

### F02. Cache de embedding por hash
- Como sistema, quero reaproveitar o embedding de um texto já calculado, para não chamar a OpenAI de novo quando outro visitante fizer a mesma pergunta.
- Como dono do projeto, quero que o cache tenha tamanho máximo, para que ele não ocupe o armazenamento gratuito do banco.

### F03. Sessões e limites de uso por IP
- Como avaliador da demo, quero abrir o chat e começar a perguntar sem cadastro nem login.
- Como avaliador da demo, quero ver quantas perguntas ainda tenho nesta conversa, para dosar o que testar.
- Como avaliador da demo, quero receber uma mensagem clara quando atingir o limite de perguntas da conversa, dizendo como continuar.
- Como avaliador da demo bloqueado, quero ver uma mensagem amigável com o e-mail de contato do autor, para continuar a conversa por outro canal.
- Como dono do projeto, quero que cada IP tenha no máximo 2 sessões por ciclo e que a 3ª tentativa bloqueie o IP por 7 dias, para que ninguém consuma minha cota recarregando a página.
- Como dono do projeto, quero que os limites valham entre todas as instâncias da Vercel, para que não dê para driblá-los.
- Como dono do projeto, quero que o IP dos visitantes nunca seja gravado em texto puro, para não guardar dado pessoal sem necessidade.

### F04. Detecção de entradas inválidas
- Como sistema, quero recusar mensagens só com emojis ou símbolos sem chamar a OpenAI, para não gastar tokens com lixo.
- Como sistema, quero recusar uma mensagem idêntica à anterior da mesma sessão, para impedir insistência automatizada.
- Como sistema, quero recusar texto sem nenhuma palavra reconhecível, como "asudhasudhas", sem chamar a OpenAI.
- Como avaliador da demo, quero que uma pergunta legítima fora da base, como "Qual a previsão do tempo amanhã em Marte?", não seja tratada como inválida.
- Como dono do projeto, quero que a 3ª entrada inválida de uma sessão bloqueie o IP por 7 dias.

### F05. Verificação da demo no ar e documentação
- Como dono do projeto, quero rodar um único comando que testa a demo publicada com os 9 casos de 04/12 e o conjunto inédito e diz se ela foi aprovada, para validar cada deploy.
- Como dono do projeto, quero que meus testes não esbarrem nos limites da demo nem apareçam nas métricas.
- Como avaliador técnico, quero que o README descreva a demo como ela de fato funciona, com os resultados medidos no conjunto inédito.

### F06. Painel de abuso
- Como dono do projeto, quero ver no painel quantas tentativas inválidas houve e quantos IPs foram bloqueados no período filtrado, para saber se a demo está sendo abusada.
- Como dono do projeto, quero que lixo e repetição não apareçam na lista de "Perguntas sem resposta", para que ela continue mostrando só as lacunas reais da base.

### F07. Proteção da base de FAQ na demo
- Como dono do projeto, quero que a base volte aos 50 itens e 6 categorias originais uma vez por dia, para que um visitante não deixe a demo quebrada.
- Como visitante do painel em modo demonstração, quero ser avisado de que minhas alterações serão desfeitas, para não estranhar quando elas sumirem.
- Como dono do projeto, quero que o cadastro recuse perguntas e respostas grandes demais e pare em 100 itens na demo, para limitar o custo de embeddings entre as restaurações.
- Como sistema, quero gerar o embedding de um item no momento em que ele é salvo, e não durante a consulta de um visitante.

### F08. Atualização de dependências do frontend
- Como dono do projeto, quero o `next` na versão que corrige os alertas conhecidos e sem dependências não usadas, para que o `npm audit` fique limpo.

## 6. Functionalities

### F01. Busca semântica na demo

**Provides:**
- Gerador de embeddings em lote: recebe uma lista de textos normalizados e devolve um vetor de 1.536 dimensões por texto, junto com o nome do modelo usado (used by F02, F07)
- Conjunto de avaliação inédito: perguntas, item esperado (pergunta cadastrada, ou nenhum) e tipo do caso (`parafrase` ou `sem_match`) (used by F05)

**Capabilities:**
- **Configuração da demo:** `SIMILARITY_BACKEND=embedding`, `SIMILARITY_THRESHOLD=0.55`, modelo `text-embedding-3-small` (sem troca de modelo nem de dimensão do vetor).
- **Texto do vetor do item:** o embedding de cada item vem do texto normalizado da pergunta seguida da resposta. O embedding da pergunta do visitante continua vindo só dela. Mudar a pergunta ou a resposta de um item invalida o vetor dele.
  - Motivo: na primeira rodada do conjunto inédito, com o vetor só da pergunta, o item certo ficou em 1º ou 2º lugar nas 7 falhas, e as paráfrases que falharam usavam palavras que a pergunta do item não tem (diagnóstico em `docs/similarity_eval_output.txt`).
- **Paráfrases por item:**
  - Cada um dos 50 itens do seed tem 5 paráfrases versionadas no seed (`backend/scripts/seed_faq.py`): 2 reformulações curtas com o vocabulário dos clientes e 3 mensagens longas que descrevem uma situação. Cada paráfrase tem o próprio embedding, gerado do texto normalizado dela pelo gerador em lote.
  - O score de um item é o maior cosseno entre a pergunta do visitante e os vetores do item: o de pergunta e resposta e os das paráfrases dele. A comparação continua no Postgres.
  - Só os itens do seed têm paráfrases. Um item criado no painel é buscado só pelo vetor de pergunta e resposta.
  - Mudar a pergunta ou a resposta de um item apaga as paráfrases dele, que descreviam o texto antigo, e excluir o item também as apaga. Mudar só a categoria ou o estado ativo as mantém. Na demo, a restauração diária de F07 devolve as paráfrases do seed.
  - Vale para `SIMILARITY_BACKEND=embedding`. O `hybrid` e o `fuzzy` não usam as paráfrases.
  - Motivo: na segunda rodada, o item certo ficou em 1º, com score abaixo do limiar, em 6 das 8 paráfrases sem resposta, e as mensagens longas tiveram scores baixos para todos os itens (diagnóstico em `docs/similarity_eval_output.txt`). No conjunto de calibração, as paráfrases levaram o item certo ao 1º lugar em 47 de 48 casos, contra 39 de 48 sem elas.
- **Confirmação na faixa intermediária:**
  - Com o score do 1º item de pelo menos `SIMILARITY_THRESHOLD` (0,55) e abaixo de `DIRECT_ANSWER_THRESHOLD` (nova variável, padrão 0,70), o backend pergunta a um modelo de linguagem se a resposta do item cobre o que o visitante quer saber. O chat responde com o item só se a confirmação vier; sem ela, responde "não encontrei".
  - Com score de 0,70 ou mais, o chat responde direto, sem a confirmação. Abaixo de 0,55, responde "não encontrei" sem chamar o modelo.
  - Modelo: `VERIFICATION_MODEL` (nova variável, padrão `gpt-4.1-mini`), chamado com a mesma chave da OpenAI e temperatura 0. A resposta esperada é `SIM` ou `NAO`; qualquer outra conta como `NAO`.
  - Um único componente faz essa chamada, com timeout curto e sem novas tentativas, como o gerador em lote. A busca, o cache e a restauração continuam usando só embeddings.
  - Motivo: com as paráfrases, as perguntas fora da base do mesmo assunto também sobem de score e se misturam com os acertos (no conjunto de calibração, acertos com mediana 0,76 e perguntas fora da base com máximo de 0,70), e nenhum limiar único separa os dois grupos. Com a confirmação na faixa de 0,55 a 0,70, o conjunto de calibração ficou com 47 de 48 corretas, 1 com item errado e 0 de 16 fora da base com resposta; o gabarito ficou em 21 de 21 e os 9 casos de 04/12, corretos. A confirmação foi chamada em 34% das perguntas do conjunto, com mediana de 571 ms por chamada e cerca de 170 tokens de entrada.
- **Conjunto de calibração:** `backend/scripts/similarity_calibration_dataset.json`, com 48 paráfrases longas (8 por categoria) e 16 perguntas fora da base, no formato do gabarito, escrito por um agente sem acesso às paráfrases dos itens. Serve para escolher limiares e parâmetros e não mede as metas.
- **Limiar próprio do fallback:**
  - Nova variável `FALLBACK_SIMILARITY_THRESHOLD`, com padrão `0.72`. Ela vale só quando o `fuzzy` atua como fallback de `embedding` ou `hybrid`.
  - Com `SIMILARITY_BACKEND=fuzzy`, o `fuzzy` continua usando `SIMILARITY_THRESHOLD`.
  - Justificativa do padrão: no `fuzzy`, o maior score de resposta errada medido é 0,6875, e o menor score de acerto por erro de digitação é 0,76.
- **Geração em lote:**
  - Os itens e as paráfrases sem embedding são enviados à API em lotes de até 100 textos por chamada. Com os 50 itens e as 250 paráfrases do seed, são 300 textos em 3 chamadas.
  - Cada lote é gravado no banco assim que retorna, então uma interrupção preserva os lotes já concluídos.
  - Duas consultas simultâneas que encontrem os mesmos itens pendentes podem gerar o mesmo lote. A segunda gravação sobrescreve com vetores equivalentes, sem erro.
- **Comando de pré-geração:**
  - `python -m scripts.gerar_embeddings` gera os embeddings de todos os itens ativos e das paráfrases deles que não têm vetor, usando o gerador em lote.
  - É idempotente: na segunda execução, gera 0 vetores.
  - Imprime `N embeddings gerados, M já existiam`, contando itens e paráfrases.
- **Conjunto de avaliação inédito:**
  - Primeira rodada: `backend/scripts/similarity_holdout_dataset.json`, medida em 2026-12-05 com o vetor só da pergunta. Resultado: 13 de 20 paráfrases corretas e 4 de 20 com item errado, meta não atingida (registro e diagnóstico em `docs/similarity_eval_output.txt`). O conjunto foi gasto: não volta a ser usado para medir nem para ajustar.
  - Segunda rodada: `backend/scripts/similarity_holdout_v2_dataset.json`, no mesmo formato do gabarito atual, que mede o vetor de pergunta e resposta. Medida em 2026-12-05. Resultado: 6 de 20 paráfrases corretas e 6 de 20 com item errado, meta não atingida; o gabarito ficou em 21 de 21. No mesmo conjunto, o vetor só da pergunta teria 6 de 20 corretas e 7 de 20 com item errado. Quatro casos do conjunto têm um item esperado que não responde a pergunta; lidos com o item certo, o resultado seria 8 de 20 corretas e 4 de 20 com item errado, ainda abaixo da meta (registro e diagnóstico em `docs/similarity_eval_output.txt`). O conjunto foi gasto.
  - Terceira rodada: `backend/scripts/similarity_holdout_v3_dataset.json`, que mede a busca com paráfrases e confirmação. Um agente sem acesso às paráfrases dos itens nem ao conjunto de calibração escreve o conjunto, e outro agente confere se cada item esperado responde a pergunta (o erro de rótulo da segunda rodada). Quem implementa a busca não lê as perguntas antes da medição.
  - Conteúdo de cada rodada: 20 paráfrases (pelo menos 3 por categoria, nas 6 categorias) e 10 perguntas fora da base, sem repetir nenhum dos 21 casos do gabarito, os 9 do teste de 04/12, os casos de uma rodada anterior, os do conjunto de calibração nem as paráfrases dos itens.
  - Cada arquivo é versionado em commit anterior à primeira medição dele. Seus resultados nunca são usados para ajustar limiar, seed ou parâmetro.
  - Se a meta não for atingida, as falhas são diagnosticadas caso a caso e documentadas. Um eventual ajuste exige uma nova rodada inédita.
- **Script de avaliação:**
  - `scripts.eval_similarity` aceita `--dataset <caminho>`. Sem o parâmetro, usa o gabarito atual.
  - Para cada caso com item esperado, o script mostra a posição desse item entre os 5 itens ativos de maior score, sem aplicar o limiar nem a confirmação (`posição 1` a `posição 5`, ou `fora dos 5`), ao lado do resultado que o chat daria. Nos casos `sem_match`, a posição não se aplica.
  - O resumo final traz o Hit@1 e o Hit@5 dos casos com item esperado (por exemplo, `Hit@1: 15/20 · Hit@5: 19/20`). Hit@1 é o item certo em 1º lugar no ranking; Hit@5 é o item certo entre os 5 primeiros.
  - Uso: diagnóstico das falhas. Item certo dentro dos 5 primeiros indica que o limiar ou a confirmação cortou, ou que outro item ficou na frente; item certo fora dos 5 indica que a busca não o achou. O Hit@k não substitui as metas de qualidade abaixo, porque o chat responde um item só, e, no conjunto inédito, não ajusta limiar, seed nem parâmetro.
- **Metas de qualidade:**
  - Conjunto inédito da terceira rodada: pelo menos 16 de 20 paráfrases corretas, no máximo 1 de 20 paráfrases com item errado e 0 de 10 perguntas fora da base com resposta.
  - Gabarito atual: 21 de 21.
- **Metas de latência:**
  - Primeira consulta com os 50 itens pendentes: até 5 s, medidos na demo.
  - Consulta com embeddings prontos: mediana de até 1,5 s, medida pelo script de F05 do lado do cliente, contando a confirmação quando ela ocorre.
- **Chave de API:** a chave da demo é exclusiva, com limite mensal fixo de US$ 1 configurado na OpenAI, e fica na variável `OPENAI_API_KEY` do projeto `faq-chatbot-api`. Ela precisa de acesso ao modelo de embeddings e ao modelo da confirmação.
- **Documentação:** as variáveis novas (`FALLBACK_SIMILARITY_THRESHOLD`, `DIRECT_ANSWER_THRESHOLD` e `VERIFICATION_MODEL`) entram na tabela de variáveis do README.

**Experience:**
1. O avaliador digita "Quanto tempo demora pra chegar meu produto?" e envia.
2. O backend normaliza o texto (minúsculas, sem acentos nem pontuação), gera o embedding da pergunta e calcula o score de cada item ativo: o maior cosseno entre a pergunta e os vetores do item (o de pergunta e resposta e os das paráfrases).
3. Com score de 0,70 ou mais, o chat mostra a resposta do item "Qual o prazo de entrega?" com o rótulo da categoria, como já faz hoje.
4. Com score de 0,55 a 0,70, o backend pergunta ao modelo de linguagem se a resposta do item cobre a pergunta. Com `SIM`, o chat mostra a resposta; com `NAO`, mostra a mensagem de "não encontrei".
5. Com score abaixo de 0,55, o chat mostra a mensagem atual: "Não encontrei uma resposta para sua pergunta. Tente reformular ou entre em contato com o suporte."
6. Se a OpenAI falhar (cota, limite de gasto, chave inválida, timeout), o backend registra um aviso no log e responde pelo `fuzzy` com limiar 0,72. O avaliador recebe a resposta correta, quando a pergunta é quase literal ou tem um erro de digitação leve, ou a mensagem de "não encontrei". Nunca recebe o item errado nem um erro 500.
7. O dono do projeto roda `python -m scripts.gerar_embeddings` depois de um seed ou de uma restauração e vê `300 embeddings gerados, 0 já existiam`.

**Error Handling:**
- **A OpenAI recusa a chamada com erro 429 de limite de gasto** (`api_key_spend_limit_exceeded`): o chat responde pelo fallback `fuzzy` com limiar 0,72, e o log registra `Falha na API OpenAI em find_best_match, usando fallback fuzzy`.
- **A função é interrompida durante a geração em lote:** os lotes já concluídos ficam gravados, e a consulta seguinte gera só os itens e as paráfrases ainda pendentes.
- **A confirmação falha (timeout, cota, limite de gasto, chave sem acesso ao modelo):** a pergunta da faixa intermediária recebe "não encontrei", e o log registra `Falha na confirmação da resposta, respondendo não encontrei` com o tipo e o status do erro, sem a mensagem da API. Perguntas com score de 0,70 ou mais continuam respondidas. A busca não cai para o `fuzzy`, porque os embeddings funcionaram.
- **O modelo da confirmação responde algo diferente de `SIM` ou `NAO`:** conta como `NAO`, e a pergunta recebe "não encontrei".
- **`OPENAI_API_KEY` vazia com `SIMILARITY_BACKEND=embedding`:** o backend sobe e registra na inicialização `OPENAI_API_KEY vazia: o chat vai operar no fallback fuzzy`. Toda consulta usa o fallback.
- **O comando de pré-geração roda sem chave:** termina com código 1 e a mensagem `OPENAI_API_KEY não definida: nada foi gerado`, sem alterar o banco.
- **Erro de rede no meio do comando de pré-geração:** termina com código 1, mantém gravados os lotes concluídos e informa `N gerados antes da falha; rode de novo para concluir`.

### F02. Cache de embedding por hash

**Consumes:**
- F01: gerador de embeddings em lote (textos normalizados, nome do modelo e vetores devolvidos)

**Capabilities:**
- **Chave do cache:** o SHA-256 do texto normalizado, em hexadecimal, mais o nome do modelo. Trocar de modelo não reaproveita vetores antigos.
- **Abrangência:** vale para as perguntas dos visitantes, os textos dos itens de FAQ e as paráfrases dos itens, pois todos passam pelo gerador em lote de F01. A confirmação de F01 não passa pelo cache.
- **Funcionamento:**
  - Antes de chamar a API, o gerador consulta o cache e envia só os textos ausentes.
  - Os vetores recebidos são gravados no cache na mesma operação.
- **Armazenamento:**
  - No Postgres, para valer entre as instâncias da Vercel. Cada entrada guarda o vetor de 1.536 dimensões, a data de criação e a data do último uso.
- **Tamanho máximo:**
  - Até `EMBEDDING_CACHE_MAX_ENTRIES` entradas, padrão 5.000.
  - Ao passar do máximo, as 500 entradas com uso mais antigo são apagadas.
- **Ativação:** fica sempre ativo com `embedding` ou `hybrid`, dentro e fora do modo demonstração.

**Experience:**
1. Um visitante pergunta "Quais formas de pagamento vocês aceitam?". O texto não está no cache: o gerador chama a OpenAI, grava o vetor no cache e a busca segue normalmente.
2. Outro visitante, em outra instância, envia a mesma pergunta com outra pontuação ou sem acento. O texto normalizado é igual, então o vetor vem do cache, sem chamada à OpenAI.
3. O visitante não percebe diferença, a não ser uma resposta potencialmente mais rápida.

**Error Handling:**
- **Falha ao gravar no cache:** a resposta ao visitante segue normalmente com o vetor recém-calculado, e o log registra `Falha ao gravar no cache de embedding`.
- **Falha ao ler o cache:** o gerador trata como ausência, chama a OpenAI e registra um aviso no log.
- **Falha na limpeza das 500 entradas mais antigas:** a resposta não é afetada, e a limpeza é tentada de novo na próxima gravação que ultrapassar o máximo.

### F03. Sessões e limites de uso por IP

**Provides:**
- Sessão de chat: identificador da sessão, hash do IP, número de perguntas respondidas na sessão e texto normalizado da última mensagem enviada (used by F04)
- Operação de bloqueio de IP: bloqueia um hash de IP por `DEMO_BLOCK_DAYS` dias, com o motivo informado, e encerra a sessão atual (used by F04)
- Registros de bloqueio: hash do IP, motivo (`sessoes_esgotadas` ou `entradas_invalidas`), data e hora de início e de fim (used by F06)

**Core Scope:**
- Sessão por carregamento de página, ciclo de 2 sessões, 10 perguntas por sessão, 3 perguntas por minuto, bloqueio de 7 dias, mensagens de limite e de bloqueio, contadores no Postgres e IP gravado só como hash.

**Full Scope additions:**
- Indicador "Perguntas restantes nesta conversa: N" na tela do chat.

**Capabilities:**
- **Ativação:** só com `DEMO_MODE=1`. Fora do modo demonstração, o chat continua com o limite atual de 10 perguntas por minuto por IP e sem sessões.
- **Variáveis e padrões:**
  - `DEMO_SESSIONS_PER_IP=2`, `DEMO_QUESTIONS_PER_SESSION=10`, `DEMO_QUESTIONS_PER_MINUTE=3`;
  - `DEMO_CYCLE_DAYS=7`, `DEMO_BLOCK_DAYS=7`;
  - `DEMO_CONTACT_EMAIL=ranalisesaldanha@gmail.com`;
  - `IP_HASH_SECRET`, obrigatória com `DEMO_MODE=1`.
- **Sessão:**
  - Cada carregamento da página do chat (abrir, recarregar com F5, voltar depois) chama `POST /api/chat/session`, que cria uma sessão com identificador aleatório (UUID v4).
  - A sessão conta no momento em que é criada, mesmo sem nenhuma pergunta.
  - O identificador fica só na memória da página, sem localStorage, sessionStorage nem cookie, então recarregar sempre abre uma sessão nova.
  - A página cria exatamente uma sessão por carregamento, sem duplicar por nova renderização.
  - Duas abas são duas sessões.
- **Ciclo:**
  - O ciclo de um IP começa na primeira sessão criada sem ciclo em aberto e dura `DEMO_CYCLE_DAYS` dias. Nele, o IP pode criar `DEMO_SESSIONS_PER_IP` sessões.
  - Se o ciclo terminar sem bloqueio, a próxima sessão abre um ciclo novo.
- **Bloqueio por sessões esgotadas:**
  - A tentativa de criar uma sessão além do permitido no ciclo bloqueia o IP por `DEMO_BLOCK_DAYS` dias, contados a partir dessa tentativa, com o motivo `sessoes_esgotadas`.
  - Novas tentativas durante o bloqueio não o estendem.
  - Ao fim do bloqueio, a próxima sessão abre um ciclo novo com as 2 sessões.
- **Perguntas por sessão:**
  - Contam as perguntas respondidas e as que recebem "não encontrei".
  - Não contam as entradas inválidas (F04) nem as recusadas pelo limite por minuto.
  - A resposta da 10ª pergunta traz `perguntas_restantes: 0` e `sessao_encerrada: true`. Uma 11ª requisição na mesma sessão recebe 410.
- **Limite por minuto:**
  - No máximo `DEMO_QUESTIONS_PER_MINUTE` mensagens por IP numa janela deslizante de 60 segundos, somando todas as sessões e contando mensagens válidas e inválidas.
  - A mensagem além do limite recebe 429 e não consome pergunta da sessão.
- **Contrato da API (modo demonstração):**
  - `POST /api/chat/session` responde 201 com `{sessao_id, perguntas_restantes: 10}`, ou 403 com `{bloqueado: true, mensagem, contato}`.
  - `POST /api/chat/ask` passa a exigir `sessao_id` e acrescenta `perguntas_restantes` e `sessao_encerrada` à resposta atual.
  - Ordem das verificações em `/ask`:
    1. IP bloqueado → 403.
    2. `sessao_id` ausente, inexistente, de outro IP ou de sessão encerrada → 410.
    3. Limite por minuto → 429.
    4. Entrada inválida → F04.
    5. Busca → resposta.
- **Persistência:**
  - Sessões, ciclos, bloqueios e horários das mensagens por IP ficam no Postgres, numa migration nova, para valer entre instâncias.
  - A criação de sessão e o limite por minuto são atômicos por IP: requisições simultâneas não ultrapassam os limites.
- **Privacidade:**
  - O IP é identificado pelo primeiro endereço do cabeçalho `X-Forwarded-For` recebido pelo backend. Sem esse cabeçalho, vale o endereço da conexão.
  - O banco guarda só `HMAC-SHA256(IP_HASH_SECRET, ip)` em hexadecimal. O IP em texto puro nunca é gravado nem registrado em log.
- **Verificação no deploy:** como o frontend repassa `/api` ao backend por um rewrite do Next, é preciso confirmar na demo publicada que dois IPs diferentes são contados separadamente. Isso está nos critérios de aceite.
- **Mensagens:**
  - O texto da mensagem de bloqueio nunca informa a duração do bloqueio nem quando o acesso volta.
  - A tabela de variáveis do README lista `DEMO_BLOCK_DAYS` e `DEMO_CYCLE_DAYS` sem informar os valores usados na demo.

**Experience:**
1. O avaliador abre a demo. Enquanto a sessão é criada, a área de digitação mostra "Preparando o chat..." e fica desabilitada. Isso leva no máximo 2 s.
2. Com a sessão criada, a área de digitação é liberada, e abaixo dela aparece "Perguntas restantes nesta conversa: 10".
3. A cada pergunta respondida, o contador diminui.
4. Se o avaliador enviar a 4ª mensagem em menos de 60 segundos, a bolha da pergunta mostra "Você está perguntando rápido demais. Aguarde alguns segundos e tente de novo." Essa mensagem não consome pergunta.
5. Na resposta da 10ª pergunta:
   - Se o IP ainda tem sessão no ciclo, o chat mostra "Você chegou ao limite de 10 perguntas desta conversa. Recarregue a página para começar uma nova." e desabilita a digitação.
   - Se era a última sessão do ciclo, mostra "Você chegou ao limite de perguntas desta demonstração. Para continuar a conversa ou saber mais sobre o projeto, escreva para ranalisesaldanha@gmail.com." (o e-mail como link `mailto:`) e desabilita a digitação.
6. Se o avaliador recarregar a página depois de esgotar as sessões, a criação da sessão recebe 403. No lugar da área de digitação aparece um cartão com a mensagem: "Obrigado por testar o chatbot! O acesso a esta demonstração está pausado para o seu endereço. Para continuar a conversa ou saber mais sobre o projeto, escreva para ranalisesaldanha@gmail.com." O e-mail aparece como link `mailto:`, vindo de `DEMO_CONTACT_EMAIL`.
7. Fora do modo demonstração, a tela do chat fica como hoje: sem contador e sem criação de sessão.

**Error Handling:**
- **Banco indisponível ao criar a sessão:** responde 503, nenhuma sessão é contada e a tela mostra "O chat está indisponível no momento. Tente novamente em alguns minutos."
- **`sessao_id` inexistente, forjado ou criado por outro IP:** responde 410, e a tela mostra "Sua conversa expirou. Recarregue a página para começar uma nova."
- **Três criações de sessão simultâneas do mesmo IP com ciclo zerado:** exatamente 2 são criadas, e a 3ª bloqueia o IP com o motivo `sessoes_esgotadas`.
- **`DEMO_MODE=1` sem `IP_HASH_SECRET`:** o backend se recusa a subir e registra `IP_HASH_SECRET é obrigatório com DEMO_MODE=1`.
- **Quatro perguntas simultâneas do mesmo IP:** no máximo 3 são aceitas, e as demais recebem 429.

### F04. Detecção de entradas inválidas

**Consumes:**
- F03: sessão de chat (identificador da sessão, hash do IP, texto normalizado da última mensagem enviada)
- F03: operação de bloqueio de IP (bloqueio por `DEMO_BLOCK_DAYS` dias, com motivo, encerrando a sessão)

**Provides:**
- Registros de tentativas inválidas: data e hora, tipo (`vazia`, `repetida` ou `sem_sentido`), hash do IP e identificador da sessão (used by F06)

**Capabilities:**
- **Ativação:** só com `DEMO_MODE=1`. Fora dele, o comportamento atual se mantém.
- **Momento da classificação:** acontece depois do limite por minuto (F03) e antes de qualquer chamada à OpenAI ou ao cache. Uma entrada inválida nunca gera chamada à OpenAI.
- **Tipos, avaliados nesta ordem sobre o texto normalizado:**
  1. `vazia`: o texto normalizado fica vazio ou não tem nenhuma letra (só emojis, símbolos, pontuação ou números).
  2. `repetida`: o texto normalizado é idêntico ao da mensagem anterior enviada na mesma sessão, qualquer que tenha sido o resultado dela. Mensagens de sessões anteriores não contam.
  3. `sem_sentido`: considerando as palavras com 2 ou mais letras, nenhuma pertence ao vocabulário de referência. Também é `sem_sentido` um texto com letras e sem nenhuma palavra de 2 ou mais letras.
- **Vocabulário de referência:**
  - Uma lista versionada no repositório com pelo menos 300 palavras comuns do português do Brasil, já normalizadas, cobrindo pronomes, artigos, preposições, interrogativos, verbos auxiliares e verbos de pedido (quero, preciso, posso, consigo, gostaria).
  - Mais o vocabulário dos itens ativos da base: palavras de 2 ou mais letras das perguntas e respostas, normalizadas e recalculadas a partir dos itens carregados em cada consulta.
- **Falsos positivos:**
  - Nenhuma das 21 perguntas do gabarito, das 9 do teste de 04/12 e das 30 do conjunto inédito (F01) pode ser classificada como inválida.
  - Pelo menos 9 de um conjunto de 10 entradas sem sentido versionado com os testes (por exemplo, "asudhasudhas" e "kkkkkkkk") são classificadas como `sem_sentido`.
- **Efeito de uma entrada inválida:**
  - Não consome pergunta da sessão, não vira interação nas métricas e é gravada como tentativa inválida.
  - A resposta tem `sem_resposta: true` e `invalida: true`, e a contagem nunca é revelada.
- **Bloqueio:** na 3ª entrada inválida da mesma sessão (`DEMO_INVALID_ATTEMPTS_LIMIT=3`), o IP é bloqueado pela operação de F03 com o motivo `entradas_invalidas`, a sessão é encerrada e a resposta é 403 com a mensagem de bloqueio de F03.

**Experience:**
Nas mensagens abaixo, o avaliador respeita o limite de 3 por minuto de F03.

1. O avaliador envia "😀😀😀". O chat responde, como mensagem do bot: "Não consegui entender sua mensagem. Escreva sua pergunta com palavras, por exemplo: \"Como cancelo minha conta?\"" O contador de perguntas restantes não muda.
2. Ele envia "Como cancelo minha conta?", recebe a resposta e envia "como cancelo minha conta" de novo. O chat responde "Você acabou de enviar essa mesma pergunta. Tente escrever de outro jeito." O contador não muda.
3. Ele envia "asudhasudhas". O chat responde com a mesma mensagem do item 1.
4. Como essa foi a 3ª entrada inválida da sessão, em vez da resposta do item 3 a área de digitação é substituída pelo cartão de bloqueio de F03, com o e-mail de contato.
5. Um avaliador que pergunta "Vocês vendem carros usados?" recebe o "não encontrei" normal, sem nenhuma penalidade.

**Error Handling:**
- **Falha ao gravar a tentativa inválida:** a resposta de reescrita é entregue, a tentativa não conta para o bloqueio e o log registra `Falha ao registrar tentativa inválida`. Na dúvida, o sistema não bloqueia.
- **Falha da operação de bloqueio na 3ª tentativa:** a sessão é encerrada mesmo assim, com 410, e o log registra `Falha ao bloquear IP`. A tentativa seguinte de criar sessão volta a avaliar o bloqueio.
- **Base de FAQ vazia (sem vocabulário da base):** a classificação usa só a lista de palavras comuns, e perguntas legítimas continuam válidas.

### F05. Verificação da demo no ar e documentação

**Consumes:**
- F01: conjunto de avaliação inédito (perguntas, item esperado e tipo do caso)

**Capabilities:**
- **Token de isenção:**
  - Variável `DEMO_BYPASS_TOKEN`, com pelo menos 32 caracteres aleatórios. Se estiver vazia, a isenção fica desligada.
  - É enviado no cabeçalho `X-Demo-Bypass` e comparado em tempo constante.
  - Requisições com o token válido:
    - dispensam `sessao_id`, os limites de F03 e o bloqueio de F04 (a entrada inválida recebe a resposta de reescrita, mas não conta para o bloqueio);
    - não são gravadas como interação nem como tentativa inválida.
  - Token errado: a requisição é tratada como uma comum, sem erro específico, para não servir de oráculo.
  - O token nunca vai para o frontend nem para variáveis `NEXT_PUBLIC_*`.
- **Script de teste no ar:**
  - Arquivo `backend/scripts/smoke_demo.py`, que roda só com a biblioteca padrão do Python (`python -I`).
  - Lê o token da variável de ambiente `DEMO_BYPASS_TOKEN`, nunca de argumento.
  - Aceita `--base-url`, com padrão `https://faq-chatbot-api.vercel.app`.
  - Executa os 9 casos de 04/12 e os 30 do conjunto inédito, com 0,5 s entre chamadas.
  - Imprime uma tabela (caso, esperado, obtido, score, latência) e um resumo por tipo.
  - Termina com `APROVADO` e código 0 quando as metas forem atingidas:
    - 5/5 paráfrases de 04/12;
    - pelo menos 16/20 paráfrases inéditas;
    - no máximo 1/20 paráfrase com item errado;
    - 0/10 perguntas fora da base com resposta;
    - mediana de latência de até 1,5 s.
  - Caso contrário, termina com `REPROVADO` e código 1.
- **README:**
  - A linha de recursos sobre paráfrases (linha 26) passa a dizer que elas são resolvidas pelo backend `embedding`, o da demo.
  - A nota da linha 124 ("A demo pública usa `fuzzy`...") é substituída pela descrição atual: busca semântica na demo e limites de uso por visitante, descritos sem os valores de prazo.
  - A tabela de resultados ganha a rodada do conjunto inédito (acurácia por tipo, latência) e o custo medido por pergunta (cerca de 10 tokens de embedding, mais cerca de 170 tokens do modelo de linguagem quando há confirmação).
  - A tabela de variáveis da demo é atualizada (`SIMILARITY_BACKEND=embedding`, `SIMILARITY_THRESHOLD=0.55`, `DIRECT_ANSWER_THRESHOLD=0.70`, `VERIFICATION_MODEL`, `OPENAI_API_KEY`, `DEMO_BYPASS_TOKEN`, `IP_HASH_SECRET`, `DEMO_CONTACT_EMAIL` e os limites de F03 e F04).
  - A seção de como testar a demo documenta o script.
- **Saída bruta:** a saída do conjunto inédito é anexada a `docs/similarity_eval_output.txt`.

**Experience:**
1. Depois do deploy, o dono do projeto define `DEMO_BYPASS_TOKEN` no terminal e roda `python -I backend/scripts/smoke_demo.py`.
2. O script imprime uma linha por caso, à medida que as respostas chegam, e ao final o resumo: `Paráfrases 04/12: 5/5 · Paráfrases inéditas: 17/20 (itens errados: 0) · Fora da base com resposta: 0/10 · Mediana: 0,62 s · APROVADO`.
3. O painel de métricas da demo não mostra nenhuma das 39 perguntas do teste.
4. O avaliador técnico lê no README a tabela com o resultado do conjunto inédito e a descrição dos limites, e encontra na demo o mesmo comportamento.

**Error Handling:**
- **Script executado sem `DEMO_BYPASS_TOKEN` definida:** termina com código 2 e `Defina DEMO_BYPASS_TOKEN no ambiente antes de rodar o teste`, sem nenhuma requisição.
- **Token recusado pela demo:** ao receber 403, 410 ou 429 na primeira chamada, o script interrompe com `Token recusado: as requisições estão entrando nos limites da demo` e código 2, antes de esgotar a cota do IP.
- **Demo fora do ar:** com erro de conexão ou status 5xx em 3 chamadas seguidas, o script interrompe com `Demo inacessível: <status ou erro>` e código 2.
- **Token vazado:** basta trocar `DEMO_BYPASS_TOKEN` na Vercel e fazer um novo deploy. Requisições com o token antigo passam a ser tratadas como comuns.

### F06. Painel de abuso

**Consumes:**
- F03: registros de bloqueio (hash do IP, motivo, data e hora de início)
- F04: registros de tentativas inválidas (data e hora, tipo)

**Core Scope:**
- Card "Uso abusivo" com o total de tentativas inválidas e o total de IPs bloqueados no período filtrado.

**Full Scope additions:**
- Detalhamento das tentativas por tipo (`vazia`, `repetida`, `sem_sentido`) e dos bloqueios por motivo (`sessoes_esgotadas`, `entradas_invalidas`) no próprio card.

**Capabilities:**
- **Endpoint:** `GET /api/metrics/abuse?date_from&date_to`, protegido pela sessão de admin como as demais rotas de métricas.
  - Responde `{tentativas_invalidas, por_tipo: {vazia, repetida, sem_sentido}, ips_bloqueados, por_motivo: {sessoes_esgotadas, entradas_invalidas}}`.
  - Usa a mesma regra de filtro de datas das outras métricas.
- **Contagem de IPs bloqueados:** conta os hashes de IP distintos com bloqueio iniciado no período.
- **Métricas existentes inalteradas:** entradas inválidas não são interações, então não entram em "Total de conversas", "Sem resposta", "Taxa sem resposta", perguntas mais frequentes, lista de perguntas sem resposta, distribuição por categoria nem série temporal.
- **Privacidade:** nenhum IP nem hash de IP aparece na tela ou na resposta do endpoint.
- **Fora do modo demonstração:** o card aparece com zeros.

**Experience:**
1. O dono do projeto entra no painel e abre "Métricas".
2. Ao lado dos cards atuais aparece o card "Uso abusivo", com duas linhas: "Tentativas inválidas: 12" e "IPs bloqueados: 3".
3. Abaixo de cada número, o detalhamento em texto menor: "vazias 4 · repetidas 2 · sem sentido 6" e "sessões esgotadas 2 · entradas inválidas 1".
4. Ao mudar o filtro de período, o card é recalculado junto com os demais.
5. Sem ocorrências no período, o card mostra "Nenhuma tentativa inválida no período" e "Nenhum IP bloqueado no período".

### F07. Proteção da base de FAQ na demo

**Consumes:**
- F01: gerador de embeddings em lote (textos normalizados, nome do modelo e vetores devolvidos)

**Capabilities:**
- **Restauração diária:**
  - Endpoint `/api/maintenance/restore-seed`, que aceita GET e POST, ambos exigindo `Authorization: Bearer {CRON_SECRET}`.
  - Só existe com `DEMO_MODE=1`; fora dele, responde 404.
  - Um agendamento no `vercel.json` do projeto `faq-chatbot-api` o chama uma vez por dia, às 06:00 UTC (03:00 de Brasília). A precisão do horário e os limites de agendamento do plano gratuito da Vercel serão confirmados no deploy.
- **Referência da restauração:**
  - Fonte: o seed versionado (`backend/scripts/seed_faq.py`), com 6 categorias, 50 itens e as 5 paráfrases de cada item.
  - Cada item do seed ganha uma chave estável (`seed_key`, por exemplo `pagamentos-03`), numa migration que preenche os itens atuais por correspondência de categoria e texto.
- **O que a restauração faz:**
  - Recria categorias e itens do seed que faltem, com as paráfrases deles.
  - Devolve categoria, pergunta, resposta, `ativo` e paráfrases originais aos itens do seed alterados.
  - Exclui itens sem `seed_key` e categorias fora do seed.
  - Preserva interações (os vínculos com itens excluídos ficam nulos, como o banco já faz), sessões, bloqueios, tentativas inválidas e o cache de embedding.
- **Embeddings na restauração:**
  - Itens e paráfrases do seed inalterados mantêm o vetor.
  - Itens recriados ou com a pergunta ou a resposta devolvidas ao texto original, e as paráfrases recriadas, têm o embedding gerado numa única chamada ao gerador em lote de F01, depois que a transação é confirmada.
- **Atomicidade:** as alterações no banco ocorrem numa única transação. Uma segunda execução simultânea recebe 409.
- **Retorno:** `{itens_restaurados, itens_criados, itens_removidos, categorias_removidas, embeddings_gerados, embeddings_pendentes}`.
- **Limites de cadastro (sempre, dentro e fora do modo demonstração):**
  - Pergunta com 5 a 300 caracteres e resposta com 1 a 2.000 caracteres, depois de remover espaços das pontas. Fora disso, responde 422 com mensagem do campo.
- **Teto de itens na demo:** com `DEMO_MODE=1`, no máximo `DEMO_MAX_FAQ_ITEMS=100` itens (ativos e inativos). A criação além disso responde 409.
- **Embedding na gravação:**
  - Com `embedding` ou `hybrid`, criar um item ou mudar a pergunta ou a resposta gera o embedding na própria gravação, pelo gerador de F01.
  - Se a OpenAI falhar, o item é salvo sem vetor e o log registra o aviso. A geração na consulta (F01) cobre o pendente.
- **Documentação:** as variáveis novas (`CRON_SECRET`, `DEMO_MAX_FAQ_ITEMS`) entram na tabela de variáveis do README.

**Experience:**
1. Um visitante entra no painel em modo demonstração e abre "FAQ". No topo da lista aparece a faixa: "Modo demonstração: as alterações no cadastro são desfeitas automaticamente uma vez por dia."
2. Ele edita a pergunta de um item, exclui outro e cria um terceiro. As operações funcionam normalmente.
3. Se tentar salvar uma pergunta com 301 caracteres, o formulário mostra, abaixo do campo: "A pergunta deve ter entre 5 e 300 caracteres."
4. Se a base já tiver 100 itens, ao salvar um novo o painel mostra: "Limite de 100 itens da demonstração atingido."
5. Na madrugada seguinte, a rotina restaura a base. O próximo avaliador encontra os 50 itens originais, e as paráfrases voltam a ser resolvidas, inclusive a do item que havia sido excluído.

**Error Handling:**
- **`Authorization` ausente ou com segredo errado:** responde 401 e nada é alterado.
- **Falha no meio da restauração:** a transação é desfeita, a base fica como estava, a resposta é 500 e o log registra `Restauração falhou: <erro>`.
- **OpenAI indisponível na geração dos embeddings restaurados:** a restauração termina com 200, `embeddings_pendentes: N`, e os itens pendentes ganham o vetor na próxima consulta (F01).
- **Restauração disparada enquanto outra está em andamento:** responde 409 com `Restauração já em andamento`, sem alterar nada.
- **Endpoint chamado com `DEMO_MODE` desligado:** responde 404, o que impede apagar itens de uma instalação real.

### F08. Atualização de dependências do frontend

**Capabilities:**
- **`next`:** sobe de `16.4.3` para `16.4.6`, versão fixa, no mesmo formato atual. O `eslint-config-next` acompanha a mesma versão do `next`.
- **`zod`:** sai de `dependencies`. Hoje não há nenhum `import` de `zod` em `frontend/src`.
- **`package-lock.json`:** é regenerado com `npm install` e versionado.
- **Verificação:**
  - `npm audit` sem alertas altos nem críticos, e sem os 7 alertas moderados do `next` registrados em 27/11.
  - Os gates do CI passam: `lint`, `typecheck`, `test`, `build` e o job de e2e.
- **Alertas novos:** se o `npm audit` apontar algum que não existia em 27/11, ele é registrado na descrição do PR, com a decisão tomada.

**Experience:**
1. O dono do projeto roda `npm ci && npm audit` em `frontend/` e vê `0 high, 0 critical`.
2. A demo continua com a mesma aparência e o mesmo comportamento depois do deploy, e o e2e confirma chat, login e painel.

## 7. Out of Scope

**Base de conhecimento**
- CRUD de categoria (editar, excluir, tela no painel). As categorias atuais permanecem como estão e são restauradas diariamente na demo.
- Vários administradores, perfis ou permissões.

**Busca e IA**
- Troca de provedor ou de modelo de embedding, e mudança da dimensão do vetor.
- Reranking em duas etapas e reescrita da pergunta do visitante por modelo de linguagem. O modelo de linguagem só confirma o item da faixa intermediária (F01).
- Paráfrases para itens criados ou editados no painel, e geração de paráfrases por modelo de linguagem.
- Agrupamento das perguntas sem resposta por tema (coluna `interacao.embedding`).

**Controle de uso**
- Captcha, cadastro ou login de visitantes no chat.
- Identificação por usuário em vez de IP. Visitantes atrás do mesmo IP (empresa, universidade, rede móvel) compartilham as 2 sessões do ciclo, um trade-off aceito.
- Informar ao visitante a duração do bloqueio ou o horário de liberação.
- Desbloqueio manual pelo painel. Se for necessário, é feito direto no banco.
- Expurgo automático dos registros de sessão, bloqueio e tentativas inválidas.

**Operação**
- Limpeza das 9 interações de teste registradas nas métricas da demo em 04/12.
- Upgrade do plano da Vercel ou do Neon.
- Criação da chave da OpenAI e alteração das variáveis da Vercel, que são feitas pelo dono do projeto, fora do produto.

## 8. Dependency Graph

| # | Feature | Priority | Dependencies |
|---|---------|----------|--------------|
| F01 | Busca semântica na demo | 1 | None |
| F02 | Cache de embedding por hash | 3 | F01 |
| F03 | Sessões e limites de uso por IP | 1 | None |
| F04 | Detecção de entradas inválidas | 2 | F03 |
| F05 | Verificação da demo no ar e documentação | 1 | F01, F03, F04 |
| F06 | Painel de abuso | 2 | F03, F04 |
| F07 | Proteção da base de FAQ na demo | 2 | F01 |
| F08 | Atualização de dependências do frontend | 2 | None |

### Execution Waves
Features da mesma onda podem ser construídas em paralelo. Uma onda só começa depois que todas as features das ondas anteriores estiverem concluídas.

- **Wave 1**: F01, F03, F08
- **Wave 2**: F04, F07, F02
- **Wave 3**: F05, F06

### Priority levels
- **1** = Essencial — o produto não funciona sem ela
- **2** = Importante — agrega valor significativo
- **3** = Desejável — melhoria incremental

```mermaid
graph TD
  F01[F01 Busca semântica] --> F02[F02 Cache embedding]
  F03[F03 Limites IP] --> F04[F04 Entradas inválidas]
  F01 --> F05[F05 Verificação demo]
  F03 --> F05
  F04 --> F05
  F03 --> F06[F06 Painel abuso]
  F04 --> F06
  F01 --> F07[F07 Proteção base]
  F08[F08 Dependências frontend]
```

## 9. Acceptance Criteria

### F01. Busca semântica na demo
- [ ] Com `SIMILARITY_BACKEND=embedding`, `SIMILARITY_THRESHOLD=0.55` e `DIRECT_ANSWER_THRESHOLD=0.70`, `scripts.eval_similarity` sem `--dataset` acerta 21 de 21 casos do gabarito atual.
- [ ] Com `--dataset backend/scripts/similarity_holdout_v3_dataset.json`, acerta pelo menos 16 de 20 paráfrases, devolve item errado em no máximo 1 de 20 paráfrases e não responde nenhuma das 10 perguntas fora da base.
- [ ] O histórico do git mostra o arquivo da terceira rodada do conjunto inédito num commit anterior ao primeiro registro de resultado dele em `docs/similarity_eval_output.txt`.
- [ ] O conjunto inédito da terceira rodada tem 20 paráfrases (pelo menos 3 por categoria) e 10 perguntas fora da base, nenhuma igual, depois de `normalize_text`, aos 21 casos do gabarito, aos 9 de 04/12, aos 60 das duas primeiras rodadas, aos 64 do conjunto de calibração nem às 250 paráfrases dos itens.
- [ ] Em qualquer conjunto, `scripts.eval_similarity` mostra, para cada caso com item esperado, a posição dele entre os 5 de maior score (`posição 1` a `posição 5`, ou `fora dos 5`), e, no resumo, o Hit@1 e o Hit@5 desses casos. Num caso em que o item certo fica em 2º, o resumo conta o caso no Hit@5 e não no Hit@1. Nos casos `sem_match`, nenhuma posição é mostrada nem contada.
- [ ] Cada um dos 50 itens do seed tem 5 paráfrases, e o score de um item é o maior cosseno entre a pergunta e os vetores do item e das paráfrases dele: uma pergunta idêntica a uma paráfrase devolve o item dela com score 1,0.
- [ ] O embedding de cada item vem do texto normalizado da pergunta seguida da resposta. Mudar a pergunta ou a resposta de um item invalida o vetor dele e apaga as paráfrases dele; mudar só a categoria ou o estado ativo mantém os dois.
- [ ] Com score de 0,55 a 0,70, o chat responde com o item só quando a confirmação devolve `SIM`; com `NAO` ou outra resposta, responde "não encontrei". Com score de 0,70 ou mais, ou abaixo de 0,55, a confirmação não é chamada.
- [ ] Com a confirmação simulada como indisponível, uma pergunta da faixa intermediária recebe "não encontrei", sem erro 500, e o log registra `Falha na confirmação da resposta, respondendo não encontrei` com o tipo e o status, sem a mensagem da API; uma pergunta com score de 0,70 ou mais continua respondida.
- [ ] Com os 50 itens e as 250 paráfrases sem embedding e o cache de F02 vazio, a primeira consulta faz exatamente 3 chamadas à API de embeddings para os itens e as paráfrases (300 textos, em lotes de 100), mais 1 para a pergunta, e grava os 300 vetores.
- [ ] Se a chamada de um lote falha depois de outro lote já ter sido gravado, o lote gravado continua no banco e a consulta seguinte envia só os itens restantes.
- [ ] Com a OpenAI simulada como indisponível e `FALLBACK_SIMILARITY_THRESHOLD=0.72`, os 9 casos de 04/12 não produzem nenhuma resposta com item errado, e "Como recupero minha cenha?" continua respondido com o item "Como recupero minha senha?".
- [ ] Com `SIMILARITY_BACKEND=fuzzy`, o limiar aplicado é o de `SIMILARITY_THRESHOLD`, não o de `FALLBACK_SIMILARITY_THRESHOLD`.
- [ ] `python -m scripts.gerar_embeddings` numa base com os 50 itens e as 250 paráfrases sem vetor imprime `300 embeddings gerados, 0 já existiam`. A segunda execução imprime `0 embeddings gerados, 300 já existiam`.
- [ ] `python -m scripts.gerar_embeddings` sem `OPENAI_API_KEY` termina com código 1 e `OPENAI_API_KEY não definida: nada foi gerado`, sem alterar o banco.
- [ ] Na demo publicada, a primeira consulta depois de zerar os embeddings responde em até 5 s, sem erro de tempo esgotado.

### F02. Cache de embedding por hash
- [ ] Duas consultas com "Quais formas de pagamento vocês aceitam?" e "quais formas de pagamento voces aceitam", feitas em sessões diferentes (ou fora do modo demonstração, para não cair na regra de repetição de F04), fazem uma única chamada à OpenAI para a pergunta.
- [ ] A chave do cache inclui o modelo: o mesmo texto com outro valor de `OPENAI_MODEL` não reaproveita o vetor.
- [ ] Com `EMBEDDING_CACHE_MAX_ENTRIES=10` e 11 textos distintos gravados, o cache fica com no máximo 10 entradas, e as removidas são as de uso mais antigo.
- [ ] Uma falha simulada na gravação do cache não altera a resposta ao visitante e gera o aviso `Falha ao gravar no cache de embedding` no log.

### F03. Sessões e limites de uso por IP
- [ ] Com `DEMO_MODE=1`, `POST /api/chat/session` responde 201 com `sessao_id` e `perguntas_restantes: 10` para um IP sem ciclo.
- [ ] A 2ª sessão do mesmo IP no ciclo é criada. A 3ª responde 403 com `bloqueado: true`, a mensagem de bloqueio e o contato, e grava um bloqueio com o motivo `sessoes_esgotadas`.
- [ ] Durante o bloqueio, novas tentativas respondem 403 e não alteram a data de fim do bloqueio.
- [ ] Com o relógio avançado 7 dias após o início do bloqueio, a próxima sessão é criada e abre um ciclo novo com 2 sessões.
- [ ] Com o relógio avançado 7 dias após o início de um ciclo sem bloqueio em que o IP usou 2 sessões, a próxima sessão é criada.
- [ ] A 10ª pergunta da sessão responde com `perguntas_restantes: 0` e `sessao_encerrada: true`, e a 11ª requisição na mesma sessão responde 410.
- [ ] A 4ª mensagem do mesmo IP em menos de 60 segundos responde 429 e não altera `perguntas_restantes`.
- [ ] Três criações de sessão simultâneas de um IP sem ciclo resultam em exatamente 2 sessões criadas e 1 bloqueio.
- [ ] Quatro perguntas simultâneas do mesmo IP resultam em no máximo 3 aceitas.
- [ ] Um `sessao_id` criado por outro IP, ou inexistente, responde 410.
- [ ] Nenhuma tabela nem linha de log contém o IP em texto puro. Os registros guardam um hash hexadecimal de 64 caracteres.
- [ ] Com `DEMO_MODE=1` e `IP_HASH_SECRET` vazia, o backend não sobe e registra `IP_HASH_SECRET é obrigatório com DEMO_MODE=1`.
- [ ] Sem `DEMO_MODE`, `/api/chat/ask` funciona sem `sessao_id`, e a 11ª pergunta em 1 minuto continua respondendo 429, como no e2e atual.
- [ ] Ao carregar a página, o frontend faz exatamente 1 chamada a `POST /api/chat/session`, e não guarda `sessao_id` em localStorage, sessionStorage nem cookie.
- [ ] A tela de bloqueio mostra o texto definido em F03, com `DEMO_CONTACT_EMAIL` como link `mailto:`, e não contém nenhuma indicação de prazo ou data.
- [ ] Na demo publicada, duas redes diferentes (por exemplo, rede residencial e rede móvel) recebem ciclos independentes: esgotar as sessões numa não bloqueia a outra.

### F04. Detecção de entradas inválidas
- [ ] "😀😀😀" é classificada como `vazia`, responde com `invalida: true` e não faz nenhuma chamada à OpenAI nem ao cache.
- [ ] Repetir na mesma sessão o texto anterior, mudando só maiúsculas, acentos ou pontuação, é classificado como `repetida`.
- [ ] O mesmo texto enviado como primeira mensagem de uma sessão nova não é classificado como `repetida`.
- [ ] Pelo menos 9 das 10 entradas sem sentido do conjunto de testes são classificadas como `sem_sentido`.
- [ ] Nenhuma das 21 perguntas do gabarito, das 9 de 04/12 e das 30 do conjunto inédito é classificada como inválida.
- [ ] Uma entrada inválida não altera `perguntas_restantes` e não cria registro de interação.
- [ ] A 3ª entrada inválida da sessão responde 403 com a mensagem de bloqueio e grava um bloqueio com o motivo `entradas_invalidas`.
- [ ] Duas entradas inválidas seguidas de uma pergunta válida e de mais uma inválida bloqueiam o IP (a contagem é por sessão, não por sequência).
- [ ] Nenhuma resposta de entrada inválida informa quantas tentativas restam.

### F05. Verificação da demo no ar e documentação
- [ ] Com o token válido em `X-Demo-Bypass`, 15 perguntas seguidas sem `sessao_id` são respondidas, sem 403, 410 nem 429.
- [ ] Com o token válido, nenhuma das perguntas cria registro de interação nem de tentativa inválida.
- [ ] Com um token errado, a requisição sem `sessao_id` responde 410, igual a uma requisição sem token.
- [ ] Com `DEMO_BYPASS_TOKEN` vazia no backend, nenhum valor de `X-Demo-Bypass` isenta a requisição.
- [ ] O token não aparece no bundle do frontend: a busca pelo valor no resultado de `next build` não encontra nada.
- [ ] `smoke_demo.py` sem `DEMO_BYPASS_TOKEN` no ambiente termina com código 2, sem nenhuma requisição.
- [ ] `smoke_demo.py` contra a demo publicada termina com `APROVADO` e código 0.
- [ ] A linha de recursos do README atribui a resolução de paráfrases ao backend `embedding`. A nota "A demo pública usa `fuzzy`" não existe mais. A seção da demo descreve a busca semântica e os limites de uso sem informar prazos, e a tabela de resultados inclui a rodada do conjunto inédito.
- [ ] Depois de trocar `DEMO_BYPASS_TOKEN` e fazer um novo deploy, requisições com o token antigo são tratadas como comuns.

### F06. Painel de abuso
- [ ] `GET /api/metrics/abuse` sem sessão de admin responde 401, como as demais rotas de métricas.
- [ ] Com 4 tentativas `vazia`, 2 `repetida` e 6 `sem_sentido` no período, o endpoint devolve `tentativas_invalidas: 12` com esse detalhamento, e o card mostra os mesmos números.
- [ ] Um bloqueio iniciado fora do período filtrado não entra em `ips_bloqueados`.
- [ ] Dois bloqueios do mesmo hash de IP no período contam como 1 IP bloqueado.
- [ ] Depois de 5 entradas inválidas, "Total de conversas", "Sem resposta" e a lista de perguntas sem resposta continuam com os mesmos valores de antes.
- [ ] A resposta do endpoint e a tela não contêm IP nem hash de IP.
- [ ] Sem ocorrências no período, o card mostra "Nenhuma tentativa inválida no período" e "Nenhum IP bloqueado no período".

### F07. Proteção da base de FAQ na demo
- [ ] Depois de excluir 2 itens do seed, editar 1, criar 3 itens e 1 categoria, a restauração deixa a base com exatamente 50 itens e 6 categorias, com os textos do seed, e devolve `itens_criados: 2`, `itens_restaurados: 1`, `itens_removidos: 3`, `categorias_removidas: 1`.
- [ ] A restauração preserva todas as interações, sessões, bloqueios e tentativas inválidas existentes.
- [ ] Itens do seed inalterados mantêm o mesmo vetor de embedding depois da restauração.
- [ ] Sem `Authorization` ou com segredo errado, o endpoint responde 401 e a base não muda.
- [ ] Com `DEMO_MODE` desligado, o endpoint responde 404.
- [ ] Uma falha simulada no meio da restauração desfaz tudo: a contagem de itens e categorias fica igual à de antes.
- [ ] Uma segunda restauração disparada durante a primeira responde 409.
- [ ] Criar um item com pergunta de 301 caracteres ou resposta de 2.001 caracteres responde 422, e o painel mostra a mensagem do campo.
- [ ] Com `DEMO_MODE=1` e 100 itens na base, criar o 101º responde 409 com `Limite de 100 itens da demonstração atingido.`
- [ ] Com `embedding` ligado, um item criado pelo painel já tem vetor gravado ao fim da requisição de criação.
- [ ] A faixa "Modo demonstração: as alterações no cadastro são desfeitas automaticamente uma vez por dia." aparece na tela de FAQ só com o modo demonstração ligado.
- [ ] Na demo publicada, os logs da Vercel mostram a rotina executada com 200 em 2 dias seguidos.

### F08. Atualização de dependências do frontend
- [ ] `frontend/package.json` tem `next` e `eslint-config-next` em `16.4.6` e não tem `zod`.
- [ ] `npm audit` em `frontend/` não aponta alertas altos nem críticos.
- [ ] Os jobs `backend`, `frontend` e `e2e` do CI passam na branch da mudança.

### Cross-Feature Integration
- [ ] O gerador em lote de F01 consulta o cache de F02: gerar os embeddings dos 50 itens e das 250 paráfrases duas vezes seguidas, com os vetores apagados entre as execuções, faz chamadas à OpenAI só na primeira, e os vetores gravados são idênticos.
- [ ] A detecção de repetição de F04 usa a última mensagem da sessão de F03: com duas sessões abertas pelo mesmo IP, repetir numa sessão o texto enviado na outra não é classificado como `repetida`.
- [ ] A 3ª entrada inválida de F04 aciona a operação de bloqueio de F03: logo depois, `POST /api/chat/session` do mesmo IP responde 403, e o bloqueio gravado tem o motivo `entradas_invalidas`.
- [ ] O script de F05 lê os casos do mesmo arquivo do conjunto inédito de F01 usado por `scripts.eval_similarity --dataset`: os 30 casos impressos pelo script correspondem um a um aos do arquivo.
- [ ] O card de F06 conta os bloqueios gravados por F03: um bloqueio por `sessoes_esgotadas` e outro por `entradas_invalidas`, de IPs diferentes e no período, aparecem como `ips_bloqueados: 2`, com 1 em cada motivo.
- [ ] O card de F06 conta as tentativas gravadas por F04: uma tentativa de cada tipo no período aparece como `tentativas_invalidas: 3`, com 1 em cada tipo.
- [ ] A restauração de F07 usa o gerador em lote de F01: restaurar 2 itens com a pergunta alterada faz uma única chamada ao gerador com os 12 textos (os 2 itens e as 10 paráfrases recriadas deles), e todos terminam com vetor gravado.
