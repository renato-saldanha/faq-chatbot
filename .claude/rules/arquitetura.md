---
name: arquitetura
description: Camadas, direção das dependências e papel de cada módulo do projeto.
paths:
  - "backend/app/**"
  - "frontend/src/**"
---

## Camadas e dependências

| Camada | O que contém | Não pode |
|---|---|---|
| Rota (`backend/app/api/`) | endpoints FastAPI, validação da entrada e dependências de proteção | acessar modelo ou banco direto; conter regra de negócio |
| Serviço (`backend/app/services/`) | regra de negócio (chat, similaridade, autenticação) | conhecer a rota; montar consulta SQL fora de um repositório |
| Repositório (`backend/app/repositories/`) | acesso a dados e consultas | conhecer serviço ou rota |
| Modelo (`backend/app/models/`) | modelos SQLAlchemy | depender de qualquer outra camada |
| Frontend (`frontend/src/`) | telas, componentes, estado e cliente da API | chamar o backend fora de `/api/*` |

Direção: rota → serviço → repositório → modelo; cada camada só conhece a de baixo. (fonte: `docs/ARQUITETURA.md`)

## Regras de construção

- Dependências sempre apontam num único sentido; import circular é erro.
- Colaboradores chegam por construtor ou parâmetro; proibido instanciar dependência concreta dentro de regra de negócio.
- Configuração vem de um único ponto; variável nova entra no mesmo lugar em que as outras são documentadas.
- Os limites e as sessões do modo demonstração ficam no Postgres, não na memória da instância (Regra 5) (fonte: PRD §6 F03).
- O gerador de embeddings em lote de F01 é o único ponto que chama a API de embeddings: a busca, o cache (F02) e a restauração (F07) passam por ele (fonte: PRD §6 F01, F02, F07).
- O componente da confirmação de F01 é o único ponto que chama o modelo de linguagem, e só para a faixa intermediária da busca (fonte: PRD §6 F01).
