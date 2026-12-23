# DS em grupo com o melonDS — pesquisa de 23/12/2026

## Pergunta

O melonDS 1.1 instalado (Flatpak `net.kuribo64.melonDS`) pode abrir uma janela
por jogador, com o mesmo jogo e controle próprio, sem que o usuário mexa nos
menus do emulador?

## O que o código-fonte da versão 1.1 mostra

- `src/net/LocalMP.cpp`: o multijogador local troca pacotes por filas,
  mutexes e semáforos em memória. As janelas ligadas precisam estar no mesmo
  processo.
- `src/frontend/qt_sdl/main.cpp`: `createEmuInstance()` cria uma instância
  dentro do processo, até 16.
- `src/frontend/qt_sdl/Window.cpp`: a única chamada é o item de menu
  "Multiplayer → Launch new instance", sem atalho de teclado. A instância nova
  não carrega o jogo da primeira; o jogador precisa abri-lo pelo menu.
- `src/frontend/qt_sdl/CLI.cpp`: as opções são boot, tela cheia e arquivo
  dentro de pacote. Não existe opção para criar instâncias, hospedar ou
  entrar numa partida em rede local.
- `src/net/LAN.cpp`: o modo LAN liga processos separados, mas hospedar e
  entrar também só acontecem pelas janelas de diálogo.

## Consequência

Com o melonDS 1.1 como distribuído, o SteamZero não consegue abrir a janela
do segundo jogador com o jogo carregado nem isolar o controle de cada janela:
todas as janelas ligadas pertencem ao mesmo processo. Automatizar cliques nos
menus e no seletor de arquivos de outro programa seria frágil e agiria sobre a
área de trabalho do usuário. Nada foi instalado, alterado ou automatizado.

## Caminhos possíveis

- Pedir ou contribuir ao melonDS uma opção de linha de comando para criar
  instâncias com o mesmo jogo, ou para hospedar e entrar no modo LAN. Com ela,
  o mecanismo do PSP pode ser reaproveitado.
- Seguir pelos sistemas cujo emulador aceita comando externo: Game Boy e Game
  Boy Color pelo núcleo TGB Dual do RetroArch, que liga dois jogos numa única
  janela e aceita dois controles.
