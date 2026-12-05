---
name: documentacao
description: Como escrever e manter documentação, registros de decisão, especificações e o PRD.
paths:
  - "docs/**"
---

## Documentação

- **`docs/` é entregável.** Conteúdo errado ali é defeito de produção, não dívida: nenhum gate de código o enxerga. Número citado (contagem de testes, de itens, de funcionalidades) é conferido contra a realidade antes de ficar no texto.
- **Idioma:** pt-BR. Diagramas em Mermaid dentro do Markdown, para revisão como texto; rótulo de nó com `/`, `(`, `)`, `[`, `]` vai entre aspas.
- **Referência a outro documento** é `arquivo.md §Seção`, nunca número de linha. Renomear ou mover símbolo de domínio atualiza também os documentos (Regra 19).
- **Especificação e arquitetura mudam no mesmo ciclo do código** que mudou o comportamento. Decisão em aberto fica registrada como proposta com o responsável, nunca como fato.
- **PRD e arquivo de progresso** são gerados e mantidos pelas skills do projeto; não edite a estrutura à mão (IDs, tabela de dependências, ondas). Para mudar o escopo, regenere o PRD e depois as especificações das funcionalidades afetadas.
- **Proveniência:** conteúdo de domínio vem de fonte citada. Material confidencial não se cita, não se move e não entra no git.
- Exemplo em documentação usa dado sintético (Regra 23).
