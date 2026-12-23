# Etapas da preparação no Launcher — 23/12/2026

## Lacuna

A prontidão do Launcher publicava apenas pronto ou bloqueado, um código e o
texto técnico do primeiro erro. O usuário não via qual emulador, núcleo ou
BIOS seria usado, nem onde resolver o que faltava.

## Entrega

O preflight compartilhado entre prontidão e lançamento registra cada etapa
aprovada e a etapa em verificação: arquivo do jogo, emulador, plataforma,
mídia, configuração de lançamento, BIOS (quando exigida), execução do emulador
e núcleo (quando exigido). Como a mesma função decide o lançamento, a lista não
pode divergir dele. Uma falha marca a etapa em verificação como bloqueada, com
o motivo e onde resolver.

A ponte do Launcher limita as etapas a 16, aceita apenas identificadores
simples e os estados `ok` e `blocked`, e troca o diretório pessoal por `~`.
Ela também publica `resolveInCentral`. A página do jogo lista as etapas abaixo
da ação principal e mostra a orientação da etapa bloqueada. Quando a
preparação automática não se aplica, oferece **Resolver na Central** como mais
uma ação da página, alcançável por teclado, controle e toque. A ação abre a
Central em Emulação pela rota `/central/open`.

## Verificação

- Preflight real com dependências substituídas: sete etapas aprovadas para um
  jogo Atari 5200 com o núcleo `atari800`; sem o núcleo, seis aprovadas e o
  núcleo bloqueado com a orientação de instalação.
- Ponte: etapas inválidas descartadas, caminho pessoal ocultado, rota da
  Central com payload fechado e recusa sem abridor.
- QML: a página do jogo lista as etapas, mostra a orientação, leva o foco por
  → até **Resolver na Central** e Enter envia `POST /central/open`.
- A primeira execução mostrou que a lista acima do botão principal tirava
  **Preparar** da área visível em escala ampliada. A lista foi movida para baixo.
- Passaram 344 casos de controlador, Launcher, prontidão, preparação e CLI e
  84 casos das harnesses QML.

A biblioteca deste host está vazia, portanto não houve verificação com jogo
real. A abertura da Central não seleciona a plataforma do jogo.
