# Tela dividida com entrada pelo Start — 23/12/2026

## Pedido

Jogos com multijogador entre aparelhos (cabo link, rede sem fio local, ad hoc
ou online) não dividem uma tela por natureza: Roblox, Minecraft, família Game
Boy, DS, PSP, Vita, PocketStation e Neo Geo Pocket. Durante a partida, um
segundo controle que se conecta ou aperta Start deve ver o aviso de jogador
detectado. Um novo Start divide a tela para 2, 3 ou 4 jogadores, conforme o
jogo permitir.

## Entrega

- `domain/split_play.py`: catálogo por sistema com mecanismo, limite de
  jogadores, disponibilidade e o que falta. O limite do jogo, quando conhecido,
  reduz o do mecanismo. A grade é a mesma do script KWin do Minecraft: metades
  para dois, uma coluna e dois quartos para três, quartos para quatro, com
  troca de linhas e colunas em tela retrato. `JoinFlow` controla convite,
  entrada, lotação, expiração do convite em 10 s e saída por desconexão.
- `adapters/player_join.py`: durante um jogo compatível, lê somente controles
  que ainda não jogam, sem captura exclusiva, e informa conexão, Start e
  desconexão. Fica inativo fora desses jogos.
- `adapters/session_notice.py` e `ui/session_notice_overlay.py`: aviso no topo
  da tela, numa superfície layer-shell do Wayland, sem foco e transparente a
  ponteiro e toque.
- `adapters/split_play.py`: o coordenador liga observador, fluxo, aviso e o
  mecanismo do jogo. O serviço do Launcher segue a partida em andamento.
- Minecraft Java: com a partida local em andamento, o Start do novo controle
  escolhe o próximo perfil com uma instância da mesma versão, associa a ele o
  controle e entra pela rota existente. O KWin já divide a tela até quatro.
  A visão da partida passou a publicar o identificador anônimo do controle de
  cada jogador, para o próprio controle do jogador 1 não ser convidado.
- `STEAMZERO_SPLIT_PLAY=0` desliga o serviço.

| Sistema | Mecanismo | Jogadores | Estado |
|---|---|---|---|
| Minecraft Java | online local | 4 | ligado à partida local existente |
| Roblox | online | 4 | requer uma conta por jogador no Sober |
| Game Boy e Color | cabo link | 2 | requer o núcleo TGB Dual |
| Game Boy Advance | cabo link | 4 | requer o mGBA |
| Nintendo DS | sem fio local | 4 | melonDS instalado; abertura automática pendente |
| PSP | ad hoc | 4 | PPSSPP instalado; abertura automática pendente |
| Neo Geo Pocket, Vita, PocketStation | — | — | sem emulador com ligação |

## Verificação

- Kernel real, opcional (`SZ_UINPUT_PROBE=1`): um controle virtual criado
  durante o jogo gerou o aviso de Jogador 2; o Start seguinte fez o Jogador 2
  entrar uma única vez. Só o controle de prova foi aberto.
- Aviso real no KDE Wayland: o renderizador abriu e permaneceu ativo enquanto
  exibia e escondia o aviso. Não houve captura visual.
- Unitários: grade com cobertura total da tela, catálogo e limites, fluxo de
  entrada, coordenador com falha e nova tentativa, mecanismo do Minecraft e
  observador sem abrir controles em uso.
- Passaram 192 casos das áreas de Roblox, Minecraft e QML, e 101 casos de
  Minecraft local e jornada.

## Pendências

- Emuladores: abrir uma instância por jogador com o controle isolado e ligar
  as instâncias pelo mecanismo de cada sistema, começando pelo PPSSPP e pelo
  melonDS instalados.
- Minecraft Bedrock e Roblox.
- Partida licenciada de Minecraft com dois controles físicos.
