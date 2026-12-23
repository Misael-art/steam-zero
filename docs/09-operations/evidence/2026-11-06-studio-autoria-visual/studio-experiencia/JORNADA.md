# Studio · Menus e navegação por instâncias

Cada cartão é uma instância nomeada que pode ser chamada de vários pontos. O nome é livre e a identidade da instância permanece estável ao mover, renomear ou trocar sua natureza. A aba **Cena** edita a aparência. A aba **Jornada** liga instâncias, fontes, eventos e destinos no mesmo projeto de revisão.

## Proposta de interface

| Área | Tarefa |
| --- | --- |
| Lista de instâncias | Encontrar, incluir e selecionar menus e etapas. A entrada fica marcada e pode ser alterada pelo inspetor. |
| Grafo | Ver a sequência e as alternativas. Arrastar um cartão organiza o mapa. Usar sua saída permite ligar um evento a outro cartão. |
| Inspetor | Nome, natureza, composição visual e destinos em linguagem de usuário. Oferece os mesmos vínculos do grafo por seleção de evento e destino. |
| Prévia da Jornada | Percorrer os exemplos a partir da entrada, observar contexto e eventos, simular sucesso, falha, tempo esgotado ou falta de bezel. |

### Naturezas no protótipo

- **Menu livre**, **Plataformas**, **Jogos** e **Categorias** são pontos de interação. As opções apontam para instâncias, inclusive um destino já usado por outro menu.
- **Lançamento direto** pede o jogo do contexto. A prévia demonstra a falta de um jogo com uma rota configurável para seleção.
- **Fade** organiza a transição visual. Seu término pode encaminhar para a instância que pede a sessão.
- **Sessão com bezel** usa o estado de jogo confirmado no cenário e a aparência ligada à instância. Falha, tempo esgotado e indisponibilidade visual têm resultados próprios.
- **Recuperação** pode tentar de novo, chamar um menu ou retornar. O término da sessão pode restaurar o contexto de seleção de jogo.

As conexões têm origem, evento e destino. Escolher plataforma ou gênero acrescenta contexto à lista de jogos compartilhada. Duas rotas podem apontar para a mesma lista mantendo a origem de cada visita. Um ciclo com uma ação da pessoa é aceitável. Um caminho que se realimenta só por eventos automáticos é bloqueado na revisão. Ao trocar a natureza de um cartão, saídas incompatíveis ficam disponíveis para remapear ou remover. Ao excluir, o Studio mostra o impacto e oferece desfazer.

## Como experimentar

Abra **Jornada** no cabeçalho do Studio. Escolha **Plataforma → jogo** para o fluxo completo ou **Jogar direto** para experimentar uma entrada que pede lançamento. Use **＋ Jornada** para começar em branco. No mapa, **Saída →** inicia a ligação e permite escolher o evento. O inspetor também oferece edição por evento, destino e rótulo.

O lançamento direto pode herdar um jogo do contexto ou usar um dos jogos de exemplo definido no inspetor. A composição do menu e do bezel usa cenas do mesmo projeto, editáveis pela aba Cena. Na prévia, os comandos de navegação aparecem como controles de teste ao lado da composição. O arquivo de revisão local inclui as instâncias e conexões da Jornada junto com a autoria visual. O limite do estudo é de cinco jornadas, 24 instâncias e 100 ligações por jornada, com seis atalhos configuráveis por menu de seleção.

## Validação do protótipo

- Criei uma Jornada vazia, defini a entrada, movi um cartão e liguei um segundo atalho a partir de A. A troca de natureza manteve o ID. A exclusão mostrou o número de ligações e Desfazer recuperou a instância e a conexão.
- Confirmei plataforma e gênero juntos, fade, pedido de sessão, bezel de uma cena editável e retorno com seleção e foco no mesmo jogo. Também simulei jogo ausente, lançamento direto com jogo do contexto e jogo fixado, falha, tempo esgotado, nova tentativa e bezel indisponível.
- O validador aceitou o retorno que depende de escolha e bloqueou um ciclo inteiramente automático. Um arquivo de revisão serializado foi reaberto no navegador com nome, ID, agrupamento e conexões preservados.
- O grafo foi inspecionado em 1440 × 900 e 1024 × 740. O mapa tem rolagem própria quando fica maior que a área disponível.

## Aceite de produto

1. Reutilizar `JourneyDocument`, `JourneyNavigator` e o painel de Jornada existentes. Manter a organização do grafo separada da execução e preservar IDs, aparência e referências no round-trip.
2. Adaptar cada natureza ao contrato publicado. `experience-journey-v2` tem entrada do tipo menu, menus com fontes, conexões semânticas, etapas de sessão fixas e um destino de histórico. Entrada que dispara ação e etapas genéricas repetíveis exigem verificação explícita do contrato e, se houver lacuna, migração versionada com compatibilidade. A interface de demonstração expressa a intenção de produto.
3. Alimentar o seletor de natureza, ações, facetas e parâmetros pelo catálogo de capacidades publicado. O serviço decide prontidão, executa, observa o resultado e descarta respostas atrasadas. Preview e Launcher devem consumir a mesma revisão lógica. O protótipo usa um catálogo reduzido e dados fictícios. As categorias de exemplo agrupam por gênero, plataforma ou ano.
4. Provar saída e retorno à mesma seleção, filtros, foco e rolagem. Testar ciclos manuais, referências ausentes, reconfiguração, rascunhos e limites de recursos.
5. Validar bezel no adapter e no hardware de destino. Composição visual, overlay interativo e sessão ativa têm aceites independentes. A prévia do protótipo é visual e sintética.

Referências do projeto em `docs/01-product/THEME-ENGINE-AND-STUDIO.md` (seções 21 e 22), `docs/recovery/2026-10-16/CAPACIDADES-COMPONIVEIS.md` e `src/steamzero/schemas/experience-journey-v2.schema.json`.
