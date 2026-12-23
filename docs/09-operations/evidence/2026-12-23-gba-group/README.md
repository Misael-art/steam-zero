# Game Boy Advance em grupo com o mGBA — 23/12/2026

## Escolha do emulador

- O mGBA estável 0.10.5 abre um jogo por janela. Para ligar outro GBA é
  preciso abrir uma janela nova pelo menu e carregar o jogo nela à mão.
- A série 0.11 em desenvolvimento abre uma janela ligada por jogo passado na
  linha de comando, até quatro (`MAX_GBAS`). Isso vem do commit `f58f9746d`
  de 10/01/2025. Cada janela tem o título "Jogador N de M" (em inglês,
  "Player N of M").
- No RetroArch, o gpSP só liga pelo netpacket e em poucos jogos (Pokémon da
  3ª geração, Advance Wars e o adaptador sem fio). Por isso não foi usado.
- Decisão do usuário: build de desenvolvimento do mGBA. A regra de não
  instalar um build de desenvolvimento só por ser o mais recente não se
  aplica: o recurso existe apenas nele.

## Emulador pelo fluxo governado

- Adaptador `mgba` com fonte `appimage` travada:
  `mGBA-build-latest-appimage-x64.appimage`, versão
  `0.11-9240-d77f1f6be` (commit `d77f1f6be967` de 22/12/2026), 27.453.944
  bytes, sha256
  `acc9d0aec94734556213264e0b0cad6d231d9a786cfe85faf6e1d0b25d496772`.
- O hash foi calculado localmente. O fornecedor não publica hash para o
  build de desenvolvimento. O endereço `latest` muda a cada build, então um
  build novo falha na verificação até o pin ser revisto.
- O arquivo tem menos de 70 MB, fora da regra de download manual.
- Instalação: `component plan` → `component apply` com confirmação. O job
  ficou órfão quando o processo da CLI saiu antes do worker. Foi recuperado
  e repetido (`retry`). A rede estava lenta (cerca de 1 MiB/min até o S3),
  e o job concluiu (`completed`, operação `01MAHG5MA9Z71SNJWHRV5CY1M2`). O
  arquivo instalado em `components/mgba/releases/0.11-9240-d77f1f6be/payload`
  tem o sha256 do pin.
- Ícone: `res/mgba-256.png` do repositório oficial (MPL-2.0).
- O AppImageLauncher do host intercepta AppImages. O SteamZero roda o mGBA
  com `APPIMAGELAUNCHER_DISABLE=1`.

## Fluxo para o jogador

1. Um jogo de GBA (`.gba`, `.agb`) roda sozinho pelo RetroArch. Um segundo
   controle aperta Start. O aviso diz: salve no jogo e aperte Start. O
   convite dura 45 s.
2. No novo Start, a sessão solo fecha pela saída normal. O jogo reabre no
   mGBA com dois GBAs ligados pelo cabo, cada um na sua metade da tela.
3. Um terceiro e um quarto controle fazem o mesmo. O grupo fecha, o mGBA
   grava os saves e reabre com mais um jogador. São 3 janelas (uma à
   esquerda e duas empilhadas à direita) ou 4 (grade 2×2).
4. Pela página do jogo, "Jogar em grupo" abre direto com os controles
   conectados. Quem apertou Jogar é o Jogador 1.
5. O Jogador 1 leva o save do jogo solo (`.srm` do núcleo mGBA, o mesmo
   conteúdo do `.sav` do mGBA), com cópia de segurança antes. Os Jogadores
   2 a 4 jogam em cópias gerenciadas `Jogo (Jogador N).gba`, com save
   próprio. Ao fechar, o save do Jogador 1 volta ao jogo solo, também com
   cópia de segurança. Um save solo mais novo não é sobrescrito.

O mGBA do grupo usa só a pasta do grupo
(`~/.local/state/steamzero/split/gba/<hash>`) para saves, estados, capturas,
cheats e configuração (`XDG_CONFIG_HOME`). As opções vão por `-C` e não são
gravadas. O carregamento automático de estado fica desligado, para cada
jogador começar do save do jogo. O idioma do mGBA segue o sistema.

## Prova real com jogo legítimo

- Jogo: `LinkCable_basic.gba` da biblioteca gba-link-connection v8.0.5, de
  afska (licença MIT), release oficial do GitHub. 39.832 bytes, sha256
  `5bf4d103898ac37105787973aaea4e2b5a62973875bcd0edba4658785cd5525b`. O
  arquivo fica fora do Git, em `build/test-games/gba/`, para o teste
  manual.
