---
name: dados
description: Dados e persistência — banco, arquivos de dados, migrações, tratamento e qualidade.
paths:
  - "backend/app/models/**"
  - "backend/app/repositories/**"
  - "backend/alembic/**"
  - "backend/scripts/seed_faq.py"
---

## Dados e persistência

- **Dado de entrada é tratado antes de ser usado:** tipos, nulos, duplicatas e valores fora do domínio são decididos de forma explícita e documentados; nunca "corrigidos" em silêncio.
- **Dado bruto não se edita.** O tratamento gera uma saída nova e reproduzível por script versionado.
- **Valor vindo do usuário nunca é interpolado em consulta** (SQL ou equivalente); sempre parâmetro. Identificador dinâmico só de lista fechada.
- **Migração aplicada nunca é editada;** mudança é migração nova.
- **Zero, ausência de dado e erro são três coisas distintas,** com três mensagens.
- **A data de referência do dado é sempre rastreável** (de quando é a informação que o usuário recebe).
- **Base de referência.** O seed versionado (`backend/scripts/seed_faq.py`) tem 6 categorias e 50 itens; na demo, cada item do seed ganha uma chave estável (`seed_key`, por exemplo `pagamentos-03`) (fonte: PRD §6 F07).
- **Vetor do item.** Cada item ativo tem um `embedding` de 1.536 dimensões gerado do texto normalizado da pergunta seguida da resposta (minúsculas, sem acentos nem pontuação); o vetor da pergunta do visitante vem só dela. Mudar a pergunta ou a resposta de um item zera o vetor dele (fonte: PRD §6 F01).
- **Paráfrases do item.** Cada item do seed tem 5 paráfrases versionadas no seed, cada uma com vetor próprio gerado do texto normalizado dela; itens criados no painel não têm. Mudar a pergunta ou a resposta de um item, ou excluí-lo, apaga as paráfrases dele (fonte: PRD §6 F01).
- **Chave do cache.** SHA-256 do texto normalizado, em hexadecimal, mais o nome do modelo; cada entrada guarda o vetor, a data de criação e a do último uso (fonte: PRD §6 F02).
- **Registros de abuso.** Bloqueio: hash do IP, motivo (`sessoes_esgotadas` ou `entradas_invalidas`), início e fim. Tentativa inválida: data e hora, tipo (`vazia`, `repetida` ou `sem_sentido`), hash do IP e sessão. Nenhum deles guarda o IP em claro (Regra 4) (fonte: PRD §6 F03, F04).
