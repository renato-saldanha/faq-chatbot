---
name: testes
description: Como escrever testes — estilo, dublês, TDD, dados sintéticos e o que nunca se edita para passar.
paths:
  - "backend/tests/**"
  - "frontend/e2e/**"
  - "frontend/src/**/*.test.ts"
  - "frontend/src/**/*.test.tsx"
---

## Testes

- **Comando:** `cd backend && pytest -v && cd ../frontend && npm run test`. Os testes espelham a estrutura do código; um assert por conceito; o nome do teste diz o comportamento em pt-BR.
- **TDD** (Regra 15): o teste vermelho vem antes e falha pelo motivo certo. O teste que reproduz o bug vem antes da correção.
- **Dublê só na fronteira** (cliente externo, relógio, arquivo, rede), nunca no módulo sob teste. Prefira dublê escrito à mão a mock; mock só para registrar chamada que é o comportamento.
- **Oráculo independente:** o resultado esperado é calculado sem o código sob teste, a partir do dado bruto. Nunca derive o esperado do que está sendo testado.
- **Determinismo:** teste não depende de tempo real, ordem de execução nem estado global (variável de ambiente, nível de log ou de aviso, configuração de módulo): prazos e relógio entram por parâmetro, sem `sleep`, e o que altera estado global restaura no fim. Todo teste novo passa sozinho, em processo próprio (`cd backend && pytest -v && cd ../frontend && npm run test` só com ele), e na suíte inteira.
- **Guarda que falha aberto** (`except Erro: log; continua`) testada só com mock pode estar quebrada e invisível. Exija prova de que o caminho feliz roda contra o serviço real ou um duplo fiel.
- **Snapshots, arquivos de referência e gabaritos não se editam para passar.**
- **Teste de integração** com git, arquivos ou rede usa diretório temporário e nunca toca o repositório real. Rede real só em teste marcado e fora da verificação padrão.
- **Teste que depende de ferramenta ausente** se adapta ou pula **com motivo explícito**; nunca falha por acidente nem passa em silêncio.
- Dado de teste é sintético (Regra 23).
- **OpenAI sempre simulada:** os testes automatizados usam um dublê da API de embeddings e do modelo de linguagem da confirmação, inclusive para a indisponibilidade (429 de limite de gasto, chave vazia); rodadas com a API paga são do dono (fonte: PRD §9 F01).
- **Relógio controlado nos limites:** ciclos, bloqueios e a janela de 60 s são testados avançando o relógio, nunca esperando (fonte: PRD §9 F03).
- **Concorrência dos limites:** três criações de sessão simultâneas do mesmo IP resultam em exatamente 2 sessões e 1 bloqueio, e quatro perguntas simultâneas em no máximo 3 aceitas (fonte: PRD §9 F03).
- **Falsos positivos das entradas inválidas:** nenhuma das 21 perguntas do gabarito, das 9 de 04/12 e das 30 do conjunto inédito é classificada como inválida (fonte: PRD §9 F04).
- **IP em claro:** um teste confere que nenhuma tabela nem linha de log contém o IP em texto puro (fonte: PRD §9 F03).