- Comando, na raiz do repositório:
  `docs/09-operations/evidence/2026-12-23-gba-group/gba-group.sh LinkCable_basic.gba <mGBA>`.
  O script roda `tests/integration/test_gba_group_live.py` na sessão KDE
  Wayland do usuário. Do KWin, a prova lê apenas as janelas da classe mGBA.
- Resultado: `1 passed` nas três execuções. As duas primeiras usaram o
  AppImage baixado (mesmo hash do instalado); a terceira, o `payload`
  instalado pela Central, numa tela de 2560 px de largura, com metades de
  1280 × 1040 e grade 2×2 de 1280 × 520. Medidas das duas primeiras:
  - 2 jogadores: `(0, 0, 474, 553)` e `(474, 0, 474, 553)`, lado a lado;
  - 3 jogadores: o Jogador 1 à esquerda e os outros dois empilhados à
    direita;
  - 4 jogadores: grade 2×2.

  O save semeado do Jogador 1 entrou no grupo idêntico e voltou inalterado.
  Nenhum processo do mGBA ficou aberto, e `~/.config/mgba` não foi criado.

## Correções encontradas no caminho

- Com a ROM numa pasta temporária, o mGBA abre a janela "Temporary file
  loaded" e não carrega o jogo até alguém responder. O aviso só aparece se
  faltar alguma das pastas de saves, estados, capturas ou cheats. O grupo
  agora define as quatro.
- No AppImage, o processo do mGBA se chama `AppRun`. O fechamento passou a
  procurar esse nome.
- `stop_sandboxed` esperava o prazo inteiro quando um processo já tinha
  saído mas ainda não fora recolhido pelo pai (zumbi). Agora esse processo
  conta como encerrado. Isso vale também para o PSP e o Game Boy.
- O encaixe do KWin aprendeu a dividir as janelas de um único processo pelo
  número do jogador no título (`tilesPlayers`). Janelas de outro processo e
  títulos com outra contagem ficam como estão.

## O que não foi validado

- O aviso e a reabertura com controles físicos dentro do Launcher
  instalado. A prova cobre a abertura e as reaberturas com 2, 3 e 4
  jogadores, mas os controles são simulados.
- A ordem dos controles dentro do mGBA. Cada janela recebe o controle
  conforme o mGBA o atribui; a reserva por dispositivo não foi validada.
- Uma partida com troca de dados pelo cabo. O demo liga os GBAs, mas a
  troca dentro do jogo não foi exercitada.
- O jogo solo de GBA continua no RetroArch e precisa do núcleo mGBA
  libretro, que não está instalado neste host.

## Núcleo mGBA para o jogo solo (23/12/2026)

- O jogo solo de GBA roda no RetroArch com o núcleo mGBA. O adaptador
  `libretro-mgba` apontava para o pacote estável `RetroArch_cores.7z` de
  274 MB, acima do limite de download manual; o Fôlego respondeu
  `exempt: false`. O núcleo avulso estável não existe no buildbot (404).
- Seguindo a escolha feita para o TGB Dual, o adaptador passou para o zip
  nightly de um núcleo só: `mgba_libretro.so.zip`, 524.281 bytes, sha256
  `1ba761be87e4979d1126acca73c57ea80c1c0c4d63dea0e22021d390e1b4f4dc`.
  Núcleo `mgba_libretro.so`, 3.314.664 bytes, sha256
  `05bae7caf34760145239c315947a9c982780ea90e824a1017a965f9b1efc080a`,
  versão `0.11-199-0756cfb`. Os hashes foram calculados localmente; o
  endereço `latest` muda e a instalação falha fechada até o pin ser revisto.
- Instalação pela Central: `component plan` e job no próprio processo,
  `completed` (operação `01MAHWRTV01FFFR1B6D12VY39P`); `component verify`
  confirmou `installed` na versão travada.
- Prova: RetroArch 1.22.2 Flatpak com configuração anexada isolada em
  `build/agent-runs/gba-solo` (saves, estados e histórico fora das pastas
  reais), `-L mgba_libretro.so` e o demo `LinkCable_basic.gba`. A janela
  abriu como "RetroArch mGBA 0.11-199-0756cfb", o log registrou o
  carregamento do núcleo e do conteúdo, e as pastas reais `saves` e
  `states` ficaram iguais. A prova não passou pelo Launcher: o lançamento
  solo pela biblioteca e a entrada do segundo jogador seguem para o teste
  manual.
